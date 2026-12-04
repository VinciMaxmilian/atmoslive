"""Definição, instância e tarefa de processo (FASE 49).

O BPM do Indoc nasceu preso a documento. Qualidade, contratos, solicitações,
MOC, não conformidade e auditoria são processos SEM documento no centro: um
formulário, anexos, um fluxo e responsáveis.

## O que é reaproveitado

- o **fluxo** é o mesmo `Fluxo`/`Atividade`/`ConfigTransicao` (FASE 9): tipos
  de nó, transições condicionais, prioridade, responsáveis (FASE 11), prazo
  (FASE 12) e o editor visual (FASE 10) — um fluxo desenhado uma vez serve a
  documento ou a processo;
- as **condições** usam o mesmo motor de regras, com `campo:<chave>` lendo o
  formulário do processo;
- os **campos** usam a validação do form builder (FASE 47).

## O que é próprio

`ProcessInstance` guarda os valores como JSON (o formulário é da definição, e
uma definição nova não exige migration), e `ProcessTask` registra cada
passagem por atividade: quem detinha, quando abriu, quando fechou, com que ação
e quem executou. A tarefa aberta é a vez de alguém; as fechadas são o histórico.
"""
from enum import StrEnum

from sqlalchemy import JSON, Boolean, Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import relationship

from indoc.core.database import Base
from indoc.core.time import utcnow


class StatusProcesso(StrEnum):
    ABERTO = "aberto"
    CONCLUIDO = "concluido"
    CANCELADO = "cancelado"


class ProcessDefinition(Base):
    __tablename__ = "definicoes_processo"

    id = Column(Integer, primary_key=True)
    codigo = Column(String(20), nullable=False, unique=True)   # prefixo do número: MOC, RNC...
    nome = Column(String(200), nullable=False)
    descricao = Column(Text, nullable=True)
    fluxo_id = Column(Integer, ForeignKey("fluxos.id"), nullable=False)
    # [{chave, nome, tipo, obrigatorio, opcoes, regex, minimo, maximo, ajuda, secao}]
    campos_json = Column(JSON, nullable=False, default=list)
    projeto_id = Column(Integer, ForeignKey("projetos.id"), nullable=True)
    ativo = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    created_by_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)

    fluxo = relationship("Fluxo")


class ProcessInstance(Base):
    __tablename__ = "processos"

    id = Column(Integer, primary_key=True)
    numero = Column(String(40), nullable=False, unique=True)
    definicao_id = Column(Integer, ForeignKey("definicoes_processo.id"), nullable=False, index=True)
    titulo = Column(String(300), nullable=False)
    valores_json = Column(JSON, nullable=False, default=dict)
    atividade_atual_id = Column(Integer, ForeignKey("atividades.id"), nullable=True)
    status = Column(String(20), nullable=False, default=StatusProcesso.ABERTO.value, index=True)
    projeto_id = Column(Integer, ForeignKey("projetos.id"), nullable=True, index=True)

    # Nomes de propósito iguais aos do documento: os modos de responsável
    # "responsável" e "originador" (FASE 11) funcionam sem adaptação.
    originador_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    responsavel_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)

    criado_em = Column(DateTime, default=utcnow, nullable=False)
    concluido_em = Column(DateTime, nullable=True)
    motivo_cancelamento = Column(Text, nullable=True)

    definicao = relationship("ProcessDefinition")
    atividade_atual = relationship("Atividade")
    originador = relationship("User", foreign_keys=[originador_id])
    tarefas = relationship("ProcessTask", back_populates="processo",
                           order_by="ProcessTask.id", cascade="all, delete-orphan")
    anexos = relationship("ProcessoAnexo", back_populates="processo",
                          order_by="ProcessoAnexo.id", cascade="all, delete-orphan")


class ProcessTask(Base):
    __tablename__ = "tarefas_processo"

    id = Column(Integer, primary_key=True)
    processo_id = Column(Integer, ForeignKey("processos.id"), nullable=False, index=True)
    atividade_id = Column(Integer, ForeignKey("atividades.id"), nullable=False)
    aberta_em = Column(DateTime, default=utcnow, nullable=False)
    vence_em = Column(DateTime, nullable=True)
    concluida_em = Column(DateTime, nullable=True, index=True)
    acao = Column(String(30), nullable=True)
    executada_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    observacao = Column(Text, nullable=True)

    processo = relationship("ProcessInstance", back_populates="tarefas")
    atividade = relationship("Atividade")
    executada_por = relationship("User")


class ProcessoAnexo(Base):
    __tablename__ = "processo_anexos"

    id = Column(Integer, primary_key=True)
    processo_id = Column(Integer, ForeignKey("processos.id"), nullable=False, index=True)
    nome = Column(String(500), nullable=False)
    caminho = Column(String(1000), nullable=False)
    tamanho_bytes = Column(Integer, nullable=True)
    checksum_sha256 = Column(String(64), nullable=True)
    enviado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False)
    enviado_em = Column(DateTime, default=utcnow, nullable=False)

    processo = relationship("ProcessInstance", back_populates="anexos")

    __table_args__ = (UniqueConstraint("processo_id", "caminho", name="uq_anexo_caminho"),)


__all__ = ["ProcessDefinition", "ProcessInstance", "ProcessTask", "ProcessoAnexo", "StatusProcesso"]
