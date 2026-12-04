"""Baseline de planejamento (FASE 21).

## Por que a baseline é uma tabela e não uma coluna

O plano diz duas coisas: *"guardar baseline"* e *"nunca sobrescrever
baseline"*.

Se a baseline fosse uma coluna `data_prevista_inicial` no documento, "nunca
sobrescrever" seria uma regra escrita no código — e um `UPDATE` de importação,
um script de correção ou um endpoint novo a quebrariam em silêncio, sem deixar
rastro de que havia outro valor ali.

Aqui a baseline é um registro à parte, criado **já congelado**: não existe
operação de edição, só de criar uma versão nova. "Nunca sobrescrever" deixa de
ser disciplina e passa a ser estrutura.

## Por que existe versão

Reprogramação de cronograma acontece — aditivo contratual, mudança de escopo. A
pergunta que a obra faz não é só "atrasou em relação ao plano", é "atrasou em
relação a QUAL plano". Guardar só a primeira baseline responderia a primeira
pergunta e perderia a segunda; sobrescrever responderia a segunda e perderia a
primeira. Versionar responde às duas.

`origem_id` aponta para a versão anterior, então a cadeia de reprogramações
fica legível.

## Três números diferentes, nunca somados

| | compara | responde |
|---|---|---|
| atraso / adiantamento | realizado × previsto **atual** | entreguei no que prometi agora? |
| desvio | previsto atual × **baseline** | o plano mudou de lugar? |

Um documento pode estar em dia contra a previsão atual e com 60 dias de desvio
contra a baseline — e é exatamente esse caso que a baseline existe para expor.
"""
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    Column,
    Date,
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


class TipoBaseline(StrEnum):
    """Por que esta baseline foi criada. Descritivo, não altera o cálculo."""

    INICIAL = "inicial"
    REPROGRAMACAO = "reprogramacao"


class Baseline(Base):
    """Fotografia do planejamento num instante. Imutável por construção."""

    __tablename__ = "baselines"

    id = Column(Integer, primary_key=True)
    nome = Column(String(200), nullable=False)
    # Nulo = baseline de toda a instalação. O caso comum é por projeto.
    projeto_id = Column(Integer, ForeignKey("projetos.id"), nullable=True, index=True)
    versao = Column(Integer, nullable=False, default=1)
    tipo = Column(String(20), nullable=False, default=TipoBaseline.INICIAL.value)

    # Versão anterior desta mesma linha de planejamento.
    origem_id = Column(Integer, ForeignKey("baselines.id"), nullable=True)

    justificativa = Column(Text, nullable=True)

    # Só uma baseline por projeto é a "vigente" — a que serve de referência ao
    # desvio. As anteriores continuam consultáveis.
    vigente = Column(Boolean, nullable=False, default=True)

    created_at = Column(DateTime, default=utcnow, nullable=False)
    created_by_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)

    projeto = relationship("Projeto")
    created_by = relationship("User")
    origem = relationship("Baseline", remote_side=[id])
    itens = relationship(
        "BaselineItem", back_populates="baseline", cascade="all, delete-orphan",
        order_by="BaselineItem.codigo",
    )

    __table_args__ = (
        UniqueConstraint("projeto_id", "versao", name="uq_baseline_projeto_versao"),
        Index("ix_baseline_vigente", "projeto_id", "vigente"),
    )


class BaselineItem(Base):
    """As datas de um documento no momento em que a baseline foi tirada.

    `documento_id` é `Integer` puro, sem FK, pelo mesmo motivo do `LDItem`: a
    baseline é evidência do que foi planejado, e excluir o documento não pode
    apagar o registro de que ele estava no plano.

    `codigo` e `titulo` são **cópias**. Se o documento for recodificado depois,
    a baseline continua legível como era quando foi tirada.
    """

    __tablename__ = "baseline_itens"

    id = Column(Integer, primary_key=True)
    baseline_id = Column(Integer, ForeignKey("baselines.id"), nullable=False, index=True)
    documento_id = Column(Integer, nullable=False, index=True)

    codigo = Column(String(100), nullable=True)
    titulo = Column(String(500), nullable=True)
    disciplina = Column(String(200), nullable=True)

    # As datas que a FASE 21 pede, congeladas.
    data_prevista = Column(Date, nullable=True)
    data_aprovacao_prevista = Column(Date, nullable=True)

    baseline = relationship("Baseline", back_populates="itens")

    __table_args__ = (
        UniqueConstraint("baseline_id", "documento_id", name="uq_baseline_documento"),
    )


__all__ = ["Baseline", "BaselineItem", "TipoBaseline"]
