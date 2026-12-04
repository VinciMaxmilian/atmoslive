"""Filas e dead-letter (FASE 61) — só administrador."""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.jobs import filas, service
from indoc.jobs.models import StatusFalha, TarefaFalha
from indoc.permissions.deps import exige_admin
from indoc.permissions.service import PermissionService

router = APIRouter(prefix="/filas", tags=["filas"])


class FalhaOut(BaseModel):
    id: int
    task_id: Optional[str] = None
    nome: str
    fila: Optional[str] = None
    args_json: list
    kwargs_json: dict
    erro: str
    traceback: Optional[str] = None
    tentativas: int
    status: str
    criada_em: datetime
    resolvida_em: Optional[datetime] = None
    novo_task_id: Optional[str] = None

    model_config = {"from_attributes": True}


@router.get("/estado")
def estado(db: Session = Depends(get_db), _: PermissionService = Depends(exige_admin)):
    falhas = dict(db.query(TarefaFalha.status, func.count()).group_by(TarefaFalha.status).all())
    return {"filas": list(filas.FILAS), "rotas": filas.ROTAS,
            "aguardando": service.tamanho_das_filas(), "falhas": falhas}


@router.get("/falhas", response_model=list[FalhaOut])
def listar(status: str = Query(StatusFalha.PENDENTE.value), nome: Optional[str] = None,
           limite: int = Query(100, ge=1, le=500), db: Session = Depends(get_db),
           _: PermissionService = Depends(exige_admin)):
    q = db.query(TarefaFalha).filter(TarefaFalha.status == status)
    if nome:
        q = q.filter(TarefaFalha.nome == nome)
    return q.order_by(TarefaFalha.id.desc()).limit(limite).all()


def _falha(db: Session, falha_id: int) -> TarefaFalha:
    f = db.get(TarefaFalha, falha_id)
    if f is None:
        raise HTTPException(404, "Falha não encontrada")
    return f


@router.post("/falhas/{falha_id}/reprocessar", response_model=FalhaOut)
def reprocessar(falha_id: int, db: Session = Depends(get_db),
                perms: PermissionService = Depends(exige_admin)):
    f = _falha(db, falha_id)
    try:
        service.reprocessar(db, f, perms.user)
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
    registrar(db, Action.EDICAO, user=perms.user, entity_type="tarefa_falha", entity_id=f.id,
              metadata={"acao": "reprocessar", "tarefa": f.nome, "novo_task_id": f.novo_task_id})
    db.refresh(f)
    return f


@router.post("/falhas/{falha_id}/descartar", response_model=FalhaOut)
def descartar(falha_id: int, db: Session = Depends(get_db),
              perms: PermissionService = Depends(exige_admin)):
    f = _falha(db, falha_id)
    try:
        service.descartar(db, f, perms.user)
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
    registrar(db, Action.EDICAO, user=perms.user, entity_type="tarefa_falha", entity_id=f.id,
              metadata={"acao": "descartar", "tarefa": f.nome})
    return f


__all__ = ["router"]
