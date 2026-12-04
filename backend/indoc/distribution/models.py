"""Matriz de distribuição documental (FASE 11).

Uma linha da matriz diz: *documentos desta disciplina/tipo, neste projeto, vão
para este destinatário*. O exemplo do plano

    Disciplina Mecânica  → Mecânica, Controle Documental, Cliente X
    Disciplina Elétrica  → Elétrica, Controle Documental

vira cinco linhas — uma por par (critério, destinatário).

## Por que uma linha por destinatário

Com uma lista de destinatários dentro da regra, "tirar o Cliente X da
Mecânica" seria editar uma lista e reescrever a linha. Uma linha por
destinatário faz disso um `DELETE` de uma linha só, e a auditoria mostra
exatamente o que saiu.

## Critério vazio casa com tudo

`disciplina_id` nulo = qualquer disciplina; `tipo_documental_id` nulo =
qualquer tipo. "Controle Documental recebe tudo" é uma linha com os dois
nulos, em vez de uma linha por disciplina que alguém esqueceria de replicar
quando a disciplina nova fosse criada.

## Destinatário polimórfico, sem FK

`destinatario_id` aponta para usuário, grupo ou organização externa conforme
`destinatario_tipo` — mesma forma do `ACLEntry.subject_id`. Um grupo ou uma
organização é resolvido para usuários **no momento da distribuição**, não na
gravação da regra: quem entrou no grupo ontem recebe hoje.

## A matriz sugere, a GRD decide

A matriz não emite nada sozinha. Ela alimenta os destinatários de uma GRD em
rascunho, que o controle documental ainda revisa antes de emitir. O que foi
enviado a quem continua registrado na GRD — a matriz é configuração, não
evidência, e por isso pode ser alterada ou excluída.
"""
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from indoc.core.database import Base
from indoc.core.time import utcnow


class TipoDestinatario(StrEnum):
    USUARIO = "usuario"
    GRUPO = "grupo"
    ORGANIZACAO = "organizacao"


TIPOS_DESTINATARIO = tuple(t.value for t in TipoDestinatario)


class RegraDistribuicao(Base):
    __tablename__ = "regras_distribuicao"

    id = Column(Integer, primary_key=True)
    # Nulo = matriz global, usada pelo projeto que não tem matriz própria.
    projeto_id = Column(Integer, ForeignKey("projetos.id"), nullable=True, index=True)

    # Critérios. Nulo = qualquer.
    disciplina_id = Column(Integer, ForeignKey("taxonomia_itens.id"), nullable=True)
    tipo_documental_id = Column(Integer, ForeignKey("taxonomia_itens.id"), nullable=True)

    destinatario_tipo = Column(String(20), nullable=False)
    destinatario_id = Column(Integer, nullable=False)

    # Para que o destinatário recebe (aprovação, informação...). Informativo:
    # a finalidade que vale é a da GRD.
    finalidade_id = Column(Integer, ForeignKey("taxonomia_itens.id"), nullable=True)
    observacao = Column(Text, nullable=True)

    ativo = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    created_by_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)

    projeto = relationship("Projeto")
    disciplina = relationship("TaxonomyItem", foreign_keys=[disciplina_id])
    tipo_documental = relationship("TaxonomyItem", foreign_keys=[tipo_documental_id])
    finalidade = relationship("TaxonomyItem", foreign_keys=[finalidade_id])

    __table_args__ = (
        Index("ix_regra_distribuicao_projeto_ativo", "projeto_id", "ativo"),
    )


__all__ = ["RegraDistribuicao", "TipoDestinatario", "TIPOS_DESTINATARIO"]
