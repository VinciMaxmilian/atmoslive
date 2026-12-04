"""Registro de assinatura (FASE 36).

## O que se assina: a REVISÃO, por um manifesto

Uma revisão tem vários arquivos. Assinar arquivo a arquivo deixaria em aberto
"esta revisão foi assinada?" quando um arquivo entra depois. Aqui se assina um
**manifesto** — documento, revisão e o SHA-256 de cada arquivo naquele
instante —, guardado por inteiro em `manifesto_json`. Se depois entrar, sair
ou mudar um arquivo, a verificação aponta exatamente qual.

## Selo do servidor

`selo` é um HMAC-SHA256 do manifesto + signatário + instante, com a chave do
servidor. Não é assinatura digital: prova que ESTA linha não foi editada no
banco depois de gravada (quem não tem a chave não recalcula o selo), não prova
nada para fora do sistema. Validade jurídica perante terceiros exige provedor
externo (ICP-Brasil, Clicksign, DocuSign) — ver `providers.py`.

## Nada é apagado

Revogar é um status com quem, quando e por quê. A linha continua: a pergunta
"quem tinha assinado isto em março?" precisa ter resposta.
"""
from enum import StrEnum

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import relationship

from indoc.core.database import Base
from indoc.core.time import utcnow


class StatusAssinatura(StrEnum):
    VALIDA = "valida"
    REVOGADA = "revogada"


class AssinaturaDocumento(Base):
    __tablename__ = "assinaturas"

    id = Column(Integer, primary_key=True)
    documento_id = Column(Integer, ForeignKey("documentos.id"), nullable=False, index=True)
    revisao_id = Column(Integer, ForeignKey("revisoes.id"), nullable=False, index=True)
    signatario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    # Congelado: o usuário pode ser renomeado ou removido depois.
    signatario_nome = Column(String(100), nullable=False)

    # Em que qualidade assina: elaboração, verificação, aprovação, emissão...
    papel = Column(String(30), nullable=False)
    comentario = Column(Text, nullable=True)

    provedor = Column(String(30), nullable=False, default="interna")
    referencia_externa = Column(String(200), nullable=True)   # id no provedor externo

    manifesto_json = Column(JSON, nullable=False)
    checksum_manifesto = Column(String(64), nullable=False)
    selo = Column(String(64), nullable=False)

    assinado_em = Column(DateTime, default=utcnow, nullable=False)
    ip = Column(String(45), nullable=True)
    user_agent = Column(String(300), nullable=True)

    status = Column(String(20), nullable=False, default=StatusAssinatura.VALIDA.value)
    revogada_em = Column(DateTime, nullable=True)
    revogada_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    motivo_revogacao = Column(Text, nullable=True)

    documento = relationship("Documento")
    revisao = relationship("Revisao")
    signatario = relationship("User", foreign_keys=[signatario_id])
    revogada_por = relationship("User", foreign_keys=[revogada_por_id])

    __table_args__ = (
        Index("ix_assinatura_revisao_status", "revisao_id", "status"),
    )


__all__ = ["AssinaturaDocumento", "StatusAssinatura"]
