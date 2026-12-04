"""Webhook e entrega (FASE 55).

Cada evento publicado vira uma `WebhookEntrega` por webhook inscrito — um
registro de LOG, não só uma fila: o que foi enviado, para onde, quantas
tentativas, a última resposta. Depois de `MAX_TENTATIVAS` a entrega vai para
`morta` (dead-letter) e fica à espera de reenvio manual; nada some sem
deixar rastro.
"""
from enum import StrEnum

from sqlalchemy import JSON, Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import relationship

from indoc.core.database import Base
from indoc.core.time import utcnow


class StatusEntrega(StrEnum):
    PENDENTE = "pendente"     # na fila ou aguardando nova tentativa
    ENTREGUE = "entregue"
    MORTA = "morta"           # dead-letter: esgotou as tentativas


class Webhook(Base):
    __tablename__ = "webhooks"

    id = Column(Integer, primary_key=True)
    nome = Column(String(200), nullable=False)
    url = Column(String(1000), nullable=False)
    eventos = Column(JSON, nullable=False, default=list)
    # Segredo do HMAC. Precisa estar em claro para assinar; nunca volta pela
    # API depois da criação (só o prefixo).
    segredo = Column(String(100), nullable=False)
    ativo = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    created_by_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)


class WebhookEntrega(Base):
    __tablename__ = "webhook_entregas"

    id = Column(Integer, primary_key=True)
    webhook_id = Column(Integer, ForeignKey("webhooks.id"), nullable=False, index=True)
    evento = Column(String(50), nullable=False)
    payload_json = Column(JSON, nullable=False)
    status = Column(String(20), nullable=False, default=StatusEntrega.PENDENTE.value)
    tentativas = Column(Integer, nullable=False, default=0)
    proxima_tentativa_em = Column(DateTime, nullable=True)
    ultimo_status_http = Column(Integer, nullable=True)
    ultimo_erro = Column(Text, nullable=True)
    criada_em = Column(DateTime, default=utcnow, nullable=False)
    entregue_em = Column(DateTime, nullable=True)

    webhook = relationship("Webhook")

    __table_args__ = (Index("ix_entrega_status_proxima", "status", "proxima_tentativa_em"),)


__all__ = ["StatusEntrega", "Webhook", "WebhookEntrega"]
