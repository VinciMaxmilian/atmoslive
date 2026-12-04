"""Delegação de atividades (FASE 15).

Delegar não transfere a responsabilidade: o titular continua respondendo, e o
delegado ganha a capacidade de agir **em nome dele**, por um período. Por isso
a linha guarda os dois, e o registro sobrevive ao fim da vigência — é evidência
de quem podia agir quando algo foi assinado.

Escopo:

- sem `documento_id` e sem `atividade_id`: tudo (férias);
- com `atividade_id`: só aquela etapa do fluxo;
- com `documento_id`: só aquele documento.
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import relationship

from indoc.core.database import Base
from indoc.core.time import utcnow


class Delegacao(Base):
    __tablename__ = "delegacoes"

    id = Column(Integer, primary_key=True)
    titular_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    delegado_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)

    atividade_id = Column(Integer, ForeignKey("atividades.id"), nullable=True)
    documento_id = Column(Integer, ForeignKey("documentos.id"), nullable=True)

    inicio = Column(DateTime, nullable=False, default=utcnow)
    fim = Column(DateTime, nullable=True)
    motivo = Column(Text, nullable=True)

    ativa = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=utcnow)
    criada_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    revogada_em = Column(DateTime, nullable=True)

    titular = relationship("User", foreign_keys=[titular_id])
    delegado = relationship("User", foreign_keys=[delegado_id])
    criada_por = relationship("User", foreign_keys=[criada_por_id])
    atividade = relationship("Atividade")
    documento = relationship("Documento")

    __table_args__ = (
        Index("ix_delegacao_delegado_ativa", "delegado_id", "ativa"),
        Index("ix_delegacao_titular_ativa", "titular_id", "ativa"),
    )

    def vigente(self, agora: Optional[datetime] = None) -> bool:
        if not self.ativa or self.revogada_em is not None:
            return False
        agora = agora or utcnow()
        if self.inicio and agora < self.inicio:
            return False
        if self.fim and agora > self.fim:
            return False
        return True


def titulares_de(db, delegado_id: int, doc=None, atividade_id=None) -> list[int]:
    """Por quem este usuário pode agir agora.

    Só delegações vigentes e cujo escopo alcança o documento/atividade em
    questão. Devolve ids de titular.
    """
    candidatas = db.query(Delegacao).filter(
        Delegacao.delegado_id == delegado_id,
        Delegacao.ativa.is_(True),
        Delegacao.revogada_em.is_(None),
    ).all()

    titulares = []
    for d in candidatas:
        if not d.vigente():
            continue
        if d.documento_id is not None and (doc is None or d.documento_id != doc.id):
            continue
        if d.atividade_id is not None and d.atividade_id != atividade_id:
            continue
        titulares.append(d.titular_id)
    return titulares


__all__ = ["Delegacao", "titulares_de"]
