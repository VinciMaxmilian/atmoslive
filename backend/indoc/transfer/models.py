"""Lotes de importação/migração e de exportação (FASES 57, 58 e 83).

## Lote e linha

Um `LoteImportacao` é um arquivo (CSV, XLSX ou ZIP) e o que se decidiu sobre
ele: o mapeamento de colunas, os valores padrão e a tradução de valores da
origem. Cada linha da planilha vira uma `LinhaImportacao` na validação, com o
veredito dela (erros e avisos) — é o que a pré-visualização mostra e o que a
execução percorre.

A linha ganha tabela própria em vez de um JSON no lote por três motivos: a
tela pagina e filtra os erros; a execução retoma de onde parou se o worker
morrer (a linha já concluída não é refeita — `acks_late`, FASE 61); e o
relatório de inconsistências da migração é uma consulta, não um parser.

## Arquivo de origem

Fica no storage (FASE 59), não na área temporária: entre enviar, mapear,
validar e executar podem passar dias, e a limpeza de temporários não pode
levá-lo no meio. Na migração ele é também a evidência do que veio do sistema
antigo; apagar o lote apaga o arquivo — os documentos criados ficam.

## Exportação

`LoteExportacao` segue o desenho da geração de pacote documental (FASE 52):
pendente → processando → concluído/erro, ZIP no storage, manifesto com o que
entrou e o que ficou de fora e por quê. A lista de documentos que entraram é
gravada para que o download confira a ACL de cada um na hora — a permissão de
quem gerou não é herdada por quem baixa.
"""
from enum import StrEnum

from sqlalchemy import (
    JSON,
    BigInteger,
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


class TipoLote(StrEnum):
    IMPORTACAO = "importacao"   # FASE 57: uma linha, um documento novo
    MIGRACAO = "migracao"       # FASE 83: linhas do mesmo código são revisões


class StatusLote(StrEnum):
    RASCUNHO = "rascunho"                   # arquivo lido, mapeamento em edição
    VALIDADO = "validado"                   # pré-visualização feita com o mapeamento atual
    NA_FILA = "na_fila"
    PROCESSANDO = "processando"
    CONCLUIDO = "concluido"
    CONCLUIDO_COM_ERROS = "concluido_com_erros"
    ERRO = "erro"                           # falha geral (arquivo ilegível, worker)


STATUS_EM_EXECUCAO = (StatusLote.NA_FILA.value, StatusLote.PROCESSANDO.value)
STATUS_FINAIS = (StatusLote.CONCLUIDO.value, StatusLote.CONCLUIDO_COM_ERROS.value)


class StatusLinha(StrEnum):
    PENDENTE = "pendente"     # ainda não validada
    VALIDA = "valida"         # passou na validação; será criada na execução
    ERRO = "erro"             # não entra
    OK = "ok"                 # documento/revisão criado
    IGNORADA = "ignorada"     # linha vazia


class LoteImportacao(Base):
    __tablename__ = "importacao_lotes"

    id = Column(Integer, primary_key=True)
    tipo = Column(String(20), nullable=False, default=TipoLote.IMPORTACAO.value, index=True)
    status = Column(String(30), nullable=False, default=StatusLote.RASCUNHO.value, index=True)

    nome_arquivo = Column(String(300), nullable=False)
    formato = Column(String(10), nullable=False)          # csv | xlsx | zip
    chave_arquivo = Column(String(1000), nullable=True)   # no storage
    # Dentro do ZIP: a planilha que descreve os arquivos. No XLSX: a aba.
    planilha = Column(String(300), nullable=True)
    colunas_json = Column(JSON, nullable=True)
    total_linhas = Column(Integer, nullable=False, default=0)

    # {coluna_de_origem: destino}; destinos em `destinos.DESTINOS`.
    mapeamento_json = Column(JSON, nullable=True)
    # {destino: valor} aplicado quando a coluna não existe ou veio vazia.
    padroes_json = Column(JSON, nullable=True)
    # {destino: {valor_na_origem: valor_no_indoc}} — "Aprovado" → "VIG".
    mapa_valores_json = Column(JSON, nullable=True)
    opcoes_json = Column(JSON, nullable=True)

    linhas_validas = Column(Integer, nullable=False, default=0)
    linhas_erro = Column(Integer, nullable=False, default=0)
    linhas_aviso = Column(Integer, nullable=False, default=0)
    linhas_ok = Column(Integer, nullable=False, default=0)
    documentos_criados = Column(Integer, nullable=False, default=0)
    revisoes_criadas = Column(Integer, nullable=False, default=0)
    arquivos_importados = Column(Integer, nullable=False, default=0)
    erro = Column(Text, nullable=True)

    criado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)
    validado_em = Column(DateTime, nullable=True)
    iniciado_em = Column(DateTime, nullable=True)
    concluido_em = Column(DateTime, nullable=True)

    criado_por = relationship("User")
    linhas = relationship("LinhaImportacao", back_populates="lote",
                          cascade="all, delete-orphan", order_by="LinhaImportacao.numero")


class LinhaImportacao(Base):
    __tablename__ = "importacao_linhas"

    id = Column(Integer, primary_key=True)
    lote_id = Column(Integer, ForeignKey("importacao_lotes.id"), nullable=False, index=True)
    # Número da linha como o usuário a vê na planilha (cabeçalho = 1).
    numero = Column(Integer, nullable=False)
    # Agrupa as revisões de um mesmo documento na migração (o código).
    grupo = Column(String(200), nullable=True, index=True)
    # Valores já mapeados para os destinos, ainda como texto da origem.
    dados_json = Column(JSON, nullable=False, default=dict)
    status = Column(String(20), nullable=False, default=StatusLinha.PENDENTE.value, index=True)
    erros_json = Column(JSON, nullable=True)
    avisos_json = Column(JSON, nullable=True)
    documento_id = Column(Integer, nullable=True, index=True)
    revisao_id = Column(Integer, nullable=True)
    processada_em = Column(DateTime, nullable=True)

    lote = relationship("LoteImportacao", back_populates="linhas")

    __table_args__ = (
        UniqueConstraint("lote_id", "numero", name="uq_importacao_linha_numero"),
        Index("ix_importacao_linha_lote_status", "lote_id", "status"),
    )


class MapeamentoImportacao(Base):
    """Perfil de origem reutilizável: "GED antigo da obra X → Indoc".

    A migração de um sistema legado costuma vir em várias levas com o mesmo
    layout; salvar o mapeamento evita refazê-lo (e errar diferente) a cada uma.
    """

    __tablename__ = "importacao_mapeamentos"

    id = Column(Integer, primary_key=True)
    nome = Column(String(200), nullable=False, unique=True)
    tipo = Column(String(20), nullable=False, default=TipoLote.IMPORTACAO.value)
    descricao = Column(Text, nullable=True)
    mapeamento_json = Column(JSON, nullable=False, default=dict)
    padroes_json = Column(JSON, nullable=True)
    mapa_valores_json = Column(JSON, nullable=True)
    opcoes_json = Column(JSON, nullable=True)
    criado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)
    atualizado_em = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=True)


class OrigemExportacao(StrEnum):
    SELECAO = "selecao"   # ids ou códigos escolhidos
    PROJETO = "projeto"
    LD = "ld"             # Lista de Documentos (FASE 20)
    GRD = "grd"           # documentos de uma GRD (FASE 23)
    PACOTE = "pacote"     # pacote documental / databook (FASE 52)


class StatusExportacao(StrEnum):
    PENDENTE = "pendente"
    PROCESSANDO = "processando"
    CONCLUIDO = "concluido"
    ERRO = "erro"
    EXPIRADO = "expirado"


class LoteExportacao(Base):
    __tablename__ = "exportacao_lotes"

    id = Column(Integer, primary_key=True)
    origem = Column(String(20), nullable=False)
    # {projeto_id} | {lista_id} | {grd_id} | {pacote_id} | {documento_ids}
    parametros_json = Column(JSON, nullable=False, default=dict)
    # {revisoes: atual|todas, arquivos: bool}
    opcoes_json = Column(JSON, nullable=True)
    status = Column(String(20), nullable=False, default=StatusExportacao.PENDENTE.value,
                    index=True)

    chave = Column(String(1000), nullable=True)
    nome_arquivo = Column(String(300), nullable=True)
    tamanho_bytes = Column(BigInteger, nullable=True)
    checksum_sha256 = Column(String(64), nullable=True)
    manifesto_json = Column(JSON, nullable=True)
    # Documentos que de fato entraram — o download confere a ACL de cada um.
    documento_ids_json = Column(JSON, nullable=True)
    total_documentos = Column(Integer, nullable=False, default=0)
    total_arquivos = Column(Integer, nullable=False, default=0)
    erro = Column(Text, nullable=True)

    solicitado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)
    concluido_em = Column(DateTime, nullable=True)
    expira_em = Column(DateTime, nullable=True)

    solicitado_por = relationship("User")


__all__ = [
    "LoteImportacao", "LinhaImportacao", "MapeamentoImportacao", "LoteExportacao",
    "TipoLote", "StatusLote", "StatusLinha", "OrigemExportacao", "StatusExportacao",
    "STATUS_EM_EXECUCAO", "STATUS_FINAIS",
]
