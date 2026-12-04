"""Lista de Documentos e visões salvas (FASES 20 e 45).

## Congelamento

Uma LD congelada é uma **fotografia**: o estado de cada documento no momento em
que ela foi emitida, gravado linha a linha. Não é uma consulta guardada.

A diferença importa: a LD que saiu para o cliente em março precisa continuar
mostrando o que mostrava em março, mesmo que os documentos tenham avançado
desde então. Recalcular a partir dos filtros devolveria outra coisa.

Por isso `LDItem` copia os valores em vez de referenciar — o único campo que
aponta para a entidade viva é `documento_id`, e ele existe para navegar, não
para renderizar.
"""
from enum import StrEnum

from sqlalchemy import (
    JSON,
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


class StatusLD(StrEnum):
    RASCUNHO = "rascunho"
    CONGELADA = "congelada"


class ListaDocumentos(Base):
    __tablename__ = "listas_documentos"

    id = Column(Integer, primary_key=True)
    nome = Column(String(200), nullable=False)
    descricao = Column(Text, nullable=True)
    projeto_id = Column(Integer, ForeignKey("projetos.id"), nullable=True, index=True)

    # Filtros que originaram a lista. Numa LD em rascunho são reaplicados a
    # cada abertura; numa congelada ficam só como registro de como ela nasceu.
    filtros_json = Column(JSON, nullable=True)
    colunas_json = Column(JSON, nullable=True)

    status = Column(String(20), nullable=False, default=StatusLD.RASCUNHO.value)
    versao = Column(Integer, nullable=False, default=1)
    # Uma LD congelada pode ser reemitida: a nova aponta para a anterior.
    origem_id = Column(Integer, ForeignKey("listas_documentos.id"), nullable=True)

    created_at = Column(DateTime, default=utcnow, nullable=False)
    created_by_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    congelada_em = Column(DateTime, nullable=True)
    congelada_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)

    projeto = relationship("Projeto")
    created_by = relationship("User", foreign_keys=[created_by_id])
    congelada_por = relationship("User", foreign_keys=[congelada_por_id])
    origem = relationship("ListaDocumentos", remote_side=[id])
    itens = relationship(
        "LDItem", back_populates="lista",
        cascade="all, delete-orphan", order_by="LDItem.ordem",
    )

    @property
    def congelada(self) -> bool:
        return self.status == StatusLD.CONGELADA.value


class LDItem(Base):
    """Uma linha congelada da LD.

    Os valores são CÓPIAS do estado do documento no momento do congelamento —
    ver a nota no topo do módulo.
    """

    __tablename__ = "ld_itens"

    id = Column(Integer, primary_key=True)
    lista_id = Column(Integer, ForeignKey("listas_documentos.id"), nullable=False, index=True)
    documento_id = Column(Integer, nullable=False, index=True)
    ordem = Column(Integer, nullable=False, default=0)

    codigo = Column(String(100), nullable=True)
    titulo = Column(String(500), nullable=True)
    disciplina = Column(String(200), nullable=True)
    tipo_documental = Column(String(200), nullable=True)
    originador = Column(String(100), nullable=True)
    responsavel = Column(String(100), nullable=True)
    revisao = Column(String(20), nullable=True)
    status_documental = Column(String(10), nullable=True)
    atividade = Column(String(200), nullable=True)

    data_prevista = Column(Date, nullable=True)
    data_real = Column(Date, nullable=True)
    avanco = Column(Integer, nullable=True)
    dias_atraso = Column(Integer, nullable=True)

    lista = relationship("ListaDocumentos", back_populates="itens")

    __table_args__ = (
        Index("ix_ld_item_lista_ordem", "lista_id", "ordem"),
    )


class PesoAvanco(Base):
    """Peso de avanço por situação do documento (FASE 22).

    Configurável por projeto; sem linha para o projeto, valem os pesos globais
    (`projeto_id` nulo). Sem nenhum, o avanço é nulo — melhor não informar do
    que inventar um número.
    """

    __tablename__ = "pesos_avanco"

    id = Column(Integer, primary_key=True)
    projeto_id = Column(Integer, ForeignKey("projetos.id"), nullable=True, index=True)
    # Casa com `Documento.status_documental` ou com o nome da atividade atual.
    chave = Column(String(100), nullable=False)
    peso = Column(Integer, nullable=False, default=0)

    projeto = relationship("Projeto")

    __table_args__ = (
        UniqueConstraint("projeto_id", "chave", name="uq_peso_projeto_chave"),
    )


class SavedView(Base):
    """Visão salva (FASE 45): filtros + ordenação + colunas, com um nome."""

    __tablename__ = "visoes_salvas"

    id = Column(Integer, primary_key=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    nome = Column(String(200), nullable=False)
    recurso = Column(String(50), nullable=False, default="documentos")

    filtros_json = Column(JSON, nullable=True)
    colunas_json = Column(JSON, nullable=True)
    ordenacao = Column(String(100), nullable=True)

    # Visão compartilhada aparece para todos; a privada só para o dono.
    compartilhada = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, default=utcnow)

    usuario = relationship("User")

    __table_args__ = (
        UniqueConstraint("usuario_id", "recurso", "nome", name="uq_visao_usuario_nome"),
    )


__all__ = ["ListaDocumentos", "LDItem", "PesoAvanco", "SavedView", "StatusLD"]
