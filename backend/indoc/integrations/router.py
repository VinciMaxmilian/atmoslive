"""API de integrações e webhooks (FASES 55 e 56). Só administradores.

Integração tem o poder de levar dado para fora; por isso fica com quem
administra a instalação, não com quem administra um projeto.
"""
import secrets
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

import schemas as schemas_legado
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.core.time import utcnow
from indoc.integrations import entrega as entregador
from indoc.integrations.eventos import EVENTOS
from indoc.integrations.models import StatusEntrega, Webhook, WebhookEntrega
from indoc.integrations.providers import PROVEDORES
from indoc.permissions.deps import exige_admin

router = APIRouter(prefix="/integracoes", tags=["integracoes"])


class WebhookIn(BaseModel):
    nome: str = Field(min_length=2, max_length=200)
    url: str = Field(min_length=8, max_length=1000)
    eventos: list[str]
    ativo: bool = True


class EntregaOut(BaseModel):
    id: int
    evento: str
    status: str
    tentativas: int
    proxima_tentativa_em: Optional[datetime] = None
    ultimo_status_http: Optional[int] = None
    ultimo_erro: Optional[str] = None
    criada_em: datetime
    entregue_em: Optional[datetime] = None


def _webhook_out(w: Webhook) -> dict:
    return {"id": w.id, "nome": w.nome, "url": w.url, "eventos": w.eventos or [],
            "ativo": w.ativo, "segredo_prefixo": w.segredo[:6] + "…", "created_at": w.created_at}


def _validar(data: WebhookIn) -> None:
    invalidos = [e for e in data.eventos if e not in EVENTOS]
    if invalidos or not data.eventos:
        raise HTTPException(400, f"Eventos inválidos {invalidos}. Use um ou mais de {list(EVENTOS)}")
    try:
        entregador.validar_url(data.url)
    except entregador.UrlRecusada as e:
        raise HTTPException(400, f"URL recusada: {e}") from None


@router.get("/provedores")
def provedores(_=Depends(exige_admin)):
    return [p.status() for p in PROVEDORES]


@router.get("/eventos")
def eventos(_=Depends(exige_admin)):
    return list(EVENTOS)


@router.get("/webhooks")
def listar(db: Session = Depends(get_db), _=Depends(exige_admin)):
    return [_webhook_out(w) for w in db.query(Webhook).order_by(Webhook.id)]


@router.post("/webhooks", status_code=201)
def criar(data: WebhookIn, db: Session = Depends(get_db), perms=Depends(exige_admin)):
    """O segredo do HMAC é gerado aqui e aparece só nesta resposta."""
    _validar(data)
    w = Webhook(**data.model_dump(), segredo=secrets.token_urlsafe(32), created_by_id=perms.user.id)
    db.add(w)
    db.commit()
    db.refresh(w)
    registrar(db, Action.CRIACAO, user=perms.user, entity_type="webhook", entity_id=w.id,
              after={"nome": w.nome, "url": w.url, "eventos": w.eventos})
    return {**_webhook_out(w), "segredo": w.segredo,
            "aviso": "Guarde o segredo agora: ele não é exibido de novo."}


@router.put("/webhooks/{webhook_id}")
def atualizar(webhook_id: int, data: WebhookIn, db: Session = Depends(get_db),
              perms=Depends(exige_admin)):
    w = db.query(Webhook).filter(Webhook.id == webhook_id).first()
    if w is None:
        raise HTTPException(404, "Webhook não encontrado")
    _validar(data)
    antes = _webhook_out(w)
    for k, v in data.model_dump().items():
        setattr(w, k, v)
    db.commit()
    db.refresh(w)
    registrar(db, Action.EDICAO, user=perms.user, entity_type="webhook", entity_id=w.id,
              before=antes, after=_webhook_out(w))
    return _webhook_out(w)


@router.delete("/webhooks/{webhook_id}", response_model=schemas_legado.OkOut)
def desativar(webhook_id: int, db: Session = Depends(get_db), perms=Depends(exige_admin)):
    """Desativa, não apaga: o log de entregas continua consultável."""
    w = db.query(Webhook).filter(Webhook.id == webhook_id).first()
    if w is None:
        raise HTTPException(404, "Webhook não encontrado")
    w.ativo = False
    db.commit()
    registrar(db, Action.EDICAO, user=perms.user, entity_type="webhook", entity_id=w.id,
              after={"ativo": False})
    return {"ok": True}


@router.get("/webhooks/{webhook_id}/entregas", response_model=list[EntregaOut])
def entregas(webhook_id: int, status: Optional[str] = None,
             limite: int = Query(100, ge=1, le=1000),
             db: Session = Depends(get_db), _=Depends(exige_admin)):
    q = db.query(WebhookEntrega).filter(WebhookEntrega.webhook_id == webhook_id)
    if status:
        q = q.filter(WebhookEntrega.status == status)
    return q.order_by(WebhookEntrega.id.desc()).limit(limite).all()


@router.post("/entregas/{entrega_id}/reenviar", response_model=EntregaOut)
def reenviar(entrega_id: int, db: Session = Depends(get_db), perms=Depends(exige_admin)):
    """Tira da dead-letter (ou adianta a próxima tentativa) e tenta de novo agora."""
    e = db.query(WebhookEntrega).filter(WebhookEntrega.id == entrega_id).first()
    if e is None:
        raise HTTPException(404, "Entrega não encontrada")
    if e.status == StatusEntrega.ENTREGUE:
        raise HTTPException(400, "Entrega já realizada")
    e.status = StatusEntrega.PENDENTE.value
    e.tentativas = 0
    e.proxima_tentativa_em = utcnow()
    db.commit()
    entregador.entregar(db, e)
    db.refresh(e)
    registrar(db, Action.EDICAO, user=perms.user, entity_type="webhook_entrega",
              entity_id=e.id, after={"status": e.status}, metadata={"operacao": "reenvio"})
    return e


@router.post("/webhooks/{webhook_id}/testar", response_model=EntregaOut)
def testar(webhook_id: int, db: Session = Depends(get_db), _=Depends(exige_admin)):
    """Envia um `ping` na hora, para conferir URL e assinatura do lado de lá."""
    w = db.query(Webhook).filter(Webhook.id == webhook_id).first()
    if w is None:
        raise HTTPException(404, "Webhook não encontrado")
    e = WebhookEntrega(webhook_id=w.id, evento="ping",
                       payload_json={"evento": "ping", "dados": {"webhook": w.nome}})
    db.add(e)
    db.commit()
    entregador.entregar(db, e)
    db.refresh(e)
    return e


__all__ = ["router"]
