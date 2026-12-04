"""Recuperação com ACL (FASES 72, 73 e 74).

REQUISITO ABSOLUTO da FASE 73: a IA nunca recupera o que o usuário não pode
ler. O fluxo é o do plano, e a ordem importa:

    usuário → PermissionService → filtro na consulta → ranking → conferência
    por documento → trechos autorizados → (só então) LLM

1. **poda no SQL** — só entram trechos de projetos legíveis (mais documentos
   com `allow` explícito), de documento fora da lixeira;
2. **ranking** — BM25 sobre os candidatos, somado à similaridade de vetor
   quando há embedding;
3. **conferência por documento** — `perms.legiveis(ids)` em lote: um `deny`
   no documento, o confinamento do usuário externo, a lixeira — tudo o que vale
   no detalhe do documento vale aqui. E arquivo bloqueado pelo antivírus sai.

O LLM só recebe o que passou pelas três. Não existe caminho em que um trecho
não autorizado chegue ao prompt e "o modelo seja instruído a ignorá-lo".
"""
import re
from dataclasses import asdict, dataclass, field
from typing import Optional

from sqlalchemy import false, func, or_
from sqlalchemy.orm import Session, joinedload

import config
from indoc import antivirus
from indoc.ai import indexacao, provedores, texto
from indoc.ai.models import TrechoIA
from indoc.permissions.constants import Permission

PALAVRA_CODIGO = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{2,99}")
MAX_FICHAS = 5


@dataclass
class Fonte:
    """Uma referência que pode ir ao prompt e volta na resposta como citação."""

    tipo: str                         # trecho | ficha
    documento_id: int
    codigo: str
    titulo: str
    texto: str
    revisao: Optional[str] = None
    arquivo: Optional[str] = None
    arquivo_id: Optional[int] = None
    pagina: Optional[int] = None
    trecho_id: Optional[int] = None
    projeto_id: Optional[int] = None
    pontuacao: float = 0.0
    ref: str = ""
    # Guia do sistema (tipo="guia"): página da documentação em /docs/.
    url: Optional[str] = None
    extra: dict = field(default_factory=dict)

    def publica(self, limite_texto: int = 600) -> dict:
        d = asdict(self)
        d.pop("extra")
        d["trecho"] = texto.cortar(d.pop("texto"), limite_texto)
        d["pontuacao"] = round(self.pontuacao, 4)
        return d


def _restringir(q, perms):
    """Projetos legíveis + documentos com `allow` próprio. Admin: sem filtro."""
    from indoc.documents.models import Documento

    projetos = perms.projetos_legiveis(Permission.READ)
    if projetos is None:
        return q
    concedidos, _ = perms.documentos_com_regra_propria(Permission.READ)
    condicoes = []
    if projetos:
        condicoes.append(Documento.projeto_id.in_(projetos))
    if concedidos:
        condicoes.append(Documento.id.in_(concedidos))
    return q.filter(or_(*condicoes)) if condicoes else q.filter(false())


def _escapar_like(termo: str) -> str:
    return termo.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def recuperar(db: Session, perms, pergunta: str, *, k: Optional[int] = None,
              documento_id: Optional[int] = None, projeto_id: Optional[int] = None,
              todas_revisoes: bool = False, por_documento: int = 4,
              ordem_do_texto: bool = False) -> list[Fonte]:
    """Os `k` trechos mais relevantes que o usuário PODE ler.

    `documento_id` restringe a um documento (resumo, pergunta sobre ele);
    `ordem_do_texto` devolve os trechos na ordem em que aparecem (resumo).
    Por padrão só a revisão atual entra — perguntar "qual a vazão da P-101" e
    receber a resposta da revisão obsoleta é o erro clássico de GED.
    """
    from indoc.documents.models import Documento, DocumentoArquivo

    k = k or config.IA_RAG_TRECHOS
    termos = texto.termos_unicos(pergunta)
    motor = provedores.embedding()
    vetor_consulta: list[float] = []
    if motor.disponivel() and pergunta and not ordem_do_texto:
        try:
            vetor_consulta = motor.vetores([pergunta])[0]
        except (provedores.ErroProvedor, provedores.IAIndisponivel):
            vetor_consulta = []

    q = (db.query(TrechoIA, Documento.codigo, Documento.nome, Documento.projeto_id,
                  DocumentoArquivo.arquivo_nome, DocumentoArquivo.antivirus_status)
         .join(Documento, Documento.id == TrechoIA.documento_id)
         .join(DocumentoArquivo, DocumentoArquivo.id == TrechoIA.arquivo_id)
         .filter(Documento.excluido_em.is_(None)))
    q = _restringir(q, perms)
    if documento_id is not None:
        q = q.filter(TrechoIA.documento_id == documento_id)
    if projeto_id is not None:
        q = q.filter(Documento.projeto_id == projeto_id)
    if not todas_revisoes:
        q = q.filter(or_(TrechoIA.revisao_id.is_(None), Documento.revisao_atual_id.is_(None),
                         TrechoIA.revisao_id == Documento.revisao_atual_id))

    limite = config.IA_RAG_MAX_CANDIDATOS
    candidatos: dict[int, tuple] = {}
    if documento_id is not None and (ordem_do_texto or not termos):
        for linha in q.order_by(TrechoIA.arquivo_id, TrechoIA.ordem).limit(limite):
            candidatos[linha[0].id] = linha
    else:
        if termos:
            filtro = or_(*[TrechoIA.termos.like(f"%{_escapar_like(t)}%", escape="\\")
                           for t in termos])
            for linha in q.filter(filtro).limit(limite):
                candidatos[linha[0].id] = linha
        if vetor_consulta:
            for linha in (q.filter(TrechoIA.embedding.isnot(None))
                          .order_by(TrechoIA.id.desc()).limit(limite)):
                candidatos.setdefault(linha[0].id, linha)
    if not candidatos:
        return []

    linhas = list(candidatos.values())
    # Conferência por documento ANTES do ranking: o que não passa nem é pontuado.
    legiveis = perms.legiveis({linha[0].documento_id for linha in linhas}, Permission.READ)
    linhas = [linha for linha in linhas
              if linha[0].documento_id in legiveis and not antivirus.bloqueado(linha[5])]
    if not linhas:
        return []

    if ordem_do_texto:
        pontos = [1.0] * len(linhas)
    else:
        lexico = texto.bm25(termos, [texto.tokens(linha[0].texto) for linha in linhas])
        maior = max(lexico) or 1.0
        pontos = [p / maior for p in lexico]
        if vetor_consulta:
            for i, linha in enumerate(linhas):
                cos = texto.cosseno(vetor_consulta, indexacao.desempacotar(linha[0].embedding))
                pontos[i] = 0.6 * pontos[i] + 0.4 * max(cos, 0.0)

    ordenados = sorted(zip(pontos, linhas, strict=True),
                       key=lambda par: (-par[0], par[1][0].arquivo_id, par[1][0].ordem)) \
        if not ordem_do_texto else list(zip(pontos, linhas, strict=True))

    rotulos = _rotulos_revisao(db, {linha[0].revisao_id for _, linha in ordenados})
    escolhidos: list[Fonte] = []
    por_doc: dict[int, int] = {}
    for ponto, (t, codigo, nome, proj_id, arquivo_nome, _) in ordenados:
        if ponto <= 0:
            continue
        if documento_id is None and por_doc.get(t.documento_id, 0) >= por_documento:
            continue
        por_doc[t.documento_id] = por_doc.get(t.documento_id, 0) + 1
        escolhidos.append(Fonte(
            tipo="trecho", documento_id=t.documento_id, codigo=codigo, titulo=nome,
            texto=t.texto, revisao=rotulos.get(t.revisao_id), arquivo=arquivo_nome,
            arquivo_id=t.arquivo_id, pagina=t.pagina, trecho_id=t.id, projeto_id=proj_id,
            pontuacao=ponto,
        ))
        if len(escolhidos) >= k:
            break
    return escolhidos


def _rotulos_revisao(db: Session, ids: set) -> dict[int, str]:
    from indoc.documents.revisao import Revisao

    ids = {i for i in ids if i}
    if not ids:
        return {}
    return dict(db.query(Revisao.id, Revisao.rotulo).filter(Revisao.id.in_(ids)).all())


# ────────────────────────── fichas (metadados) ──────────────────────────

def ficha(db: Session, doc) -> str:
    """Os metadados do documento em texto — é o que responde "qual a revisão
    atual do X?", que não está no conteúdo do arquivo e sim no GED."""
    from indoc.documents.revisao import Revisao

    revisoes = db.query(Revisao.rotulo, Revisao.status).filter(
        Revisao.documento_id == doc.id).order_by(Revisao.indice).all()
    linhas = [
        f"Código: {doc.codigo}",
        f"Título: {doc.nome}",
        f"Projeto: {doc.projeto.nome if doc.projeto else '—'}",
        f"Revisão atual: {doc.revisao_atual.rotulo if doc.revisao_atual else '—'}"
        + (f" ({doc.revisao_atual.status})" if doc.revisao_atual else ""),
        f"Status documental: {doc.status_documental or '—'}",
        f"Disciplina: {doc.disciplina.nome if doc.disciplina else '—'}",
        f"Tipo documental: {doc.tipo_documental.nome if doc.tipo_documental else '—'}",
        f"Atividade atual no workflow: {doc.atividade_atual.nome if doc.atividade_atual else '—'}",
        f"Entrega prevista: {doc.data_prevista or '—'}; entrega real: {doc.data_real or '—'}",
    ]
    if revisoes:
        linhas.append("Revisões: " + ", ".join(f"{r} ({s})" for r, s in revisoes))
    if doc.descricao:
        linhas.append(f"Descrição: {texto.cortar(doc.descricao, 500)}")
    return "\n".join(linhas)


def _opcoes_doc():
    from indoc.documents.models import Documento

    return (joinedload(Documento.projeto), joinedload(Documento.disciplina),
            joinedload(Documento.tipo_documental), joinedload(Documento.revisao_atual),
            joinedload(Documento.atividade_atual))


def fichas(db: Session, perms, pergunta: str, documento_id: Optional[int] = None) -> list[Fonte]:
    """Fichas dos documentos citados pelo CÓDIGO na pergunta (e do documento
    em foco). Passam pela mesma ACL dos trechos."""
    from indoc.documents.models import Documento

    palavras = {p.strip(".,;:!?()[]").upper() for p in PALAVRA_CODIGO.findall(pergunta or "")}
    palavras = {p for p in palavras if len(p) >= 3}
    filtros = []
    if palavras:
        filtros.append(func.upper(Documento.codigo).in_(sorted(palavras)[:50]))
    if documento_id is not None:
        filtros.append(Documento.id == documento_id)
    if not filtros:
        return []
    docs = _restringir(db.query(Documento).options(*_opcoes_doc()).filter(or_(*filtros)),
                       perms).limit(MAX_FICHAS * 2).all()
    legiveis = perms.legiveis([d.id for d in docs], Permission.READ)
    saida = []
    for d in docs:
        if d.id not in legiveis:
            continue
        saida.append(Fonte(tipo="ficha", documento_id=d.id, codigo=d.codigo, titulo=d.nome,
                           texto=ficha(db, d),
                           revisao=d.revisao_atual.rotulo if d.revisao_atual else None,
                           projeto_id=d.projeto_id, pontuacao=1.0))
        if len(saida) >= MAX_FICHAS:
            break
    return saida


def contexto(db: Session, perms, pergunta: str, documento_id: Optional[int] = None,
             projeto_id: Optional[int] = None, k: Optional[int] = None) -> list[Fonte]:
    """Fichas + trechos, numerados F1, F2… e cortados no orçamento de contexto."""
    fontes = fichas(db, perms, pergunta, documento_id)
    fontes += recuperar(db, perms, pergunta, k=k, documento_id=documento_id,
                        projeto_id=projeto_id)
    orcamento = config.IA_MAX_CONTEXTO_CARACTERES
    saida = []
    for f in fontes:
        if orcamento - len(f.texto) < 0 and saida:
            break
        orcamento -= len(f.texto)
        saida.append(f)
    for i, f in enumerate(saida, 1):
        f.ref = f"F{i}"
    return saida


__all__ = ["Fonte", "contexto", "ficha", "fichas", "recuperar"]
