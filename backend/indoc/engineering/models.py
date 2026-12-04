"""Modelos da engenharia avançada (FASES 50–53).

## Por que `substitui` não é linha desta tabela

A substituição já existe desde a FASE 38: `Documento.substituido_por_id`,
escrito só por `indoc/documents/ciclo.py`, que exige o substituto, impede
cadeia circular e torna o substituto vigente. Gravar também uma linha
`substitui` aqui criaria dois fatos para a mesma coisa — e eles divergiriam
na primeira vez em que alguém mudasse o status pelo ciclo. Por isso a relação
`substitui` é DERIVADA na leitura (`relacoes.listar`) e criá-la pela API de
relações delega para `ciclo.alterar`. Esta tabela guarda só os outros tipos.

## Ativo × campo dinâmico "tag"

`Documento.CAMPOS_SISTEMICOS` deixava "tag de equipamento" para campo
dinâmico (`ValorCampo`). Isso basta para filtrar, mas não para o ativo ter
vida própria — hierarquia, status, fabricante, o conjunto de documentos com o
papel de cada um. `AssetTag` é essa entidade; o campo dinâmico continua
valendo para quem já o usa, e o vínculo é muitos-para-muitos com papel.

## Pacote × GRD

A GRD (FASE 23) é o registro de um ENVIO: congelada na emissão, com
destinatários e confirmação. O pacote documental é o CONTEÚDO organizado —
databook do equipamento, pacote de entrega do projeto — que pode ser gerado
várias vezes (cada geração é um `PacoteGeracao`, com manifesto e checksum) e,
se for o caso, enviado por GRD. São complementares, não duplicados.
"""
from enum import StrEnum

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    Date,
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

# ────────────────────────── FASE 50: relações ──────────────────────────


class TipoRelacao(StrEnum):
    """Lê-se "ORIGEM <tipo> DESTINO": "A depende_de B", "A as_built_de B"."""

    SUBSTITUI = "substitui"          # derivada de Documento.substituido_por_id
    COMPLEMENTA = "complementa"
    REFERENCIA = "referencia"
    DEPENDE_DE = "depende_de"
    RELACIONADO = "relacionado"      # simétrica
    AS_BUILT_DE = "as_built_de"


class DocumentRelation(Base):
    __tablename__ = "documento_relacoes"

    id = Column(Integer, primary_key=True)
    origem_id = Column(Integer, ForeignKey("documentos.id"), nullable=False, index=True)
    destino_id = Column(Integer, ForeignKey("documentos.id"), nullable=False, index=True)
    tipo = Column(String(20), nullable=False, index=True)
    observacao = Column(Text, nullable=True)
    criada_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    criada_em = Column(DateTime, default=utcnow, nullable=False)

    origem = relationship("Documento", foreign_keys=[origem_id])
    destino = relationship("Documento", foreign_keys=[destino_id])
    criada_por = relationship("User")

    __table_args__ = (
        UniqueConstraint("origem_id", "destino_id", "tipo", name="uq_documento_relacao"),
    )


# ────────────────────────── FASE 51: ativos ──────────────────────────


class StatusAtivo(StrEnum):
    """Ciclo de vida do ativo — o mínimo para o Indoc acompanhar o equipamento
    depois do projeto (asset lifecycle). Sem regra de transição por enquanto:
    toda mudança é auditada, e a regra entra quando houver manutenção."""

    PROJETADO = "projetado"
    EM_FABRICACAO = "em_fabricacao"
    INSTALADO = "instalado"
    EM_OPERACAO = "em_operacao"
    DESATIVADO = "desativado"


class PapelDocumento(StrEnum):
    """O que o documento é PARA o ativo. O mesmo desenho pode ser "desenho"
    de uma bomba e "relatorio" de outra — por isso o papel mora no vínculo."""

    DATASHEET = "datasheet"
    DESENHO = "desenho"
    MANUAL = "manual"
    RELATORIO = "relatorio"
    CERTIFICADO = "certificado"
    PROCEDIMENTO = "procedimento"
    LISTA = "lista"
    OUTRO = "outro"


class AssetTag(Base):
    __tablename__ = "ativos"

    id = Column(Integer, primary_key=True)
    projeto_id = Column(Integer, ForeignKey("projetos.id"), nullable=False, index=True)
    tag = Column(String(60), nullable=False, index=True)
    descricao = Column(String(500), nullable=True)
    classe = Column(String(60), nullable=True)          # bomba, vaso, válvula, instrumento…
    # Hierarquia funcional (unidade → sistema → equipamento). Mesmo projeto.
    pai_id = Column(Integer, ForeignKey("ativos.id"), nullable=True, index=True)
    status = Column(String(20), nullable=False, default=StatusAtivo.PROJETADO.value)
    fabricante = Column(String(200), nullable=True)
    modelo = Column(String(200), nullable=True)
    numero_serie = Column(String(100), nullable=True)
    # Atributos de engenharia sem schema fixo (vazão, pressão, potência…).
    atributos = Column(JSON, nullable=True)
    ativo = Column(Boolean, nullable=False, default=True)   # arquivado = False
    criado_em = Column(DateTime, default=utcnow, nullable=False)
    criado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    atualizado_em = Column(DateTime, nullable=True)

    projeto = relationship("Projeto")
    pai = relationship("AssetTag", remote_side=[id])
    vinculos = relationship("DocumentoAtivo", back_populates="ativo",
                            cascade="all, delete-orphan")

    __table_args__ = (
        # A mesma tag pode existir em plantas diferentes; no mesmo projeto, não.
        UniqueConstraint("projeto_id", "tag", name="uq_ativo_projeto_tag"),
    )


class DocumentoAtivo(Base):
    __tablename__ = "documento_ativos"

    id = Column(Integer, primary_key=True)
    documento_id = Column(Integer, ForeignKey("documentos.id"), nullable=False, index=True)
    ativo_id = Column(Integer, ForeignKey("ativos.id"), nullable=False, index=True)
    papel = Column(String(30), nullable=False, default=PapelDocumento.OUTRO.value)
    observacao = Column(Text, nullable=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)
    criado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)

    documento = relationship("Documento")
    ativo = relationship("AssetTag", back_populates="vinculos")

    __table_args__ = (
        UniqueConstraint("documento_id", "ativo_id", "papel", name="uq_documento_ativo_papel"),
    )


# ────────────────────────── FASE 52: pacotes ──────────────────────────


class TipoPacote(StrEnum):
    DATABOOK = "databook"
    HANDOVER = "handover"     # criado pelo fechamento (FASE 53)
    OUTRO = "outro"


class StatusPacote(StrEnum):
    RASCUNHO = "rascunho"     # itens editáveis; gera com a revisão ATUAL
    EMITIDO = "emitido"       # revisões fixadas; a lista não muda mais


class StatusGeracao(StrEnum):
    PENDENTE = "pendente"
    PROCESSANDO = "processando"
    CONCLUIDO = "concluido"
    ERRO = "erro"


class DocumentPackage(Base):
    __tablename__ = "pacotes_documentais"

    id = Column(Integer, primary_key=True)
    projeto_id = Column(Integer, ForeignKey("projetos.id"), nullable=False, index=True)
    codigo = Column(String(60), nullable=True)
    nome = Column(String(300), nullable=False)
    descricao = Column(Text, nullable=True)
    tipo = Column(String(20), nullable=False, default=TipoPacote.DATABOOK.value, index=True)
    ativo_id = Column(Integer, ForeignKey("ativos.id"), nullable=True, index=True)
    status = Column(String(20), nullable=False, default=StatusPacote.RASCUNHO.value)
    criado_em = Column(DateTime, default=utcnow, nullable=False)
    criado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    emitido_em = Column(DateTime, nullable=True)
    emitido_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)

    projeto = relationship("Projeto")
    ativo = relationship("AssetTag")
    criado_por = relationship("User", foreign_keys=[criado_por_id])
    itens = relationship("DocumentPackageItem", back_populates="pacote",
                         cascade="all, delete-orphan",
                         order_by="DocumentPackageItem.ordem")
    geracoes = relationship("PacoteGeracao", back_populates="pacote",
                            cascade="all, delete-orphan",
                            order_by="PacoteGeracao.id")


class DocumentPackageItem(Base):
    __tablename__ = "pacote_itens"

    id = Column(Integer, primary_key=True)
    pacote_id = Column(Integer, ForeignKey("pacotes_documentais.id"), nullable=False, index=True)
    documento_id = Column(Integer, ForeignKey("documentos.id"), nullable=False, index=True)
    # Nulo = revisão atual no momento da geração. A emissão do pacote fixa.
    revisao_id = Column(Integer, ForeignKey("revisoes.id"), nullable=True)
    secao = Column(String(100), nullable=False, default="Documentos")
    ordem = Column(Integer, nullable=False, default=0)
    observacao = Column(Text, nullable=True)

    pacote = relationship("DocumentPackage", back_populates="itens")
    documento = relationship("Documento")
    revisao = relationship("Revisao")

    __table_args__ = (
        UniqueConstraint("pacote_id", "documento_id", name="uq_pacote_item_documento"),
    )


class PacoteGeracao(Base):
    """Uma geração do ZIP. Imutável depois de concluída — é a evidência do
    que saiu: manifesto com revisão e checksum de cada arquivo."""

    __tablename__ = "pacote_geracoes"

    id = Column(Integer, primary_key=True)
    pacote_id = Column(Integer, ForeignKey("pacotes_documentais.id"), nullable=False, index=True)
    status = Column(String(20), nullable=False, default=StatusGeracao.PENDENTE.value)
    solicitado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    solicitado_em = Column(DateTime, default=utcnow, nullable=False)
    concluido_em = Column(DateTime, nullable=True)
    chave = Column(String(1000), nullable=True)            # no storage (FASE 59)
    nome_arquivo = Column(String(300), nullable=True)
    tamanho_bytes = Column(BigInteger, nullable=True)
    checksum_sha256 = Column(String(64), nullable=True)
    # Documentos que ENTRARAM: o download exige `download` em todos eles.
    documento_ids = Column(JSON, nullable=True)
    manifesto = Column(JSON, nullable=True)
    erro = Column(Text, nullable=True)

    pacote = relationship("DocumentPackage", back_populates="geracoes")
    solicitado_por = relationship("User")


# ────────────────────────── FASE 53: handover ──────────────────────────


class StatusHandover(StrEnum):
    ABERTO = "aberto"
    CONCLUIDO = "concluido"


class Handover(Base):
    __tablename__ = "handovers"

    id = Column(Integer, primary_key=True)
    projeto_id = Column(Integer, ForeignKey("projetos.id"), nullable=False, index=True)
    nome = Column(String(300), nullable=False)
    descricao = Column(Text, nullable=True)
    status = Column(String(20), nullable=False, default=StatusHandover.ABERTO.value)
    pacote_id = Column(Integer, ForeignKey("pacotes_documentais.id"), nullable=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)
    criado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    concluido_em = Column(DateTime, nullable=True)
    concluido_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)

    projeto = relationship("Projeto")
    pacote = relationship("DocumentPackage")
    requisitos = relationship("HandoverRequisito", back_populates="handover",
                              cascade="all, delete-orphan",
                              order_by="HandoverRequisito.ordem")
    pendencias = relationship("HandoverPendencia", back_populates="handover",
                              cascade="all, delete-orphan",
                              order_by="HandoverPendencia.criada_em")


class HandoverRequisito(Base):
    """Um item do checklist de fechamento.

    O critério é UM documento específico (`documento_id`) ou um FILTRO sobre os
    documentos do projeto (tipo documental, disciplina, ativo/papel), com uma
    quantidade mínima. Os `exige_*` dizem o que cada documento encontrado
    precisa cumprir: vigente, revisão atual aprovada, as-built aprovado.
    """

    __tablename__ = "handover_requisitos"

    id = Column(Integer, primary_key=True)
    handover_id = Column(Integer, ForeignKey("handovers.id"), nullable=False, index=True)
    descricao = Column(String(300), nullable=False)
    documento_id = Column(Integer, ForeignKey("documentos.id"), nullable=True)
    tipo_documental_id = Column(Integer, ForeignKey("taxonomia_itens.id"), nullable=True)
    disciplina_id = Column(Integer, ForeignKey("taxonomia_itens.id"), nullable=True)
    ativo_id = Column(Integer, ForeignKey("ativos.id"), nullable=True)
    papel = Column(String(30), nullable=True)
    quantidade_minima = Column(Integer, nullable=False, default=1)
    exige_vigente = Column(Boolean, nullable=False, default=True)
    exige_revisao_aprovada = Column(Boolean, nullable=False, default=True)
    exige_as_built = Column(Boolean, nullable=False, default=False)
    secao = Column(String(100), nullable=True)      # pasta no pacote de entrega
    ordem = Column(Integer, nullable=False, default=0)

    handover = relationship("Handover", back_populates="requisitos")


class HandoverPendencia(Base):
    """Pendência registrada à mão (punch list documental). Aberta, bloqueia o
    fechamento como qualquer requisito não atendido."""

    __tablename__ = "handover_pendencias"

    id = Column(Integer, primary_key=True)
    handover_id = Column(Integer, ForeignKey("handovers.id"), nullable=False, index=True)
    descricao = Column(Text, nullable=False)
    documento_id = Column(Integer, ForeignKey("documentos.id"), nullable=True)
    responsavel_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    prazo = Column(Date, nullable=True)
    resolvida = Column(Boolean, nullable=False, default=False)
    resolucao = Column(Text, nullable=True)
    criada_em = Column(DateTime, default=utcnow, nullable=False)
    criada_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    resolvida_em = Column(DateTime, nullable=True)
    resolvida_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)

    handover = relationship("Handover", back_populates="pendencias")
    responsavel = relationship("User", foreign_keys=[responsavel_id])


__all__ = [
    "AssetTag", "DocumentPackage", "DocumentPackageItem", "DocumentRelation",
    "DocumentoAtivo", "Handover", "HandoverPendencia", "HandoverRequisito", "PacoteGeracao",
    "PapelDocumento", "StatusAtivo", "StatusGeracao", "StatusHandover", "StatusPacote",
    "TipoPacote", "TipoRelacao",
]
