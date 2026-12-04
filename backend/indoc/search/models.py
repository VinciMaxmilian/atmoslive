"""Texto extraído de cada arquivo (FASES 30 e 31).

## Por que o texto mora no MySQL também

O plano manda: "MySQL continua source of truth". O índice de busca (OpenSearch,
quando houver) é derivado e descartável — pode ser reconstruído a qualquer
momento a partir desta tabela, sem reabrir um único PDF nem refazer OCR, que
é a parte cara. E, sem motor externo configurado, a busca de conteúdo roda
direto aqui.

## Uma linha por ARQUIVO, não por documento

O conteúdo pertence à representação física — a revisão B e a C de um mesmo
documento têm textos diferentes, e a comparação de revisões (FASE 35) precisa
dos dois.
"""
from enum import StrEnum

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects import mysql

from indoc.core.database import Base
from indoc.core.time import utcnow

# TEXT do MySQL corta em 64 KB — um memorial de 200 páginas passa disso.
TextoLongo = Text().with_variant(mysql.LONGTEXT(), "mysql")


class StatusConteudo(StrEnum):
    PENDENTE = "pendente"
    EXTRAIDO = "extraido"            # texto obtido direto do arquivo
    OCR = "ocr"                      # texto obtido por OCR
    SEM_TEXTO = "sem_texto"          # formato suportado, nada legível
    OCR_INDISPONIVEL = "ocr_indisponivel"  # precisava de OCR e não há provedor
    NAO_SUPORTADO = "nao_suportado"  # DWG, ZIP... sem extrator
    ERRO = "erro"


class ConteudoArquivo(Base):
    __tablename__ = "conteudos_arquivo"

    id = Column(Integer, primary_key=True)
    arquivo_id = Column(Integer, ForeignKey("documento_arquivos.id"), nullable=False,
                        unique=True)
    # Denormalizado para a busca filtrar sem juntar três tabelas.
    documento_id = Column(Integer, ForeignKey("documentos.id"), nullable=False, index=True)

    status = Column(String(20), nullable=False, default=StatusConteudo.PENDENTE.value,
                    index=True)
    metodo = Column(String(30), nullable=True)    # nome do extrator / provedor OCR
    texto = Column(TextoLongo, nullable=True)
    caracteres = Column(Integer, nullable=True)
    paginas = Column(Integer, nullable=True)
    erro = Column(String(500), nullable=True)

    extraido_em = Column(DateTime, nullable=True)
    indexado_em = Column(DateTime, nullable=True)
    atualizado_em = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


__all__ = ["ConteudoArquivo", "StatusConteudo", "TextoLongo"]
