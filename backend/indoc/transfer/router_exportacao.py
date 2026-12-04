"""API de exportação em massa (FASE 58).

| operação | exige |
|---|---|
| solicitar | ler a origem (projeto da LD/GRD/pacote); entram só os documentos que o usuário lê |
| ver / listar | quem pediu (o admin vê a lista de todos) |
| baixar | quem pediu, e a ACL de agora ainda cobrir tudo o que está no ZIP |

Cada pedido e cada download vão para a auditoria (`exportacao`).
"""
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import desc
from sqlalchemy.orm import Session, joinedload

import config
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.auth.deps import get_session_id
from indoc.core import api
from indoc.permissions.deps import get_permissions
from indoc.permissions.service import PermissionService
from indoc.transfer import exportacao as svc
from indoc.transfer.models import LoteExportacao, OrigemExportacao, StatusExportacao

router = APIRouter(prefix="/exportacoes", tags=["exportação"])


class ExportacaoIn(BaseModel):
    origem: str
    projeto_id: Optional[int] = None
    lista_id: Optional[int] = None
    grd_id: Optional[int] = None
    pacote_id: Optional[int] = None
    documento_ids: list[int] = Field(default_factory=list, max_length=20000)
    codigos: list[str] = Field(default_factory=list, max_length=20000)
    revisoes: str = "atual"
    arquivos: bool = True


def exportacao_out(lote: LoteExportacao, perms: Optional[PermissionService] = None) -> dict:
    manifesto = lote.manifesto_json or {}
    return {
        "id": lote.id, "origem": lote.origem, "status": lote.status,
        "parametros": {k: v for k, v in (lote.parametros_json or {}).items()
                       if k not in ("resolvidos", "fixadas")},
        "opcoes": lote.opcoes_json or {}, "nome_arquivo": lote.nome_arquivo,
        "tamanho_bytes": lote.tamanho_bytes, "checksum_sha256": lote.checksum_sha256,
        "total_documentos": lote.total_documentos, "total_arquivos": lote.total_arquivos,
        "omitidos": manifesto.get("omitidos", []), "erro": lote.erro,
        "solicitado_por_id": lote.solicitado_por_id,
        "solicitado_por": lote.solicitado_por.username if lote.solicitado_por else None,
        "criado_em": lote.criado_em, "concluido_em": lote.concluido_em, "expira_em": lote.expira_em,
        "pode_baixar": bool(perms and lote.status == StatusExportacao.CONCLUIDO.value
                            and lote.solicitado_por_id == perms.user.id),
    }


def _lote_ou_404(db: Session, lote_id: int, perms: PermissionService) -> LoteExportacao:
    lote = db.query(LoteExportacao).filter(LoteExportacao.id == lote_id).first()
    if lote is None or not (lote.solicitado_por_id == perms.user.id or perms.is_admin):
        raise HTTPException(404, "Exportação não encontrada")
    return lote


@router.post("", status_code=202)
def solicitar(data: ExportacaoIn, request: Request, background: BackgroundTasks,
              db: Session = Depends(get_db),
              perms: PermissionService = Depends(get_permissions)):
    if data.origem not in {o.value for o in OrigemExportacao}:
        raise HTTPException(422, "origem deve ser selecao, projeto, ld, grd ou pacote")
    parametros = {k: v for k, v in data.model_dump(include={
        "projeto_id", "lista_id", "grd_id", "pacote_id", "documento_ids", "codigos"}).items() if v}
    try:
        lote = svc.solicitar(db, perms, data.origem, parametros,
                             {"revisoes": data.revisoes, "arquivos": data.arquivos})
    except svc.ExportacaoInvalida as e:
        raise HTTPException(404 if isinstance(e, svc.OrigemNaoEncontrada) else 422, str(e)) from None
    db.commit()
    registrar(db, Action.EXPORTACAO, user=perms.user, session_id=get_session_id(request),
              entity_type="exportacao", entity_id=lote.id,
              project_id=parametros.get("projeto_id"),
              metadata={"etapa": "solicitacao", "origem": data.origem, "parametros": parametros,
                        "documentos": lote.total_documentos, "revisoes": data.revisoes,
                        "arquivos": data.arquivos})
    svc.enfileirar(lote.id, background)
    db.refresh(lote)
    return exportacao_out(lote, perms)


@router.get("")
def listar(status: Optional[str] = None, todos: bool = False,
           skip: int = Query(0, ge=0),
           limit: int = Query(config.DEFAULT_PAGE_SIZE, ge=1, le=config.MAX_PAGE_SIZE),
           ordenar: Optional[str] = None, db: Session = Depends(get_db),
           perms: PermissionService = Depends(get_permissions)):
    q = db.query(LoteExportacao).options(joinedload(LoteExportacao.solicitado_por))
    if not (todos and perms.is_admin):
        q = q.filter(LoteExportacao.solicitado_por_id == perms.user.id)
    if status:
        q = q.filter(LoteExportacao.status == status)
    total = q.count()
    q = api.ordenar(q, ordenar, {"criado_em": LoteExportacao.criado_em,
                                 "status": LoteExportacao.status},
                    padrao=[desc(LoteExportacao.criado_em)]).order_by(LoteExportacao.id.desc())
    return {"total": total, "skip": skip, "limit": limit,
            "itens": [exportacao_out(lote, perms) for lote in q.offset(skip).limit(limit).all()]}


@router.get("/{lote_id}")
def detalhe(lote_id: int, db: Session = Depends(get_db),
            perms: PermissionService = Depends(get_permissions)):
    return exportacao_out(_lote_ou_404(db, lote_id, perms), perms)


@router.get("/{lote_id}/download")
def baixar(lote_id: int, request: Request, db: Session = Depends(get_db),
           perms: PermissionService = Depends(get_permissions)):
    from indoc import storage

    lote = _lote_ou_404(db, lote_id, perms)
    if lote.solicitado_por_id != perms.user.id:
        # O admin acompanha a lista, mas o ZIP é de quem pediu: baixar
        # seria levar o recorte de ACL de outra pessoa.
        raise HTTPException(403, "Só quem pediu a exportação pode baixá-la")
    if lote.status == StatusExportacao.EXPIRADO.value:
        raise HTTPException(410, "Exportação expirada — gere outra")
    if lote.status != StatusExportacao.CONCLUIDO.value or not lote.chave:
        raise HTTPException(409, "Exportação ainda não está pronta")
    if not svc.pode_baixar(perms, lote):
        raise HTTPException(403, "Suas permissões mudaram desde a geração — gere outra exportação")
    registrar(db, Action.EXPORTACAO, user=perms.user, session_id=get_session_id(request),
              entity_type="exportacao", entity_id=lote.id,
              metadata={"etapa": "download", "arquivo": lote.nome_arquivo,
                        "documentos": lote.total_documentos, "sha256": lote.checksum_sha256})
    resposta = storage.obter().resposta(lote.chave, lote.nome_arquivo, "application/zip")
    resposta.headers["X-Checksum-SHA256"] = lote.checksum_sha256 or ""
    return resposta


@router.delete("/{lote_id}")
def remover(lote_id: int, db: Session = Depends(get_db),
            perms: PermissionService = Depends(get_permissions)):
    lote = _lote_ou_404(db, lote_id, perms)
    if lote.status in (StatusExportacao.PENDENTE.value, StatusExportacao.PROCESSANDO.value):
        raise HTTPException(409, "Exportação em andamento")
    svc.remover_arquivo(lote)
    db.delete(lote)
    db.commit()
    return {"ok": True}
