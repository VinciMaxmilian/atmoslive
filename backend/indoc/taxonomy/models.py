"""Taxonomia configurável (FASE 5).

Classificações que hoje seriam constantes no código — disciplina, tipo
documental, finalidade, confidencialidade — viram dados que o administrador
mantém pela interface.

Duas tabelas em vez de uma por classificação: `Taxonomy` é a lista ("Disciplina"),
`TaxonomyItem` são os valores dela ("Mecânica", "Elétrica"). Criar uma
classificação nova não exige migration.

Os itens são hierárquicos (`parent_id`): Elétrica → Alta Tensão → Subestação.
"""
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import relationship

from indoc.core.database import Base
from indoc.core.time import utcnow


class Taxonomy(Base):
    """Uma lista de classificação.

    `slug` é a chave estável usada pelo código (`disciplina`, `tipo_documental`)
    — o `nome` pode ser renomeado pelo administrador sem quebrar nada.

    `sistema=True` marca as que a aplicação referencia por slug: podem ganhar e
    perder itens, mas não podem ser excluídas.
    """

    __tablename__ = "taxonomias"
    id = Column(Integer, primary_key=True)
    slug = Column(String(50), unique=True, nullable=False)
    nome = Column(String(200), nullable=False)
    descricao = Column(Text, nullable=True)
    hierarquica = Column(Boolean, default=False, nullable=False)
    sistema = Column(Boolean, default=False, nullable=False)
    ativo = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow)

    itens = relationship(
        "TaxonomyItem",
        back_populates="taxonomia",
        cascade="all, delete-orphan",
        order_by="(TaxonomyItem.ordem, TaxonomyItem.nome)",
    )


class TaxonomyItem(Base):
    """Um valor dentro de uma taxonomia.

    `codigo` é o que entra na codificação documental da FASE 6
    (`A1-MEC-PROJ001-...`), por isso é curto e único dentro da taxonomia.

    Itens não são excluídos quando já usados — são desativados (`ativo=False`).
    Um documento antigo precisa continuar mostrando a disciplina que tinha.
    """

    __tablename__ = "taxonomia_itens"
    id = Column(Integer, primary_key=True)
    taxonomia_id = Column(Integer, ForeignKey("taxonomias.id"), nullable=False, index=True)
    parent_id = Column(Integer, ForeignKey("taxonomia_itens.id"), nullable=True, index=True)

    codigo = Column(String(30), nullable=False)
    nome = Column(String(200), nullable=False)
    descricao = Column(Text, nullable=True)
    ordem = Column(Integer, default=0, nullable=False)
    ativo = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow)

    taxonomia = relationship("Taxonomy", back_populates="itens")
    filhos = relationship(
        "TaxonomyItem",
        back_populates="pai",
        cascade="all, delete-orphan",
        order_by="(TaxonomyItem.ordem, TaxonomyItem.nome)",
    )
    pai = relationship("TaxonomyItem", back_populates="filhos", remote_side=[id])

    __table_args__ = (
        UniqueConstraint("taxonomia_id", "codigo", name="uq_taxonomia_item_codigo"),
        Index("ix_taxonomia_item_ativo", "taxonomia_id", "ativo"),
    )

    @property
    def caminho(self) -> str:
        """"Elétrica / Alta Tensão / Subestação" — para exibição e busca."""
        partes = [self.nome]
        atual = self.pai
        # Limite de profundidade: um `parent_id` circular gravado à mão não
        # pode travar a aplicação num laço infinito.
        for _ in range(10):
            if atual is None:
                break
            partes.append(atual.nome)
            atual = atual.pai
        return " / ".join(reversed(partes))
