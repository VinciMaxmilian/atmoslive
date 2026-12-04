"""API de importação em massa e de migração (FASES 57 e 83).

| operação | exige |
|---|---|
| importação: enviar, mapear, validar, executar | autenticado; cada LINHA exige `create` no projeto dela |
| migração (`tipo=migracao`) | admin — preserva autoria, datas e status de origem |
| ver um lote | quem criou, ou admin (o lote de outro é 404) |
| perfis de mapeamento | ler: qualquer autenticado; alterar: quem criou ou admin |

A permissão é conferida na validação E de novo na execução, pelo usuário que
criou o lote — o worker não importa como "sistema".
"""
import shutil
import tempfile
from pathlib import Path
from typing import Optional

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import desc
from sqlalchemy.orm import Session

import config
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.auth.deps import get_session_id
from indoc.core import api
from indoc.permissions.deps import get_permissions
from indoc.permissions.service import PermissionService
from indoc.transfer import destinos as D
from indoc.transfer import importacao as svc
from indoc.transfer import leitura, relatorio
from indoc.transfer.models import (
    LinhaImportacao,
    LoteImportacao,
    MapeamentoImportacao,
    StatusLinha,
    TipoLote,
)

router = APIRouter(prefix="/importacoes", tags=["importação e migração"])

LINHAS_NA_PREVIA = 50


class MapeamentoIn(BaseModel):
    mapeamento: dict[str, str] = Field(default_factory=dict)
    padroes: Optional[dict[str, Optional[str]]] = None
    mapa_valores: Optional[dict[str, dict[str, Optional[str]]]] = None
    opcoes: Optional[dict] = None


class PerfilMapeamentoIn(MapeamentoIn):
    nome: str = Field(min_length=1, max_length=200)
    tipo: str = TipoLote.IMPORTACAO.value
    descricao: Optional[str] = Field(default=None, max_length=2000)


def _exigir_tipo(tipo: str, perms: PermissionService) -> None:
    if tipo not in (TipoLote.IMPORTACAO.value, TipoLote.MIGRACAO.value):
        raise HTTPException(422, "tipo deve ser 'importacao' ou 'migracao'")
    if tipo == TipoLote.MIGRACAO.value and not perms.is_admin:
        raise HTTPException(403, "Migração de sistema anterior é restrita ao admin")


def _lote_ou_404(db: Session, lote_id: int, perms: PermissionService) -> LoteImportacao:
    lote = db.query(LoteImportacao).filter(LoteImportacao.id == lote_id).first()
    if lote is None or not (perms.is_admin or lote.criado_por_id == perms.user.id):
        raise HTTPException(404, "Lote não encontrado")
    if lote.tipo == TipoLote.MIGRACAO.value and not perms.is_admin:
        raise HTTPException(404, "Lote não encontrado")
    return lote


def _recusa(e: Exception) -> HTTPException:
    return HTTPException(409 if isinstance(e, svc.EstadoInvalido) else 422, str(e))


def lote_out(lote: LoteImportacao) -> dict:
    return {
        "id": lote.id, "tipo": lote.tipo, "status": lote.status,
        "nome_arquivo": lote.nome_arquivo, "formato": lote.formato, "planilha": lote.planilha,
        "colunas": lote.colunas_json or [], "total_linhas": lote.total_linhas,
        "mapeamento": lote.mapeamento_json or {}, "padroes": lote.padroes_json or {},
        "mapa_valores": lote.mapa_valores_json or {}, "opcoes": lote.opcoes_json or {},
        "linhas_validas": lote.linhas_validas, "linhas_erro": lote.linhas_erro,
        "linhas_aviso": lote.linhas_aviso, "linhas_ok": lote.linhas_ok,
        "documentos_criados": lote.documentos_criados, "revisoes_criadas": lote.revisoes_criadas,
        "arquivos_importados": lote.arquivos_importados, "erro": lote.erro,
        "criado_por_id": lote.criado_por_id,
        "criado_por": lote.criado_por.username if lote.criado_por else None,
        "criado_em": lote.criado_em, "validado_em": lote.validado_em,
        "iniciado_em": lote.iniciado_em, "concluido_em": lote.concluido_em,
    }


def linha_out(linha: LinhaImportacao) -> dict:
    return {"numero": linha.numero, "status": linha.status, "grupo": linha.grupo,
            "dados": linha.dados_json or {}, "erros": linha.erros_json or [],
            "avisos": linha.avisos_json or [], "documento_id": linha.documento_id}


def perfil_out(m: MapeamentoImportacao) -> dict:
    return {"id": m.id, "nome": m.nome, "tipo": m.tipo, "descricao": m.descricao,
            "mapeamento": m.mapeamento_json or {}, "padroes": m.padroes_json or {},
            "mapa_valores": m.mapa_valores_json or {}, "opcoes": m.opcoes_json or {},
            "criado_por_id": m.criado_por_id, "atualizado_em": m.atualizado_em or m.criado_em}


# ────────────────────────── catálogo ──────────────────────────

@router.get("/destinos")
def destinos(tipo: str = TipoLote.IMPORTACAO.value, db: Session = Depends(get_db),
             perms: PermissionService = Depends(get_permissions)):
    """Campos do Indoc que uma coluna pode alimentar, e os campos dinâmicos."""
    return {"destinos": D.catalogo(tipo == TipoLote.MIGRACAO.value),
            "campos_dinamicos": svc.nomes_de_campos(db)}


@router.get("/modelo.csv")
def modelo(tipo: str = TipoLote.IMPORTACAO.value,
           perms: PermissionService = Depends(get_permissions)):
    """Planilha vazia com os cabeçalhos que a sugestão reconhece."""
    eh_migracao = tipo == TipoLote.MIGRACAO.value
    colunas = [c for c in D.COLUNAS_EXPORTACAO if D.destino_valido(c, eh_migracao)]
    conteudo = ("﻿" + ";".join(colunas) + "\r\n").encode("utf-8")
    return Response(conteudo, media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="modelo-{tipo}.csv"'})


# ────────────────────────── perfis de mapeamento ──────────────────────────

@router.get("/mapeamentos")
def listar_perfis(tipo: Optional[str] = None, db: Session = Depends(get_db),
                  perms: PermissionService = Depends(get_permissions)):
    q = db.query(MapeamentoImportacao)
    if tipo:
        q = q.filter(MapeamentoImportacao.tipo == tipo)
    if not perms.is_admin:
        q = q.filter(MapeamentoImportacao.tipo == TipoLote.IMPORTACAO.value)
    return [perfil_out(m) for m in q.order_by(MapeamentoImportacao.nome).all()]


def _perfil_ou_404(db: Session, perfil_id: int, perms: PermissionService) -> MapeamentoImportacao:
    m = db.query(MapeamentoImportacao).filter(MapeamentoImportacao.id == perfil_id).first()
    if m is None or (m.tipo == TipoLote.MIGRACAO.value and not perms.is_admin):
        raise HTTPException(404, "Perfil de mapeamento não encontrado")
    return m


def _aplicar_perfil(m: MapeamentoImportacao, data: PerfilMapeamentoIn) -> None:
    eh_migracao = data.tipo == TipoLote.MIGRACAO.value
    for destino in [*data.mapeamento.values(), *(data.padroes or {}), *(data.mapa_valores or {})]:
        if destino and not D.destino_valido(destino, eh_migracao):
            raise HTTPException(422, f"Destino desconhecido: '{destino}'")
    m.nome, m.tipo, m.descricao = data.nome.strip(), data.tipo, data.descricao
    m.mapeamento_json = {k: v for k, v in data.mapeamento.items() if v}
    m.padroes_json = data.padroes or {}
    m.mapa_valores_json = data.mapa_valores or {}
    m.opcoes_json = data.opcoes or {}


@router.post("/mapeamentos", status_code=201)
def criar_perfil(data: PerfilMapeamentoIn, db: Session = Depends(get_db),
                 perms: PermissionService = Depends(get_permissions)):
    _exigir_tipo(data.tipo, perms)
    if db.query(MapeamentoImportacao.id).filter(MapeamentoImportacao.nome == data.nome.strip()).first():
        raise HTTPException(409, "Já existe um perfil com este nome")
    m = MapeamentoImportacao(criado_por_id=perms.user.id)
    _aplicar_perfil(m, data)
    db.add(m)
    db.commit()
    return perfil_out(m)


@router.put("/mapeamentos/{perfil_id}")
def atualizar_perfil(perfil_id: int, data: PerfilMapeamentoIn, db: Session = Depends(get_db),
                     perms: PermissionService = Depends(get_permissions)):
    m = _perfil_ou_404(db, perfil_id, perms)
    if not (perms.is_admin or m.criado_por_id == perms.user.id):
        raise HTTPException(403, "Só quem criou o perfil (ou o admin) pode alterá-lo")
    _exigir_tipo(data.tipo, perms)
    _aplicar_perfil(m, data)
    db.commit()
    return perfil_out(m)


@router.delete("/mapeamentos/{perfil_id}")
def remover_perfil(perfil_id: int, db: Session = Depends(get_db),
                   perms: PermissionService = Depends(get_permissions)):
    m = _perfil_ou_404(db, perfil_id, perms)
    if not (perms.is_admin or m.criado_por_id == perms.user.id):
        raise HTTPException(403, "Só quem criou o perfil (ou o admin) pode removê-lo")
    db.delete(m)
    db.commit()
    return {"ok": True}


# ────────────────────────── lotes ──────────────────────────

@router.get("")
def listar(tipo: Optional[str] = None, status: Optional[str] = None,
           skip: int = Query(0, ge=0),
           limit: int = Query(config.DEFAULT_PAGE_SIZE, ge=1, le=config.MAX_PAGE_SIZE),
           ordenar: Optional[str] = None, db: Session = Depends(get_db),
           perms: PermissionService = Depends(get_permissions)):
    from sqlalchemy.orm import joinedload

    q = db.query(LoteImportacao).options(joinedload(LoteImportacao.criado_por))
    if not perms.is_admin:
        q = q.filter(LoteImportacao.criado_por_id == perms.user.id,
                     LoteImportacao.tipo == TipoLote.IMPORTACAO.value)
    if tipo:
        q = q.filter(LoteImportacao.tipo == tipo)
    if status:
        q = q.filter(LoteImportacao.status == status)
    total = q.count()
    q = api.ordenar(q, ordenar, {"criado_em": LoteImportacao.criado_em,
                                 "status": LoteImportacao.status,
                                 "nome_arquivo": LoteImportacao.nome_arquivo},
                    padrao=[desc(LoteImportacao.criado_em)]).order_by(LoteImportacao.id.desc())
    return {"total": total, "skip": skip, "limit": limit,
            "itens": [lote_out(lote) for lote in q.offset(skip).limit(limit).all()]}


@router.post("", status_code=201)
async def enviar(request: Request, arquivo: UploadFile = File(...),
                 tipo: str = Form(TipoLote.IMPORTACAO.value),
                 planilha: Optional[str] = Form(None),
                 perfil_id: Optional[int] = Form(None),
                 db: Session = Depends(get_db),
                 perms: PermissionService = Depends(get_permissions)):
    """Recebe o CSV/XLSX/ZIP, lê o cabeçalho e devolve a amostra e o
    mapeamento sugerido. Nada é importado aqui."""
    _exigir_tipo(tipo, perms)
    nome = arquivo.filename or "importacao"
    try:
        leitura.formato_de(nome)
    except leitura.ArquivoInvalido as e:
        raise HTTPException(415, str(e)) from None
    tmpdir = Path(tempfile.mkdtemp(prefix="indoc-importacao-"))
    try:
        tmp = tmpdir / "origem"
        limite = config.IMPORTACAO_MAX_MB * 1024 * 1024
        tamanho = 0
        with open(tmp, "wb") as f:
            while bloco := await arquivo.read(1024 * 1024):
                tamanho += len(bloco)
                if tamanho > limite:
                    raise HTTPException(413, f"Arquivo passa de {config.IMPORTACAO_MAX_MB} MB "
                                             "(IMPORTACAO_MAX_MB)")
                f.write(bloco)
        try:
            lote, tabela = svc.criar_lote(db, perms.user, nome, tmp, tipo, planilha)
        except (leitura.ArquivoInvalido, svc.LoteInvalido) as e:
            raise HTTPException(422, str(e)) from None
        if perfil_id:
            m = _perfil_ou_404(db, perfil_id, perms)
            colunas = set(lote.colunas_json or [])
            lote.mapeamento_json = {c: d for c, d in (m.mapeamento_json or {}).items()
                                    if c in colunas}
            lote.padroes_json = m.padroes_json or {}
            lote.mapa_valores_json = m.mapa_valores_json or {}
            lote.opcoes_json = m.opcoes_json or {}
        db.commit()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    registrar(db, Action.IMPORTACAO, user=perms.user, session_id=get_session_id(request),
              entity_type="importacao_lote", entity_id=lote.id,
              metadata={"etapa": "envio", "tipo": tipo, "arquivo": lote.nome_arquivo,
                        "linhas": lote.total_linhas})
    return {"lote": lote_out(lote), "amostra": svc.amostra(tabela),
            "destinos": D.catalogo(tipo == TipoLote.MIGRACAO.value)}


@router.get("/{lote_id}")
def detalhe(lote_id: int, db: Session = Depends(get_db),
            perms: PermissionService = Depends(get_permissions)):
    return lote_out(_lote_ou_404(db, lote_id, perms))


@router.get("/{lote_id}/amostra")
def ver_amostra(lote_id: int, n: int = Query(svc.AMOSTRA, ge=1, le=200),
                db: Session = Depends(get_db),
                perms: PermissionService = Depends(get_permissions)):
    lote = _lote_ou_404(db, lote_id, perms)
    with svc.abrir_tabela(lote) as (tabela, _):
        return {"colunas": tabela.colunas, "linhas": svc.amostra(tabela, n)}


@router.put("/{lote_id}/mapeamento")
def mapear(lote_id: int, data: MapeamentoIn, db: Session = Depends(get_db),
           perms: PermissionService = Depends(get_permissions)):
    lote = _lote_ou_404(db, lote_id, perms)
    try:
        svc.definir_mapeamento(db, lote, data.mapeamento, data.padroes, data.mapa_valores,
                               data.opcoes)
    except svc.LoteInvalido as e:
        raise _recusa(e) from None
    db.commit()
    return lote_out(lote)


@router.post("/{lote_id}/validar")
def validar(lote_id: int, db: Session = Depends(get_db),
            perms: PermissionService = Depends(get_permissions)):
    """Pré-visualização: valida linha a linha e não grava documento nenhum."""
    lote = _lote_ou_404(db, lote_id, perms)
    try:
        totais = svc.validar(db, lote, perms)
    except svc.LoteInvalido as e:
        raise _recusa(e) from None
    except leitura.ArquivoInvalido as e:
        raise HTTPException(422, str(e)) from None
    db.commit()
    primeiras = db.query(LinhaImportacao).filter(LinhaImportacao.lote_id == lote.id).order_by(
        LinhaImportacao.numero).limit(LINHAS_NA_PREVIA).all()
    return {"lote": lote_out(lote), "totais": totais,
            "linhas": [linha_out(linha) for linha in primeiras]}


@router.get("/{lote_id}/linhas")
def linhas(lote_id: int, status: Optional[str] = None,
           skip: int = Query(0, ge=0),
           limit: int = Query(config.DEFAULT_PAGE_SIZE, ge=1, le=config.MAX_PAGE_SIZE),
           db: Session = Depends(get_db),
           perms: PermissionService = Depends(get_permissions)):
    lote = _lote_ou_404(db, lote_id, perms)
    q = db.query(LinhaImportacao).filter(LinhaImportacao.lote_id == lote.id)
    if status == "com_aviso":
        q = q.filter(LinhaImportacao.avisos_json.isnot(None))
    elif status:
        q = q.filter(LinhaImportacao.status == status)
    total = q.count()
    itens = q.order_by(LinhaImportacao.numero).offset(skip).limit(limit).all()
    return {"total": total, "skip": skip, "limit": limit, "itens": [linha_out(i) for i in itens]}


@router.post("/{lote_id}/executar", status_code=202)
def executar(lote_id: int, request: Request, background: BackgroundTasks,
             db: Session = Depends(get_db),
             perms: PermissionService = Depends(get_permissions)):
    lote = _lote_ou_404(db, lote_id, perms)
    try:
        svc.solicitar_execucao(db, lote)
    except svc.LoteInvalido as e:
        raise _recusa(e) from None
    db.commit()
    registrar(db, Action.IMPORTACAO, user=perms.user, session_id=get_session_id(request),
              entity_type="importacao_lote", entity_id=lote.id,
              metadata={"etapa": "execucao", "tipo": lote.tipo,
                        "linhas_validas": lote.linhas_validas, "linhas_erro": lote.linhas_erro})
    svc.enfileirar(lote.id, background)
    db.refresh(lote)
    return lote_out(lote)


@router.get("/{lote_id}/relatorio")
def ver_relatorio(lote_id: int, formato: str = "json", todas: bool = False,
                  db: Session = Depends(get_db),
                  perms: PermissionService = Depends(get_permissions)):
    """Inconsistências: agrupadas (json) ou linha a linha (csv)."""
    lote = _lote_ou_404(db, lote_id, perms)
    if formato == "csv":
        return Response(relatorio.csv_linhas(db, lote, apenas_problemas=not todas),
                        media_type="text/csv; charset=utf-8", headers={
                            "Content-Disposition":
                                f'attachment; filename="inconsistencias-lote-{lote.id}.csv"'})
    return relatorio.resumo(db, lote)


@router.delete("/{lote_id}")
def remover(lote_id: int, db: Session = Depends(get_db),
            perms: PermissionService = Depends(get_permissions)):
    lote = _lote_ou_404(db, lote_id, perms)
    try:
        svc.remover(db, lote)
    except svc.LoteInvalido as e:
        raise _recusa(e) from None
    db.commit()
    return {"ok": True}


__all__ = ["router", "StatusLinha"]
