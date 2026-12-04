"""Entrega de webhook: assinatura HMAC, retry com backoff, dead-letter (FASE 55).

## Assinatura

    X-Indoc-Evento:     aprovado
    X-Indoc-Entrega:    1234                     (id: idempotência do lado de lá)
    X-Indoc-Timestamp:  1767225600
    X-Indoc-Assinatura: sha256=<hex>

`<hex>` = HMAC-SHA256(segredo, f"{timestamp}.{corpo}"). O receptor recalcula e
compara em tempo constante; o timestamp no texto assinado impede reapresentar
uma entrega antiga (o receptor recusa se estiver longe do relógio dele).

## Retry

Falha (rede ou HTTP fora de 2xx) agenda nova tentativa em 1, 2, 4, 8, 16 min.
Na sexta falha, `morta`. O Celery beat varre as pendentes vencidas.

## SSRF

A URL de um webhook é escolhida por um administrador, mas o servidor é quem
faz a requisição — sem cuidado, vira porta para a rede interna (metadados de
nuvem, painéis de admin). Por padrão só se entrega a endereço PÚBLICO;
`WEBHOOK_PERMITIR_REDE_INTERNA=true` libera para instalações on-premise que
integram com sistemas internos. A checagem roda na criação E na entrega (o
DNS pode mudar entre uma e outra).
"""
import hashlib
import hmac
import ipaddress
import json
import logging
import socket
import time
from datetime import timedelta
from typing import Optional
from urllib.parse import urlparse

import config
from indoc.core.time import utcnow
from indoc.integrations.models import StatusEntrega, WebhookEntrega

logger = logging.getLogger("indoc.webhooks")

MAX_TENTATIVAS = 6
TIMEOUT_S = 10
# Ponto de injeção para os testes: um `httpx.MockTransport`.
_transporte = None


class UrlRecusada(ValueError):
    pass


def validar_url(url: str) -> None:
    alvo = urlparse(url)
    if alvo.scheme not in ("http", "https") or not alvo.hostname:
        raise UrlRecusada("use uma URL http(s) completa")
    if config.WEBHOOK_PERMITIR_REDE_INTERNA:
        return
    try:
        enderecos = {i[4][0] for i in socket.getaddrinfo(alvo.hostname, alvo.port or 443)}
    except socket.gaierror:
        raise UrlRecusada("host não resolve") from None
    for e in enderecos:
        ip = ipaddress.ip_address(e.split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise UrlRecusada(f"endereço interno ({ip}) não é permitido para webhook")


def assinar(segredo: str, timestamp: int, corpo: bytes) -> str:
    mac = hmac.new(segredo.encode(), f"{timestamp}.".encode() + corpo, hashlib.sha256)
    return f"sha256={mac.hexdigest()}"


def entregar(db, entrega: WebhookEntrega) -> bool:
    """Uma tentativa. Atualiza a entrega; devolve True se entregue."""
    import httpx

    if entrega.status != StatusEntrega.PENDENTE:
        return entrega.status == StatusEntrega.ENTREGUE
    webhook = entrega.webhook
    corpo = json.dumps(entrega.payload_json, ensure_ascii=False, default=str).encode()
    ts = int(time.time())
    cabecalhos = {
        "Content-Type": "application/json",
        "User-Agent": "Indoc-Webhook/1",
        "X-Indoc-Evento": entrega.evento,
        "X-Indoc-Entrega": str(entrega.id),
        "X-Indoc-Timestamp": str(ts),
        "X-Indoc-Assinatura": assinar(webhook.segredo, ts, corpo),
    }
    entrega.tentativas += 1
    erro: Optional[str] = None
    try:
        validar_url(webhook.url)
        with httpx.Client(timeout=TIMEOUT_S, transport=_transporte, follow_redirects=False) as c:
            r = c.post(webhook.url, content=corpo, headers=cabecalhos)
        entrega.ultimo_status_http = r.status_code
        if 200 <= r.status_code < 300:
            entrega.status = StatusEntrega.ENTREGUE.value
            entrega.entregue_em = utcnow()
            entrega.ultimo_erro = None
            entrega.proxima_tentativa_em = None
            db.commit()
            return True
        erro = f"HTTP {r.status_code}: {r.text[:300]}"
    except UrlRecusada as e:
        erro = f"URL recusada: {e}"
    except Exception as e:
        erro = f"{type(e).__name__}: {e}"[:500]

    entrega.ultimo_erro = erro
    if entrega.tentativas >= MAX_TENTATIVAS:
        entrega.status = StatusEntrega.MORTA.value
        entrega.proxima_tentativa_em = None
        logger.warning("Webhook %s: entrega %s morta após %s tentativas", webhook.id,
                       entrega.id, entrega.tentativas)
    else:
        entrega.proxima_tentativa_em = utcnow() + timedelta(minutes=2 ** (entrega.tentativas - 1))
    db.commit()
    return False


def pendentes_vencidas(db, limite: int = 200) -> list[WebhookEntrega]:
    return db.query(WebhookEntrega).filter(
        WebhookEntrega.status == StatusEntrega.PENDENTE.value,
        WebhookEntrega.proxima_tentativa_em.isnot(None),
        WebhookEntrega.proxima_tentativa_em <= utcnow(),
    ).order_by(WebhookEntrega.proxima_tentativa_em).limit(limite).all()


__all__ = ["MAX_TENTATIVAS", "UrlRecusada", "assinar", "entregar", "pendentes_vencidas", "validar_url"]
