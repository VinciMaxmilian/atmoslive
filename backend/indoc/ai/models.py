"""Tabelas da IA (FASES 72, 77 e 78).

## `ia_trechos` — o índice do RAG mora no banco

Um trecho é um pedaço do texto já extraído de UM arquivo (FASE 30). O vetor,
quando há provedor de embedding, vai num BLOB (float32 empacotado): roda igual
em MySQL e SQLite, sem extensão (pgvector) nem serviço novo (Qdrant). A
decisão e o caminho de evolução estão no ADR 0020.

`termos` guarda os tokens normalizados (sem acento, minúsculos) do trecho: é
o que permite pré-filtrar candidatos com LIKE no banco sem depender de
collation, antes do BM25 em Python.

Nenhuma informação de permissão é copiada para cá. O trecho só diz de que
arquivo veio; quem pode lê-lo é decidido na consulta, pelo `PermissionService`
— copiar a ACL seria criar um estado derivado que envelhece.

## `ia_sugestoes` — sugestão e decisão ficam registradas

A FASE 78 pede "registrar sugestão e decisão para auditoria". A sugestão nunca
grava no documento sozinha; quem aceita é uma pessoa (ou a regra explícita
`IA_AUTOAPLICAR_CAMPOS`, que também fica marcada aqui).
"""
from enum import StrEnum

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
)

from indoc.core.database import Base
from indoc.core.time import utcnow


class TrechoIA(Base):
    __tablename__ = "ia_trechos"

    id = Column(Integer, primary_key=True)
    arquivo_id = Column(Integer, ForeignKey("documento_arquivos.id"), nullable=False, index=True)
    documento_id = Column(Integer, ForeignKey("documentos.id"), nullable=False, index=True)
    revisao_id = Column(Integer, ForeignKey("revisoes.id"), nullable=True, index=True)
    ordem = Column(Integer, nullable=False, default=0)
    pagina = Column(Integer, nullable=True)
    texto = Column(Text, nullable=False)
    termos = Column(Text, nullable=False, default="")
    embedding = Column(LargeBinary, nullable=True)
    embedding_modelo = Column(String(80), nullable=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)


class StatusSugestao(StrEnum):
    PENDENTE = "pendente"
    ACEITA = "aceita"
    REJEITADA = "rejeitada"
    SUBSTITUIDA = "substituida"      # uma sugestão mais nova para o mesmo campo
    APLICADA_REGRA = "aplicada_regra"  # gravada pela regra IA_AUTOAPLICAR_CAMPOS


class SugestaoIA(Base):
    __tablename__ = "ia_sugestoes"

    id = Column(Integer, primary_key=True)
    documento_id = Column(Integer, ForeignKey("documentos.id"), nullable=False, index=True)
    tipo = Column(String(20), nullable=False)          # metadados | classificacao
    campo = Column(String(40), nullable=False)
    valor = Column(JSON, nullable=True)
    rotulo = Column(String(300), nullable=True)         # o valor legível
    confianca = Column(Float, nullable=True)
    justificativa = Column(Text, nullable=True)
    provedor = Column(String(30), nullable=True)
    modelo = Column(String(80), nullable=True)
    status = Column(String(20), nullable=False, default=StatusSugestao.PENDENTE.value,
                    index=True)
    aplicada = Column(Boolean, nullable=False, default=False)
    criado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)
    decidido_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    decidido_em = Column(DateTime, nullable=True)
    observacao = Column(String(500), nullable=True)


__all__ = ["StatusSugestao", "SugestaoIA", "TrechoIA"]
