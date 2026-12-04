"""Políticas de retenção e pendências (FASE 39).

## Nada é eliminado automaticamente

O plano manda: "não excluir automaticamente inicialmente; gerar pendência
para administrador". A varredura só cria `PendenciaRetencao`. Quem decide é
uma pessoa, e a decisão "eliminar" manda o documento para a LIXEIRA (FASE
40) — reversível, auditado —, não para o vazio.

## Política: classe documental + prazo + gatilho + destino

| campo | exemplo |
|---|---|
| escopo | projeto, tipo documental, categoria (vazio = qualquer) |
| prazo | 60 meses |
| gatilho | a partir de quando conta: saída de uso, emissão ou criação |
| destino | eliminar, arquivo permanente, ou revisar |

Mais de uma política casando, vale a mais específica (mais critérios
preenchidos); empate, a mais antiga.
"""
from enum import StrEnum

from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import relationship

from indoc.core.database import Base
from indoc.core.time import utcnow


class Gatilho(StrEnum):
    STATUS_FINAL = "status_final"   # deixou de ser vigente (SUB/OBS/CAN)
    EMISSAO = "emissao"             # data de emissão, ou criação se não houver
    CRIACAO = "criacao"


class Destino(StrEnum):
    ELIMINAR = "eliminar"
    ARQUIVO_PERMANENTE = "arquivo_permanente"
    REVISAR = "revisar"


class StatusPendencia(StrEnum):
    PENDENTE = "pendente"
    ELIMINADO = "eliminado"      # mandado à lixeira
    ARQUIVADO = "arquivado"      # guarda permanente
    MANTIDO = "mantido"          # prorrogado até nova avaliação


class PoliticaRetencao(Base):
    __tablename__ = "politicas_retencao"

    id = Column(Integer, primary_key=True)
    nome = Column(String(200), nullable=False)
    descricao = Column(Text, nullable=True)

    projeto_id = Column(Integer, ForeignKey("projetos.id"), nullable=True)
    tipo_documental_id = Column(Integer, ForeignKey("taxonomia_itens.id"), nullable=True)
    categoria_id = Column(Integer, ForeignKey("taxonomia_itens.id"), nullable=True)

    prazo_meses = Column(Integer, nullable=False)
    gatilho = Column(String(20), nullable=False, default=Gatilho.STATUS_FINAL.value)
    destino = Column(String(30), nullable=False, default=Destino.REVISAR.value)

    ativo = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    created_by_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)

    projeto = relationship("Projeto")
    tipo_documental = relationship("TaxonomyItem", foreign_keys=[tipo_documental_id])
    categoria = relationship("TaxonomyItem", foreign_keys=[categoria_id])


class PendenciaRetencao(Base):
    __tablename__ = "pendencias_retencao"

    id = Column(Integer, primary_key=True)
    # Sem FK de propósito, como no LDItem: a pendência é evidência e sobrevive
    # ao que acontecer com o documento.
    documento_id = Column(Integer, nullable=False, index=True)
    codigo = Column(String(100), nullable=True)
    titulo = Column(String(500), nullable=True)
    politica_id = Column(Integer, ForeignKey("politicas_retencao.id"), nullable=False)

    data_base = Column(Date, nullable=False)
    vence_em = Column(Date, nullable=False)
    destino = Column(String(30), nullable=False)   # copiado: a política pode mudar depois

    status = Column(String(20), nullable=False, default=StatusPendencia.PENDENTE.value, index=True)
    criada_em = Column(DateTime, default=utcnow, nullable=False)
    decidida_em = Column(DateTime, nullable=True)
    decidida_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    justificativa = Column(Text, nullable=True)
    nova_avaliacao_em = Column(Date, nullable=True)

    politica = relationship("PoliticaRetencao")
    decidida_por = relationship("User")

    __table_args__ = (
        Index("ix_pendencia_documento_status", "documento_id", "status"),
    )


__all__ = ["Destino", "Gatilho", "PendenciaRetencao", "PoliticaRetencao", "StatusPendencia"]
