"""Cópia controlada (FASE 37).

## Controlada × não controlada

- **Não controlada**: qualquer download marcado "CÓPIA NÃO CONTROLADA", com
  quem baixou, quando e qual revisão. Ninguém se compromete a atualizá-la —
  a marca existe para que ninguém a tome por vigente.
- **Controlada**: uma cópia REGISTRADA, numerada por documento, entregue a um
  detentor (pessoa ou local: "sala técnica do canteiro"). Quando o documento
  ganha revisão nova, a cópia fica **desatualizada** e aparece na lista de
  substituição — é o compromisso que define a cópia controlada.

"Desatualizada" não é coluna: é `revisao_id != documento.revisao_atual_id`,
calculado. Gravar seria duplicar um fato que já existe e que poderia divergir.

Nada é apagado: recolher a cópia é status.
"""
from enum import StrEnum

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import relationship

from indoc.core.database import Base
from indoc.core.time import utcnow


class StatusCopia(StrEnum):
    ATIVA = "ativa"
    RECOLHIDA = "recolhida"


class CopiaControlada(Base):
    __tablename__ = "copias_controladas"

    id = Column(Integer, primary_key=True)
    documento_id = Column(Integer, ForeignKey("documentos.id"), nullable=False, index=True)
    numero = Column(Integer, nullable=False)
    revisao_id = Column(Integer, ForeignKey("revisoes.id"), nullable=False)

    detentor_usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    detentor = Column(String(200), nullable=False)   # nome ou local
    observacao = Column(Text, nullable=True)

    status = Column(String(20), nullable=False, default=StatusCopia.ATIVA.value)
    emitida_em = Column(DateTime, default=utcnow, nullable=False)
    emitida_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    atualizada_em = Column(DateTime, nullable=True)   # última troca de revisão
    recolhida_em = Column(DateTime, nullable=True)
    recolhida_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)

    documento = relationship("Documento")
    revisao = relationship("Revisao")
    detentor_usuario = relationship("User", foreign_keys=[detentor_usuario_id])
    emitida_por = relationship("User", foreign_keys=[emitida_por_id])

    __table_args__ = (
        UniqueConstraint("documento_id", "numero", name="uq_copia_documento_numero"),
    )


__all__ = ["CopiaControlada", "StatusCopia"]
