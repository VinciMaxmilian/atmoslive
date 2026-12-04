"""Dead-letter das tarefas assíncronas (FASE 61).

Tarefa que esgotou as tentativas (ou falhou de um jeito que não vale repetir)
vira uma linha aqui: nome, argumentos, erro, traceback. O admin vê, corrige a
causa e manda reprocessar — nada some num log de worker que ninguém lê.
"""
from enum import StrEnum

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Integer, String, Text

from indoc.core.database import Base
from indoc.core.time import utcnow


class StatusFalha(StrEnum):
    PENDENTE = "pendente"          # aguardando decisão do admin
    REPROCESSADA = "reprocessada"  # reenviada à fila
    DESCARTADA = "descartada"      # admin decidiu não refazer


class TarefaFalha(Base):
    __tablename__ = "tarefas_falhas"

    id = Column(Integer, primary_key=True)
    task_id = Column(String(64), nullable=True, index=True)
    nome = Column(String(200), nullable=False, index=True)
    fila = Column(String(50), nullable=True)
    args_json = Column(JSON, nullable=False, default=list)
    kwargs_json = Column(JSON, nullable=False, default=dict)
    erro = Column(String(500), nullable=False)
    traceback = Column(Text, nullable=True)
    tentativas = Column(Integer, nullable=False, default=0)
    status = Column(String(20), nullable=False, default=StatusFalha.PENDENTE.value, index=True)
    criada_em = Column(DateTime, nullable=False, default=utcnow)
    resolvida_em = Column(DateTime, nullable=True)
    resolvida_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    novo_task_id = Column(String(64), nullable=True)
