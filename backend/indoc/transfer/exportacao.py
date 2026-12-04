"""Exportação em massa (FASE 58).

    solicitar ──► pendente ──worker (fila report)──► processando ──► concluido | erro
                                                         (EXPORTACAO_RETENCAO_DIAS) ──► expirado

## O que se exporta

| origem | documentos | revisão |
|---|---|---|
| `selecao` | ids e/ou códigos informados | atual (ou todas) |
| `projeto` | todos os do projeto | atual (ou todas) |
| `ld` | congelada: as linhas da fotografia; rascunho: os filtros aplicados agora | atual (ou todas) |
| `grd` | os itens da GRD | a revisão que a GRD enviou |
| `pacote` | os itens do pacote documental (FASE 52) | a fixada no item, ou a atual |

## O ZIP

    metadados.csv   uma linha por (documento, revisão), nas colunas de
                    `destinos.COLUNAS_EXPORTACAO` — o mesmo layout que a
                    importação reconhece sozinha (ZIP exportado reimporta)
    manifesto.json  quem, quando, origem, cada arquivo com SHA-256 e o que
                    ficou de fora e por quê
    arquivos/<código>/Rev <rótulo>/<arquivo>

## ACL e antivírus

A lista é resolvida NA SOLICITAÇÃO com a ACL de quem pede: documento que ele
não lê não entra e nem é citado (citar seria revelar que existe). Lê, mas não
baixa: os metadados entram e os arquivos ficam de fora com o motivo. Arquivo
que o antivírus não liberou (FASE 60) nunca sai — vai para o manifesto como
omitido. O download do ZIP confere de novo a ACL de cada documento: se a
permissão mudou depois da geração, é 403 e o pedido é gerar outro.
"""
import csv
import hashlib
import io
import json
import logging
import shutil
import tempfile
import zipfile
from datetime import timedelta
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session, joinedload

import config
from indoc.core.time import utcnow
from indoc.documents.models import CampoFormulario, Documento, DocumentoArquivo, ValorCampo
from indoc.documents.revisao import Revisao
from indoc.permissions.constants import Permission
from indoc.permissions.service import projeto as rec_projeto
from indoc.transfer import destinos as D
from indoc.transfer.models import LoteExportacao, OrigemExportacao, StatusExportacao

logger = logging.getLogger("indoc.transfer.exportacao")

PASTA_STORAGE = "exportacoes"
BLOCO = 1024 * 1024
REVISOES = ("atual", "todas")


class ExportacaoInvalida(ValueError):
    pass


class OrigemNaoEncontrada(ExportacaoInvalida):
    """Inexistente ou invisível para quem pede — as duas respondem 404."""


# ────────────────────────── resolução (na solicitação) ──────────────────────────

def _ids_da_selecao(db: Session, parametros: dict) -> list[int]:
    ids = {int(i) for i in parametros.get("documento_ids") or [] if str(i).strip().isdigit()}
    codigos = [str(c).strip() for c in parametros.get("codigos") or [] if str(c).strip()]
    for i in range(0, len(codigos), 500):
        ids |= {d for (d,) in db.query(Documento.id).filter(
            Documento.codigo.in_(codigos[i:i + 500])).all()}
    if not ids:
        raise ExportacaoInvalida("Informe ao menos um documento (id ou código)")
    return sorted(ids)


def _exigir_projeto(perms, projeto_id: Optional[int]) -> None:
    from indoc.hierarchy.models import Projeto

    if projeto_id is None:
        return
    if (not perms.db.query(Projeto.id).filter(Projeto.id == projeto_id).first()
            or not perms.pode(Permission.READ, rec_projeto(projeto_id))):
        raise OrigemNaoEncontrada("Origem não encontrada")


def resolver(db: Session, perms, origem: str, parametros: dict) -> tuple[list[int], dict]:
    """(documentos legíveis em ordem, {doc_id: revisao_id fixada}).

    Origem que o usuário não enxerga responde igual a origem inexistente."""
    fixadas: dict[int, int] = {}
    if origem == OrigemExportacao.SELECAO:
        ids = _ids_da_selecao(db, parametros)
    elif origem == OrigemExportacao.PROJETO:
        pid = parametros.get("projeto_id")
        if not pid:
            raise ExportacaoInvalida("Informe o projeto")
        _exigir_projeto(perms, int(pid))
        ids = [d for (d,) in db.query(Documento.id).filter(Documento.projeto_id == int(pid))
               .order_by(Documento.codigo).all()]
    elif origem == OrigemExportacao.LD:
        from indoc.ld import service as ld
        from indoc.ld.models import LDItem, ListaDocumentos

        lista = db.query(ListaDocumentos).filter(
            ListaDocumentos.id == int(parametros.get("lista_id") or 0)).first()
        if lista is None:
            raise OrigemNaoEncontrada("Lista de documentos não encontrada")
        _exigir_projeto(perms, lista.projeto_id)
        if lista.congelada:
            ids = [d for (d,) in db.query(LDItem.documento_id).filter(
                LDItem.lista_id == lista.id).order_by(LDItem.ordem).all()]
        else:
            dados = ld.consultar(db, perms.user, lista.filtros_json or {},
                                 limit=config.EXPORTACAO_MAX_DOCUMENTOS + 1)
            ids = [i["documento_id"] for i in dados["itens"]]
    elif origem == OrigemExportacao.GRD:
        from indoc.transmittal.models import Transmittal, TransmittalDocument

        grd = db.query(Transmittal).filter(Transmittal.id == int(parametros.get("grd_id") or 0)).first()
        if grd is None:
            raise OrigemNaoEncontrada("GRD não encontrada")
        _exigir_projeto(perms, grd.projeto_id)
        itens = db.query(TransmittalDocument.documento_id, TransmittalDocument.revisao_id).filter(
            TransmittalDocument.transmittal_id == grd.id).order_by(TransmittalDocument.ordem).all()
        ids = [d for d, _ in itens]
        fixadas = {d: r for d, r in itens if r}
    elif origem == OrigemExportacao.PACOTE:
        from indoc.engineering.models import DocumentPackage, DocumentPackageItem

        pacote = db.query(DocumentPackage).filter(
            DocumentPackage.id == int(parametros.get("pacote_id") or 0)).first()
        if pacote is None:
            raise OrigemNaoEncontrada("Pacote documental não encontrado")
        _exigir_projeto(perms, pacote.projeto_id)
        itens = db.query(DocumentPackageItem.documento_id, DocumentPackageItem.revisao_id).filter(
            DocumentPackageItem.pacote_id == pacote.id).order_by(DocumentPackageItem.ordem).all()
        ids = [d for d, _ in itens]
        fixadas = {d: r for d, r in itens if r}
    else:
        raise ExportacaoInvalida(f"Origem desconhecida. Use {', '.join(o.value for o in OrigemExportacao)}")

    legiveis = perms.legiveis(ids, Permission.READ)
    ordem = list(dict.fromkeys(i for i in ids if i in legiveis))
    if not ordem:
        raise ExportacaoInvalida("Nenhum documento que você possa ler nesta origem")
    if len(ordem) > config.EXPORTACAO_MAX_DOCUMENTOS:
        raise ExportacaoInvalida(
            f"A exportação passa de {config.EXPORTACAO_MAX_DOCUMENTOS} documentos "
            "(EXPORTACAO_MAX_DOCUMENTOS). Divida por projeto ou disciplina.")
    return ordem, {d: r for d, r in fixadas.items() if d in legiveis}


def solicitar(db: Session, perms, origem: str, parametros: dict, opcoes: dict) -> LoteExportacao:
    revisoes = opcoes.get("revisoes", "atual")
    if revisoes not in REVISOES:
        raise ExportacaoInvalida("revisoes deve ser 'atual' ou 'todas'")
    ids, fixadas = resolver(db, perms, origem, parametros)
    lote = LoteExportacao(
        origem=origem, status=StatusExportacao.PENDENTE.value,
        parametros_json={**parametros, "resolvidos": ids,
                         "fixadas": {str(d): r for d, r in fixadas.items()}},
        opcoes_json={"revisoes": revisoes, "arquivos": bool(opcoes.get("arquivos", True))},
        total_documentos=len(ids), solicitado_por_id=perms.user.id, criado_em=utcnow(),
    )
    db.add(lote)
    db.flush()
    return lote


# ────────────────────────── montagem (no worker) ──────────────────────────

def _nome_seguro(texto: str, limite: int = 120) -> str:
    from utils import safe_filename

    nome = safe_filename(texto or "").strip() or "_"
    if len(nome) <= limite:
        return nome
    raiz, ponto, ext = nome.rpartition(".")
    if ponto and raiz and len(ext) < limite // 2:
        return raiz[:limite - len(ext) - 1].rstrip(" .") + "." + ext
    return nome[:limite].rstrip(" .") or "_"


def _arquivos_da_revisao(db: Session, doc: Documento, rev: Revisao) -> list[DocumentoArquivo]:
    arquivos = db.query(DocumentoArquivo).filter(DocumentoArquivo.revisao_id == rev.id).order_by(
        DocumentoArquivo.created_at, DocumentoArquivo.id).all()
    if arquivos:
        return arquivos
    # Arquivo anterior à FASE 7 só conhece o índice.
    return db.query(DocumentoArquivo).filter(
        DocumentoArquivo.documento_id == doc.id, DocumentoArquivo.revisao_id.is_(None),
        DocumentoArquivo.revisao_indice == rev.indice).order_by(DocumentoArquivo.id).all()


def _revisoes(db: Session, doc: Documento, todas: bool, fixada: Optional[int]) -> list[Revisao]:
    if fixada:
        rev = db.query(Revisao).filter(Revisao.id == fixada, Revisao.documento_id == doc.id).first()
        return [rev] if rev else []
    if todas:
        return list(doc.revisoes)
    return [doc.revisao_atual] if doc.revisao_atual else []


def _linha_csv(doc: Documento, rev: Optional[Revisao], dinamicos: dict, arquivos: list[str]) -> dict:
    def iso(d):
        return d.isoformat() if d else ""

    def usuario(u):
        return u.username if u else ""

    return {
        "codigo": doc.codigo, "nome": doc.nome,
        "projeto": doc.projeto.nome if doc.projeto else "",
        "tipo_documento": doc.tipo_documento.nome if doc.tipo_documento else "",
        "revisao": rev.rotulo if rev else "", "descricao": doc.descricao or "",
        "disciplina": doc.disciplina.codigo if doc.disciplina else "",
        "tipo_documental": doc.tipo_documental.codigo if doc.tipo_documental else "",
        "categoria": doc.categoria.codigo if doc.categoria else "",
        "confidencialidade": doc.confidencialidade or "",
        "status_documental": doc.status_documental or "",
        "data_emissao": iso(doc.data_emissao), "data_prevista": iso(doc.data_prevista),
        "data_real": iso(doc.data_real), "data_aprovacao_prevista": iso(doc.data_aprovacao_prevista),
        "data_aprovacao_real": iso(doc.data_aprovacao_real),
        "responsavel": usuario(doc.responsavel), "originador": usuario(doc.originador),
        "aprovador": usuario(doc.aprovador), "idioma": doc.idioma or "",
        "formato": doc.formato or "", "paginas": doc.paginas if doc.paginas is not None else "",
        "notas": doc.notas or "", "status_revisao": rev.status if rev else "",
        "data_revisao": iso(rev.emitida_em) if rev else "",
        "data_criacao": doc.created_at.date().isoformat() if doc.created_at else "",
        "arquivo": " | ".join(arquivos),
        **{f"{D.PREFIXO_CAMPO}{nome}": valor for nome, valor in dinamicos.items()},
    }


def montar(db: Session, lote: LoteExportacao, destino: Path) -> dict:
    """Escreve o ZIP em `destino` e devolve o manifesto. Lê cada arquivo do
    storage em blocos, calculando o SHA-256 no caminho."""
    from indoc import antivirus, storage
    from indoc.permissions.service import PermissionService
    from indoc.users.models import User

    user = db.query(User).filter(User.id == lote.solicitado_por_id).first()
    if user is None or not user.is_active:
        raise ExportacaoInvalida("O usuário que pediu a exportação não está mais ativo")
    perms = PermissionService(db, user)
    ids = list((lote.parametros_json or {}).get("resolvidos") or [])
    fixadas = {int(k): v for k, v in ((lote.parametros_json or {}).get("fixadas") or {}).items()}
    # A ACL é conferida de novo aqui: entre o pedido e a geração a permissão
    # pode ter mudado. Quem não lê mais sai; quem não baixa entra sem arquivo.
    leitura = perms.legiveis(ids, Permission.READ)
    baixa = perms.legiveis(ids, Permission.DOWNLOAD)
    todas = (lote.opcoes_json or {}).get("revisoes") == "todas"
    com_arquivos = (lote.opcoes_json or {}).get("arquivos", True)

    st = storage.obter()
    limite = config.EXPORTACAO_LIMITE_MB * 1024 * 1024
    linhas, entradas, omitidos, usados = [], [], [], set()
    total, docs_meta, docs_arq = 0, set(), set()

    docs = {d.id: d for d in db.query(Documento).options(
        joinedload(Documento.projeto), joinedload(Documento.tipo_documento),
        joinedload(Documento.disciplina), joinedload(Documento.tipo_documental),
        joinedload(Documento.categoria), joinedload(Documento.responsavel),
        joinedload(Documento.originador), joinedload(Documento.aprovador),
        joinedload(Documento.revisao_atual),
    ).filter(Documento.id.in_([i for i in ids if i in leitura])).all()} if ids else {}
    dinamicos: dict[int, dict] = {}
    for doc_id, valor, nome in db.query(ValorCampo.documento_id, ValorCampo.valor,
                                        CampoFormulario.nome).join(
            CampoFormulario, CampoFormulario.id == ValorCampo.campo_id).filter(
            ValorCampo.documento_id.in_(list(docs))).all():
        dinamicos.setdefault(doc_id, {})[nome] = valor or ""

    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
        for doc_id in ids:
            doc = docs.get(doc_id)
            if doc is None:
                continue   # perdeu a leitura ou foi para a lixeira: não é citado
            docs_meta.add(doc.id)
            revisoes = _revisoes(db, doc, todas, fixadas.get(doc.id))
            for rev in revisoes or [None]:
                caminhos: list[str] = []
                arquivos = _arquivos_da_revisao(db, doc, rev) if (rev and com_arquivos) else []
                for arq in arquivos:
                    base = {"documento_id": doc.id, "codigo": doc.codigo, "revisao": rev.rotulo,
                            "arquivo": arq.arquivo_nome}
                    if doc.id not in baixa:
                        omitidos.append({**base, "motivo": "sem permissão de download"})
                        continue
                    if antivirus.bloqueado(arq.antivirus_status):
                        omitidos.append({**base, "motivo": antivirus.motivo_bloqueio(arq.antivirus_status)})
                        continue
                    pasta = f"arquivos/{_nome_seguro(doc.codigo, 100)}/{_nome_seguro(f'Rev {rev.rotulo}', 40)}"
                    nome = f"{pasta}/{_nome_seguro(arq.arquivo_nome)}"
                    n = 1
                    while nome.lower() in usados:
                        raiz, ponto, ext = nome.rpartition(".")
                        nome = f"{raiz} ({n}).{ext}" if ponto else f"{nome} ({n})"
                        n += 1
                    h, tamanho = hashlib.sha256(), 0
                    try:
                        with st.abrir(arq.arquivo_path) as origem, \
                                zf.open(nome, "w", force_zip64=True) as dst:
                            while bloco := origem.read(BLOCO):
                                h.update(bloco)
                                dst.write(bloco)
                                tamanho += len(bloco)
                                if total + tamanho > limite:
                                    raise ExportacaoInvalida(
                                        f"A exportação passa de {config.EXPORTACAO_LIMITE_MB} MB "
                                        "(EXPORTACAO_LIMITE_MB). Divida-a em partes menores.")
                    except (storage.ArquivoAusente, storage.ChaveInvalida):
                        omitidos.append({**base, "motivo": "arquivo ausente no armazenamento"})
                        continue
                    usados.add(nome.lower())
                    total += tamanho
                    sha = h.hexdigest()
                    caminhos.append(nome)
                    docs_arq.add(doc.id)
                    entradas.append({**base, "caminho": nome, "tamanho_bytes": tamanho,
                                     "sha256": sha, "checksum_divergente":
                                         bool(arq.checksum_sha256 and arq.checksum_sha256 != sha)})
                linhas.append(_linha_csv(doc, rev, dinamicos.get(doc.id, {}), caminhos))

        manifesto = {
            "exportacao": {"id": lote.id, "origem": lote.origem,
                           "parametros": {k: v for k, v in (lote.parametros_json or {}).items()
                                          if k not in ("resolvidos", "fixadas")},
                           "opcoes": lote.opcoes_json, "solicitado_por": user.username},
            "gerado_em": utcnow().isoformat(timespec="seconds"),
            "documentos": len(docs_meta), "arquivos": entradas, "omitidos": omitidos,
            "total_bytes": total,
        }
        zf.writestr("metadados.csv", _csv(linhas))
        zf.writestr("manifesto.json", json.dumps(manifesto, ensure_ascii=False, indent=2, default=str))
    manifesto["_docs"] = {"metadados": sorted(docs_meta), "arquivos": sorted(docs_arq)}
    return manifesto


def _csv(linhas: list[dict]) -> bytes:
    extras = sorted({k for linha in linhas for k in linha if k.startswith(D.PREFIXO_CAMPO)})
    colunas = [*D.COLUNAS_EXPORTACAO, *extras]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=colunas, delimiter=";", extrasaction="ignore")
    w.writeheader()
    for linha in linhas:
        w.writerow(linha)
    # BOM: o Excel em pt-BR só reconhece UTF-8 com ele.
    return ("﻿" + buf.getvalue()).encode("utf-8")


def nome_do_zip(lote: LoteExportacao) -> str:
    return f"exportacao-{lote.id}-{lote.origem}.zip"


def gerar(db: Session, lote_id: int) -> Optional[LoteExportacao]:
    """Executa uma exportação pendente. Idempotente: concluída não refaz.
    Nunca levanta — a falha vira `status=erro` com o motivo."""
    from indoc import storage

    lote = db.query(LoteExportacao).filter(LoteExportacao.id == lote_id).first()
    if lote is None or lote.status in (StatusExportacao.CONCLUIDO.value,
                                       StatusExportacao.EXPIRADO.value):
        return lote
    lote.status = StatusExportacao.PROCESSANDO.value
    db.commit()
    tmpdir = Path(tempfile.mkdtemp(prefix="indoc-exportacao-"))
    try:
        destino = tmpdir / "exportacao.zip"
        manifesto = montar(db, lote, destino)
        docs = manifesto.pop("_docs")
        h = hashlib.sha256()
        with open(destino, "rb") as f:
            while bloco := f.read(BLOCO):
                h.update(bloco)
        nome = nome_do_zip(lote)
        chave = storage.juntar(PASTA_STORAGE, str(lote.id), nome)
        tamanho = destino.stat().st_size
        storage.obter().gravar(chave, destino, mover=True)
        agora = utcnow()
        lote.chave, lote.nome_arquivo, lote.tamanho_bytes = chave, nome, tamanho
        lote.checksum_sha256 = h.hexdigest()
        lote.manifesto_json = manifesto
        lote.documento_ids_json = docs
        lote.total_documentos = len(docs["metadados"])
        lote.total_arquivos = len(manifesto["arquivos"])
        lote.status = StatusExportacao.CONCLUIDO.value
        lote.concluido_em = agora
        lote.expira_em = (agora + timedelta(days=config.EXPORTACAO_RETENCAO_DIAS)
                          if config.EXPORTACAO_RETENCAO_DIAS > 0 else None)
        lote.erro = None
        db.commit()
    except ExportacaoInvalida as e:
        db.rollback()
        _falhar(db, lote_id, str(e))
    except Exception:
        logger.exception("Falha ao gerar a exportação %s", lote_id)
        db.rollback()
        _falhar(db, lote_id, "Falha inesperada ao montar a exportação. Veja o log do servidor.")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return db.query(LoteExportacao).filter(LoteExportacao.id == lote_id).first()


def _falhar(db: Session, lote_id: int, motivo: str) -> None:
    lote = db.query(LoteExportacao).filter(LoteExportacao.id == lote_id).first()
    if lote is not None:
        lote.status = StatusExportacao.ERRO.value
        lote.erro = motivo
        lote.concluido_em = utcnow()
        db.commit()


def gerar_em_sessao_propria(lote_id: int) -> None:
    from database import SessionLocal

    db = SessionLocal()
    try:
        gerar(db, lote_id)
    finally:
        db.close()


def enfileirar(lote_id: int, background=None) -> None:
    """Fila `report`. Sem broker, gera depois da resposta."""
    try:
        from tasks import gerar_exportacao

        gerar_exportacao.delay(lote_id)
    except Exception:
        logger.warning("Fila indisponível; gerando a exportação %s no próprio processo", lote_id)
        if background is not None:
            background.add_task(gerar_em_sessao_propria, lote_id)
        else:
            gerar_em_sessao_propria(lote_id)


def pode_baixar(perms, lote: LoteExportacao) -> bool:
    """A ACL de AGORA cobre tudo o que está no ZIP?"""
    docs = lote.documento_ids_json or {}
    meta, arqs = set(docs.get("metadados") or []), set(docs.get("arquivos") or [])
    return (perms.legiveis(meta, Permission.READ) == meta
            and perms.legiveis(arqs, Permission.DOWNLOAD) == arqs)


def remover_arquivo(lote: LoteExportacao) -> None:
    from indoc import storage

    if lote.chave:
        try:
            storage.obter().remover(lote.chave)
        except Exception:
            logger.warning("Não foi possível remover a exportação %s do storage", lote.id)


def expirar(db: Session) -> int:
    """Apaga do storage os ZIPs vencidos; o registro fica (auditoria)."""
    vencidos = db.query(LoteExportacao).filter(
        LoteExportacao.status == StatusExportacao.CONCLUIDO.value,
        LoteExportacao.expira_em.isnot(None), LoteExportacao.expira_em < utcnow()).all()
    for lote in vencidos:
        remover_arquivo(lote)
        lote.status = StatusExportacao.EXPIRADO.value
        lote.chave = None
    db.commit()
    return len(vencidos)


__all__ = ["ExportacaoInvalida", "OrigemNaoEncontrada", "REVISOES", "enfileirar", "expirar", "gerar",
           "gerar_em_sessao_propria", "montar", "nome_do_zip", "pode_baixar", "remover_arquivo",
           "resolver", "solicitar"]
