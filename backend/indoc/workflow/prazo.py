"""Prazo de uma atividade em curso (FASE 12).

Uma linha por passagem do documento por uma atividade com prazo. A anterior não
é apagada quando ele avança — vira histórico, e é dela que saem "atraso médio"
e "turnaround" nos indicadores (FASE 85).
"""
from datetime import datetime
from enum import StrEnum
from typing import Optional

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer
from sqlalchemy.orm import relationship

from indoc.core.database import Base
from indoc.core.time import utcnow


class SituacaoPrazo(StrEnum):
    DENTRO = "dentro_do_prazo"
    PROXIMO = "proximo_do_prazo"
    ATRASADO = "atrasado"
    CONCLUIDO = "concluido"
    SEM_PRAZO = "sem_prazo"


class WorkflowDeadline(Base):
    __tablename__ = "workflow_prazos"

    id = Column(Integer, primary_key=True)
    documento_id = Column(Integer, ForeignKey("documentos.id"), nullable=False, index=True)
    atividade_id = Column(Integer, ForeignKey("atividades.id"), nullable=False, index=True)

    iniciado_em = Column(DateTime, nullable=False, default=utcnow)
    vence_em = Column(DateTime, nullable=True, index=True)
    avisar_em = Column(DateTime, nullable=True)
    concluido_em = Column(DateTime, nullable=True)

    # ── FASE 12: controle da varredura ──
    # Aviso antecipado: uma vez só. Repetir a cada passagem do worker
    # transformaria o aviso em ruído, e ruído é ignorado.
    aviso_enviado_em = Column(DateTime, nullable=True)

    # Quantos degraus de escalonamento já dispararam. Como a lista de degraus
    # vem sempre ordenada por `apos_horas`, o índice é a identidade do degrau:
    # é isto que garante um aviso por degrau, e não um por passagem.
    escalonamentos = Column(Integer, nullable=False, default=0)
    ultimo_aviso_em = Column(DateTime, nullable=True)

    documento = relationship("Documento")
    atividade = relationship("Atividade")

    __table_args__ = (
        # O worker de SLA varre "em aberto e já vencidos".
        Index("ix_prazo_aberto", "concluido_em", "vence_em"),
    )

    def situacao(self, agora: Optional[datetime] = None) -> SituacaoPrazo:
        if self.concluido_em is not None:
            return SituacaoPrazo.CONCLUIDO
        if self.vence_em is None:
            return SituacaoPrazo.SEM_PRAZO
        agora = agora or utcnow()
        if agora > self.vence_em:
            return SituacaoPrazo.ATRASADO
        if self.avisar_em and agora >= self.avisar_em:
            return SituacaoPrazo.PROXIMO
        return SituacaoPrazo.DENTRO

    def horas_restantes(self, agora: Optional[datetime] = None) -> Optional[float]:
        if self.vence_em is None or self.concluido_em is not None:
            return None
        delta = self.vence_em - (agora or utcnow())
        return round(delta.total_seconds() / 3600, 1)


def abrir(db, doc, atividade, prazo=None) -> Optional[WorkflowDeadline]:
    """Abre o prazo da atividade em que o documento acabou de entrar.

    Idempotente: se já existe um prazo em aberto para o par
    (documento, atividade), devolve o mesmo — reentrar no mesmo nó por um laço
    do fluxo não deve duplicar a cobrança.
    """
    from datetime import timedelta

    if atividade is None or not atividade.prazo_horas:
        return None

    aberto = db.query(WorkflowDeadline).filter(
        WorkflowDeadline.documento_id == doc.id,
        WorkflowDeadline.atividade_id == atividade.id,
        WorkflowDeadline.concluido_em.is_(None),
    ).first()
    if aberto:
        return aberto

    agora = utcnow()
    avisar = None
    if prazo and atividade.aviso_antecedencia_horas:
        avisar = prazo - timedelta(hours=atividade.aviso_antecedencia_horas)

    registro = WorkflowDeadline(
        documento_id=doc.id, atividade_id=atividade.id,
        iniciado_em=agora, vence_em=prazo, avisar_em=avisar,
    )
    db.add(registro)
    db.flush()
    return registro


def concluir(db, doc, atividade_id: Optional[int]) -> int:
    """Fecha os prazos em aberto do documento naquela atividade."""
    if atividade_id is None:
        return 0
    agora = utcnow()
    abertos = db.query(WorkflowDeadline).filter(
        WorkflowDeadline.documento_id == doc.id,
        WorkflowDeadline.atividade_id == atividade_id,
        WorkflowDeadline.concluido_em.is_(None),
    ).all()
    for registro in abertos:
        registro.concluido_em = agora
    return len(abertos)


__all__ = ["WorkflowDeadline", "SituacaoPrazo", "abrir", "concluir"]
