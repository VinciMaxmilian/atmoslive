"""Pipeline de conteúdo e busca global (FASES 28–31).

    arquivo → extração (adaptador por formato) → OCR se preciso → texto no
    MySQL → índice (banco ou OpenSearch) → busca → ACL por documento

## A busca nunca devolve o que o usuário não pode ler

Duas camadas, e a segunda é a que vale:

1. **poda por projeto** na consulta — `projetos_legiveis()` corta o grosso
   barato, dentro do SQL ou do filtro do OpenSearch;
2. **conferência por documento** — cada documento candidato passa por
   `PermissionService.pode(READ, documento)` antes de sair. Um deny no nível
   do documento, um usuário externo confinado ao portal: tudo o que vale no
   detalhe vale na busca.

Isso vale para todas as seções — documentos, conteúdo, comentários e revisões.
Projeto só aparece se for legível; usuário só para quem é interno.
"""
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

import config
from indoc import antivirus, storage
from indoc.core.time import utcnow
from indoc.search import backends, extracao, ocr
from indoc.search.models import ConteudoArquivo, StatusConteudo

logger = logging.getLogger("indoc.search")

SECOES = ("documentos", "conteudo", "comentarios", "revisoes", "projetos", "usuarios")
MAX_TERMOS = 8


# ────────────────────────── pipeline de conteúdo ──────────────────────────

def processar_arquivo(db: Session, arquivo_id: int, provedor_ocr=None) -> Optional[ConteudoArquivo]:
    """Extrai, aplica OCR se preciso, grava e indexa o texto de UM arquivo.

    Nunca levanta por causa do conteúdo: um PDF corrompido vira `status=erro`
    com a mensagem, e o upload que o trouxe já está concluído de qualquer jeito.
    """
    from indoc.documents.models import Documento, DocumentoArquivo

    arquivo = db.query(DocumentoArquivo).filter(DocumentoArquivo.id == arquivo_id).first()
    if arquivo is None:
        return None

    conteudo = db.query(ConteudoArquivo).filter(
        ConteudoArquivo.arquivo_id == arquivo_id
    ).first()
    if conteudo is None:
        conteudo = ConteudoArquivo(arquivo_id=arquivo.id, documento_id=arquivo.documento_id)
        db.add(conteudo)

    conteudo.texto, conteudo.erro, conteudo.metodo = None, None, None
    conteudo.caracteres = conteudo.paginas = None
    conteudo.indexado_em = None

    extrator = extracao.extrator_para(arquivo.arquivo_nome)
    acervo = storage.obter()

    try:
        presente = acervo.existe(arquivo.arquivo_path)
    except storage.ChaveInvalida:
        presente = False
    if not presente:
        conteudo.status, conteudo.erro = StatusConteudo.ERRO.value, "arquivo ausente no storage"
    elif antivirus.bloqueado(arquivo.antivirus_status):
        # FASE 60: arquivo não liberado não é aberto por extrator nenhum.
        conteudo.status, conteudo.erro = StatusConteudo.ERRO.value, "bloqueado pelo antivírus"
    elif extrator is None:
        conteudo.status = StatusConteudo.NAO_SUPORTADO.value
    else:
        # FASE 96: com a flag `ocr` desligada, o texto nativo continua sendo
        # extraído; só a passada de OCR é pulada.
        if provedor_ocr is None:
            from indoc.flags import service as flags

            provedor_ocr = ocr.provedor() if flags.ativa(db, "ocr") else ocr.NenhumOcr()
        with acervo.caminho_local(arquivo.arquivo_path) as caminho:
            _extrair(conteudo, extrator, caminho, provedor_ocr)

    conteudo.caracteres = len(conteudo.texto) if conteudo.texto else 0
    conteudo.extraido_em = utcnow()
    db.commit()

    if conteudo.status in backends.STATUS_COM_TEXTO:
        doc = db.query(Documento.projeto_id).filter(Documento.id == arquivo.documento_id).first()
        if backends.backend().indexar(conteudo, doc[0] if doc else None, arquivo.arquivo_nome):
            conteudo.indexado_em = utcnow()
            db.commit()

    # FASE 72: trechos do RAG na fila `ai` — também sem texto, para limpar
    # trechos antigos de um arquivo que deixou de ter (ou foi bloqueado).
    from indoc.ai import indexacao
    indexacao.agendar(arquivo.id)
    return conteudo


def _extrair(conteudo: ConteudoArquivo, extrator, caminho: Path, provedor) -> None:
    conteudo.metodo = extrator.nome
    try:
        resultado = extrator.extrair(caminho)
    except Exception as e:
        logger.warning("Extração falhou em %s: %s", caminho.name, e)
        conteudo.status = StatusConteudo.ERRO.value
        conteudo.erro = f"{type(e).__name__}: {e}"[:500]
        return

    conteudo.paginas = resultado.paginas
    texto = resultado.texto or ""

    if resultado.precisa_ocr:
        if not provedor.disponivel():
            # Texto parcial (PDF misto) ainda serve; o marcador diz o que faltou.
            conteudo.texto = texto or None
            conteudo.status = (StatusConteudo.EXTRAIDO if texto
                               else StatusConteudo.OCR_INDISPONIVEL).value
            if texto:
                conteudo.erro = "parte do arquivo precisava de OCR, indisponível"
            return
        try:
            if extrator.nome == "imagem":
                lido = provedor.imagem(caminho)
            else:
                lido, _ = provedor.pdf(caminho)
        except Exception as e:
            logger.warning("OCR falhou em %s: %s", caminho.name, e)
            conteudo.texto = texto or None
            conteudo.status = (StatusConteudo.EXTRAIDO if texto else StatusConteudo.ERRO).value
            conteudo.erro = f"OCR: {type(e).__name__}: {e}"[:500]
            return
        conteudo.metodo = f"{extrator.nome}+{provedor.nome}"
        texto = "\n".join(p for p in (texto, lido or "") if p.strip()).strip()
        conteudo.texto = texto[: extracao.LIMITE_CARACTERES] or None
        conteudo.status = (StatusConteudo.OCR if lido and lido.strip()
                           else StatusConteudo.SEM_TEXTO).value
        return

    conteudo.texto = texto or None
    conteudo.status = (StatusConteudo.EXTRAIDO if texto else StatusConteudo.SEM_TEXTO).value


def agendar(arquivo_ids: list[int]) -> None:
    """Enfileira a extração. Falha em enfileirar nunca derruba quem chamou."""
    if not config.EXTRACAO_TEXTO:
        return
    from tasks import extrair_conteudo

    for arquivo_id in arquivo_ids:
        try:
            extrair_conteudo.delay(arquivo_id)
        except Exception:
            logger.exception("Não foi possível enfileirar a extração do arquivo %s", arquivo_id)


# ────────────────────────── busca global ──────────────────────────

def termos_de(consulta: str) -> list[str]:
    """Termos da busca: palavras de 2+ caracteres, sem repetição, no máximo oito."""
    vistos, termos = set(), []
    for palavra in (consulta or "").split():
        palavra = palavra.strip()
        if len(palavra) >= 2 and palavra.lower() not in vistos:
            vistos.add(palavra.lower())
            termos.append(palavra)
    return termos[:MAX_TERMOS]


def _like(termo: str) -> str:
    return f"%{backends._escapar_like(termo)}%"


def _resumo_doc(doc) -> dict:
    return {
        "id": doc.id, "codigo": doc.codigo, "titulo": doc.nome,
        "projeto_id": doc.projeto_id,
        "projeto": doc.projeto.nome if doc.projeto else None,
        "disciplina": doc.disciplina.nome if doc.disciplina else None,
        "revisao": doc.revisao_atual.rotulo if doc.revisao_atual else None,
        "status_documental": doc.status_documental,
    }


def busca_global(db: Session, perms, consulta: str, secoes: Optional[list[str]] = None,
                 projeto_id: Optional[int] = None, limite: int = 10) -> dict:
    from indoc.collab.models import DocumentComment
    from indoc.documents.models import Documento, ValorCampo
    from indoc.documents.revisao import Revisao
    from indoc.hierarchy.models import Projeto
    from indoc.permissions.constants import Permission
    from indoc.permissions.service import documento as rec_documento
    from indoc.users.models import User

    termos = termos_de(consulta)
    pedidas = [s for s in (secoes or SECOES) if s in SECOES]
    resultado = {"consulta": consulta, "termos": termos,
                 **{s: [] for s in SECOES}}
    if not termos:
        return resultado

    projetos = perms.projetos_legiveis(Permission.READ)   # None = todos
    if projeto_id is not None:
        projetos = {projeto_id} if projetos is None or projeto_id in projetos else set()

    cache_pode: dict[int, bool] = {}

    def legivel(doc_id: int) -> bool:
        if doc_id not in cache_pode:
            cache_pode[doc_id] = perms.pode(Permission.READ, rec_documento(doc_id))
        return cache_pode[doc_id]

    def restringir(q, coluna_projeto):
        if projetos is None:
            return q
        return q.filter(coluna_projeto.in_(projetos)) if projetos else q.filter(False)

    opcoes_doc = (joinedload(Documento.projeto), joinedload(Documento.disciplina),
                  joinedload(Documento.revisao_atual))

    # ── documentos: código, título, descrição, notas e campos dinâmicos ──
    if "documentos" in pedidas:
        q = db.query(Documento).options(*opcoes_doc)
        for termo in termos:
            padrao = _like(termo)
            q = q.filter(or_(
                Documento.codigo.ilike(padrao, escape="\\"),
                Documento.nome.ilike(padrao, escape="\\"),
                Documento.descricao.ilike(padrao, escape="\\"),
                Documento.notas.ilike(padrao, escape="\\"),
                Documento.id.in_(db.query(ValorCampo.documento_id).filter(
                    ValorCampo.valor.ilike(padrao, escape="\\"))),
            ))
        q = restringir(q, Documento.projeto_id)
        candidatos = q.order_by(Documento.id.desc()).limit(limite * 3).all()
        perms.precarregar_documentos(d.id for d in candidatos)
        for doc in candidatos:
            if legivel(doc.id):
                resultado["documentos"].append(_resumo_doc(doc))
            if len(resultado["documentos"]) >= limite:
                break

    # ── conteúdo dos arquivos ──
    if "conteudo" in pedidas:
        acertos = backends.backend().buscar(db, termos, projetos, limite)
        vistos: set[int] = set()
        ids = [a.documento_id for a in acertos]
        perms.precarregar_documentos(ids)
        docs = {d.id: d for d in db.query(Documento).options(*opcoes_doc)
                .filter(Documento.id.in_(ids)).all()} if ids else {}
        from indoc.documents.models import DocumentoArquivo
        nomes = dict(db.query(DocumentoArquivo.id, DocumentoArquivo.arquivo_nome).filter(
            DocumentoArquivo.id.in_([a.arquivo_id for a in acertos])).all()) if acertos else {}
        for a in acertos:
            doc = docs.get(a.documento_id)
            # O índice externo pode estar atrasado em relação ao banco (documento
            # removido, projeto trocado): o banco e a ACL têm a palavra final.
            if doc is None or a.documento_id in vistos or not legivel(a.documento_id):
                continue
            if projetos is not None and doc.projeto_id not in projetos:
                continue
            vistos.add(a.documento_id)
            resultado["conteudo"].append({
                **_resumo_doc(doc), "arquivo_id": a.arquivo_id,
                "arquivo": nomes.get(a.arquivo_id), "trecho": a.trecho,
            })
            if len(resultado["conteudo"]) >= limite:
                break

    # ── comentários ──
    if "comentarios" in pedidas:
        q = db.query(DocumentComment).options(
            joinedload(DocumentComment.documento), joinedload(DocumentComment.usuario),
        ).join(
            Documento, Documento.id == DocumentComment.documento_id
        ).filter(DocumentComment.excluido_em.is_(None))
        for termo in termos:
            q = q.filter(DocumentComment.texto.ilike(_like(termo), escape="\\"))
        q = restringir(q, Documento.projeto_id)
        candidatos = q.order_by(DocumentComment.id.desc()).limit(limite * 3).all()
        perms.precarregar_documentos(c.documento_id for c in candidatos)
        for c in candidatos:
            if not legivel(c.documento_id):
                continue
            doc = c.documento
            resultado["comentarios"].append({
                "id": c.id, "documento_id": c.documento_id,
                "codigo": doc.codigo if doc else None,
                "titulo": doc.nome if doc else None,
                "autor": c.usuario.username if getattr(c, "usuario", None) else None,
                "trecho": backends.trecho(c.texto, termos, raio=70),
            })
            if len(resultado["comentarios"]) >= limite:
                break

    # ── revisões: rótulo, descrição e motivo ──
    if "revisoes" in pedidas:
        q = db.query(Revisao).options(joinedload(Revisao.documento)).join(
            Documento, Documento.id == Revisao.documento_id)
        for termo in termos:
            padrao = _like(termo)
            q = q.filter(or_(
                Revisao.descricao.ilike(padrao, escape="\\"),
                Revisao.motivo.ilike(padrao, escape="\\"),
            ))
        q = restringir(q, Documento.projeto_id)
        candidatos = q.order_by(Revisao.id.desc()).limit(limite * 3).all()
        perms.precarregar_documentos(r.documento_id for r in candidatos)
        for r in candidatos:
            if not legivel(r.documento_id):
                continue
            doc = r.documento
            resultado["revisoes"].append({
                "id": r.id, "documento_id": r.documento_id, "rotulo": r.rotulo,
                "codigo": doc.codigo if doc else None, "titulo": doc.nome if doc else None,
                "status": r.status,
                "trecho": backends.trecho(" ".join(filter(None, (r.descricao, r.motivo))),
                                          termos, raio=70),
            })
            if len(resultado["revisoes"]) >= limite:
                break

    # ── projetos ──
    if "projetos" in pedidas:
        q = db.query(Projeto)
        for termo in termos:
            padrao = _like(termo)
            q = q.filter(or_(Projeto.nome.ilike(padrao, escape="\\"),
                             Projeto.codigo.ilike(padrao, escape="\\")))
        q = restringir(q, Projeto.id)
        resultado["projetos"] = [
            {"id": p.id, "nome": p.nome, "codigo": p.codigo}
            for p in q.order_by(Projeto.nome).limit(limite)
        ]

    # ── usuários: só para internos, e só nome e lotação ──
    # E-mail não sai: a busca não pode virar catálogo de contatos para quem
    # só precisava achar um documento.
    if "usuarios" in pedidas and not perms.eh_externo:
        q = db.query(User).filter(User.is_active.is_(True),
                                  User.organizacao_externa_id.is_(None))
        for termo in termos:
            padrao = _like(termo)
            q = q.filter(or_(User.username.ilike(padrao, escape="\\"),
                             User.departamento.ilike(padrao, escape="\\"),
                             User.cargo.ilike(padrao, escape="\\")))
        resultado["usuarios"] = [
            {"id": u.id, "username": u.username, "departamento": u.departamento,
             "cargo": u.cargo}
            for u in q.order_by(User.username).limit(limite)
        ]

    return resultado


def estatisticas(db: Session) -> dict:
    from sqlalchemy import func

    contagem = dict(db.query(ConteudoArquivo.status, func.count(ConteudoArquivo.id))
                    .group_by(ConteudoArquivo.status).all())
    nao_indexados = db.query(func.count(ConteudoArquivo.id)).filter(
        ConteudoArquivo.status.in_(backends.STATUS_COM_TEXTO),
        ConteudoArquivo.indexado_em.is_(None),
    ).scalar()
    motor = backends.backend()
    provedor = ocr.provedor()
    return {
        "por_status": contagem,
        "nao_indexados": nao_indexados,
        "motor": motor.saude(),
        "ocr": {"provedor": provedor.nome, "disponivel": provedor.disponivel()},
        "extensoes_suportadas": extracao.extensoes_suportadas(),
        "gerado_em": datetime.now().isoformat(timespec="seconds"),
    }


__all__ = ["SECOES", "agendar", "busca_global", "estatisticas", "processar_arquivo",
           "termos_de"]
