"""Organização externa e acesso ao portal (FASES 26 e 27).

## O que faz alguém "externo"

`User.organizacao_externa_id` preenchido. Não há um booleano `externo` ao lado:
dois campos que significam a mesma coisa acabam discordando, e o dia em que
discordarem o que sobra é um fornecedor enxergando a base inteira. A origem da
verdade é uma só.

## Por que o escopo é da organização, não do usuário

Contrata-se a Construtora X para a obra Ponte, não o engenheiro fulano. Quando
entra mais um funcionário da Construtora X, ele já nasce com o acesso certo, e
quando o contrato acaba uma linha desativa todo mundo de uma vez. Restringir um
usuário específico continua possível pela ACL (uma negação no documento), que é
a exceção — e exceção não deve ser o mecanismo principal.

## Por que `perfil_id` fica no acesso

A FASE 27 pede que o que o cliente pode fazer seja configurável **por projeto**:
consulta num, análise e aprovação noutro. Guardar o perfil na linha de acesso é
exatamente isso. Nulo, cai no perfil padrão do tipo da organização
(`fornecedor` ou `cliente`).
"""
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from indoc.core.database import Base
from indoc.core.time import utcnow
from indoc.permissions.constants import PERFIL_CLIENTE, PERFIL_FORNECEDOR


class TipoOrganizacao(StrEnum):
    FORNECEDOR = "fornecedor"
    CLIENTE = "cliente"


TIPOS_ORGANIZACAO = tuple(t.value for t in TipoOrganizacao)

# Perfil aplicado quando o acesso não escolhe um.
PERFIL_PADRAO_POR_TIPO: dict[str, str] = {
    TipoOrganizacao.FORNECEDOR.value: PERFIL_FORNECEDOR,
    TipoOrganizacao.CLIENTE.value: PERFIL_CLIENTE,
}


class OrganizacaoExterna(Base):
    """Empresa de fora que acessa o Indoc: fornecedora ou cliente."""

    __tablename__ = "organizacoes_externas"
    id = Column(Integer, primary_key=True)
    nome = Column(String(200), unique=True, nullable=False)
    tipo = Column(String(20), nullable=False)
    documento = Column(String(30), nullable=True)  # CNPJ, quando houver
    contato_email = Column(String(200), nullable=True)
    observacao = Column(Text, nullable=True)
    ativo = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow)

    usuarios = relationship("User", back_populates="organizacao_externa")
    acessos = relationship(
        "AcessoPortal", back_populates="organizacao", cascade="all, delete-orphan"
    )

    @property
    def perfil_padrao(self) -> str:
        return PERFIL_PADRAO_POR_TIPO.get(self.tipo, PERFIL_CLIENTE)


class AcessoPortal(Base):
    """Um projeto liberado a uma organização externa, com o perfil que vale ali.

    `ativo=False` corta o acesso sem apagar o registro: saber que a Construtora
    X teve acesso à Ponte entre março e agosto é informação de auditoria, e
    `DELETE` a destruiria.
    """

    __tablename__ = "acessos_portal"
    id = Column(Integer, primary_key=True)
    organizacao_id = Column(
        Integer, ForeignKey("organizacoes_externas.id"), nullable=False, index=True
    )
    projeto_id = Column(Integer, ForeignKey("projetos.id"), nullable=False, index=True)
    perfil_id = Column(Integer, ForeignKey("perfis.id"), nullable=True)
    ativo = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow)
    created_by_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)

    organizacao = relationship("OrganizacaoExterna", back_populates="acessos")
    projeto = relationship("Projeto")
    perfil = relationship("Perfil")

    __table_args__ = (
        UniqueConstraint("organizacao_id", "projeto_id", name="uq_acesso_portal"),
    )


__all__ = [
    "OrganizacaoExterna",
    "AcessoPortal",
    "TipoOrganizacao",
    "TIPOS_ORGANIZACAO",
    "PERFIL_PADRAO_POR_TIPO",
]
