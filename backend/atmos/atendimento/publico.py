"""Entradas públicas do Atendimento (sem login): webhooks dos canais e o chat
do site. Barradas pelo guard de módulo quando o Atendimento não está ativo."""
import hmac
import json
import logging
import uuid
from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

import config
from atmos.atendimento import canais, motor
from atmos.atendimento import schemas as s
from atmos.atendimento.models import Conversa, Mensagem
from database import get_db

logger = logging.getLogger("atmos.atendimento.publico")

router = APIRouter(tags=["atendimento-publico"])

PREFIXO_WEB = "web:"


def _enfileirar(msg: canais.MensagemRecebida) -> None:
    from atmos import tarefas
    tarefas.processar_mensagem.delay(msg.como_dict() | {"bruto": msg.bruto})


@router.get("/webhook/meta")
def meta_verificar(modo: Optional[str] = Query(None, alias="hub.mode"),
                   token: Optional[str] = Query(None, alias="hub.verify_token"),
                   desafio: Optional[str] = Query(None, alias="hub.challenge")):
    if (modo == "subscribe" and config.META_VERIFY_TOKEN
            and hmac.compare_digest(token or "", config.META_VERIFY_TOKEN)):
        return PlainTextResponse(desafio or "")
    return PlainTextResponse("Forbidden", status_code=403)


@router.post("/webhook/meta")
async def meta_receber(request: Request):
    corpo = await request.body()
    if not canais.assinatura_meta_valida(corpo, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(401, "Assinatura inválida")
    try:
        payload = json.loads(corpo)
    except ValueError:
        return {"status": "ignorado"}
    msg = canais.ler_meta(payload) if isinstance(payload, dict) else None
    if msg is None:
        return {"status": "ignorado"}
    _enfileirar(msg)
    return {"status": "enfileirado"}


@router.post("/webhook/evolution")
def evolution_receber(payload: dict[str, Any], apikey: Optional[str] = Header(default=None)):
    if config.EVOLUTION_WEBHOOK_TOKEN and not hmac.compare_digest(apikey or "", config.EVOLUTION_WEBHOOK_TOKEN):
        raise HTTPException(401, "Token inválido")
    msg = canais.ler_evolution(payload)
    if msg is None:
        return {"status": "ignorado"}
    _enfileirar(msg)
    return {"status": "enfileirado"}


def _chave_publica(x_api_key: Optional[str] = Header(default=None, alias="X-Api-Key")) -> None:
    if not config.ATENDIMENTO_CHAVE_PUBLICA:
        raise HTTPException(503, "Chat público desligado (ATENDIMENTO_CHAVE_PUBLICA)")
    if not hmac.compare_digest(x_api_key or "", config.ATENDIMENTO_CHAVE_PUBLICA):
        raise HTTPException(401, "Chave inválida")


@router.post("/atendimento/publico/chat", response_model=s.ChatPublicoOut,
             dependencies=[Depends(_chave_publica)])
def chat(data: s.ChatPublicoIn, db: Session = Depends(get_db)):
    conversa_id = data.conversa_id or uuid.uuid4().hex
    r = motor.receber(db, contato=f"{PREFIXO_WEB}{conversa_id}", texto=data.mensagem,
                      canal="web", nome=data.nome)
    status = r.conversa.status if r.conversa else "aberta"
    respostas = r.respostas
    if r.acao == "silenciosa" and not respostas:
        respostas = [motor.configuracao(db).mensagem_escalada]
    return {"conversa_id": conversa_id, "respostas": respostas, "status": status}


@router.get("/atendimento/publico/chat/{conversa_id}/mensagens",
            dependencies=[Depends(_chave_publica)])
def chat_historico(conversa_id: str, db: Session = Depends(get_db)):
    c = db.query(Conversa).filter(Conversa.contato == f"{PREFIXO_WEB}{conversa_id}").order_by(
        Conversa.id.desc()).first()
    if c is None:
        return []
    msgs = db.query(Mensagem).filter(Mensagem.conversa_id == c.id,
                                     Mensagem.papel != "sistema").order_by(Mensagem.id).all()
    return [{"papel": m.papel, "conteudo": m.conteudo, "criado_em": m.criado_em} for m in msgs]
