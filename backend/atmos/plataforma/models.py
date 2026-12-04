"""Tabelas da plataforma: a organização dona da instalação, os módulos
ligados, preços, rótulos e o histórico de uso medido."""
from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)

from indoc.core.database import Base
from indoc.core.time import utcnow


class Organizacao(Base):
    """A organização cliente. Linha única (id=1): instalação local é de UM cliente."""

    __tablename__ = "atmos_organizacao"

    id = Column(Integer, primary_key=True)
    nome = Column(String(200), nullable=False, default="Minha organização")
    documento = Column(String(30), nullable=True)          # CNPJ/CPF
    # empresa | igreja | escola | associacao | outro — escolhe o conjunto de
    # rótulos padrão; não muda regra de negócio nenhuma.
    segmento = Column(String(20), nullable=False, default="empresa")
    email_contato = Column(String(200), nullable=True)
    telefone = Column(String(30), nullable=True)
    # Token da licença (JWT EdDSA emitido pelo fornecedor). Vazio = modo livre.
    licenca_token = Column(Text, nullable=True)
    # Sobrescreve a regra do plano (integrações só no Completo). NULL = segue o plano.
    integracoes_liberadas = Column(Boolean, nullable=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)
    atualizado_em = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class ModuloAtivo(Base):
    __tablename__ = "atmos_modulos"

    modulo = Column(String(30), primary_key=True)
    ativo = Column(Boolean, nullable=False, default=False)
    alterado_em = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)
    alterado_por_id = Column(Integer, nullable=True)


class PrecoModulo(Base):
    """Preço de referência de cada módulo (proposta, a definir pelo comercial).

    Fatura = valor_base + max(0, uso - franquia) * valor_unidade, somado por
    módulo, menos o desconto do plano.
    """

    __tablename__ = "atmos_precos"

    modulo = Column(String(30), primary_key=True)
    valor_base = Column(Numeric(12, 2), nullable=False, default=0)
    valor_unidade = Column(Numeric(12, 2), nullable=False, default=0)
    franquia = Column(Integer, nullable=False, default=0)


class DescontoPlano(Base):
    __tablename__ = "atmos_descontos_plano"

    plano = Column(String(20), primary_key=True)
    percentual = Column(Numeric(5, 2), nullable=False, default=0)


class Rotulo(Base):
    """Nome que a organização dá a um conceito: 'pessoa' vira 'Colaborador',
    'unidade' vira 'Filial' ou 'Congregação'."""

    __tablename__ = "atmos_rotulos"

    chave = Column(String(40), primary_key=True)
    singular = Column(String(80), nullable=False)
    plural = Column(String(80), nullable=False)


class UsoMensal(Base):
    """Fotografia do uso no mês, para a fatura e o histórico.

    A métrica do mês corrente é recalculada pela varredura diária; meses
    fechados não mudam mais.
    """

    __tablename__ = "atmos_uso_mensal"
    __table_args__ = (UniqueConstraint("competencia", "metrica", name="uq_uso_competencia_metrica"),)

    id = Column(Integer, primary_key=True)
    competencia = Column(String(7), nullable=False, index=True)   # AAAA-MM
    metrica = Column(String(40), nullable=False)
    valor = Column(Integer, nullable=False, default=0)
    detalhes = Column(JSON, nullable=True)
    medido_em = Column(DateTime, default=utcnow, nullable=False)
