"""Codificação documental automática (FASE 6).

Substitui o `DOC-3F2A9B1C` aleatório por um código com significado, montado a
partir de um template que o administrador configura:

    {empresa}-{disciplina}-{projeto}-{tipo}-{seq}
    -> A1-MEC-PONTE-DWG-00123

## Escopo do template

Um template vale para um recurso e tudo abaixo dele. O mais específico ganha:
um template do projeto "Ponte" vence o do ambiente "Engenharia", que vence o
global. Isso permite que um contrato com codificação própria conviva com o
padrão da casa.

## Contador

O sequencial é por PREFIXO — tudo que vem antes do `{seq}` depois de
renderizado. `A1-MEC-PONTE-DWG-` tem o seu contador, `A1-ELE-PONTE-DWG-` tem
outro. É o comportamento esperado em controle documental de engenharia.
"""
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from indoc.core.database import Base
from indoc.core.time import utcnow


class TemplateCodigo(Base):
    __tablename__ = "templates_codigo"

    id = Column(Integer, primary_key=True)
    nome = Column(String(200), nullable=False)
    template = Column(String(300), nullable=False)

    # 'global' | 'ambiente' | 'area' | 'projeto'. NULL em resource_id para global.
    escopo = Column(String(20), nullable=False, default="global")
    escopo_id = Column(Integer, nullable=True)

    tamanho_sequencial = Column(Integer, nullable=False, default=5)
    ativo = Column(Boolean, nullable=False, default=True)
    sistema = Column(Boolean, nullable=False, default=False)

    created_at = Column(DateTime, default=utcnow)
    created_by_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    created_by = relationship("User")

    __table_args__ = (
        UniqueConstraint("escopo", "escopo_id", name="uq_template_codigo_escopo"),
        Index("ix_template_codigo_escopo", "escopo", "escopo_id", "ativo"),
    )


class ContadorCodigo(Base):
    """Sequencial por prefixo renderizado.

    A unicidade de `chave` é o que torna o contador seguro sob concorrência: a
    reserva do próximo número é feita com `SELECT ... FOR UPDATE` sobre esta
    linha, dentro da transação (ver `service.proximo_sequencial`).

    A garantia final contra duplicado é a UNIQUE de `documentos.codigo` — o
    contador reduz a chance de colisão, a constraint a elimina.
    """

    __tablename__ = "contadores_codigo"

    id = Column(Integer, primary_key=True)
    chave = Column(String(250), nullable=False, unique=True)
    valor = Column(Integer, nullable=False, default=0)
    atualizado_em = Column(DateTime, default=utcnow, onupdate=utcnow)
    observacao = Column(Text, nullable=True)
