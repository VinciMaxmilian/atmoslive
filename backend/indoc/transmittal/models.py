"""GRD / Transmittal (FASES 23, 24 e 25).

Uma GRD é a **fotografia imutável** das revisões enviadas naquele momento. É o
documento que prova o que foi entregue, para quem e quando — e é por isso que
`TransmittalDocument` grava o `revisao_id` e o `arquivo_id` específicos, não só
o documento.

Se guardasse apenas `documento_id`, reabrir a GRD meses depois mostraria a
revisão **atual**, e não a que de fato saiu. Isso destruiria a única coisa que a
GRD existe para registrar.

## Ciclo

    rascunho -> emitida -> recebida
                       \\-> cancelada

Só o rascunho é editável. Depois de emitida, a lista de itens está congelada:
para corrigir, emite-se outra GRD.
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


class StatusGRD(StrEnum):
    RASCUNHO = "rascunho"
    EMITIDA = "emitida"
    RECEBIDA = "recebida"
    CANCELADA = "cancelada"


STATUS_GRD = tuple(s.value for s in StatusGRD)


class Transmittal(Base):
    __tablename__ = "transmittals"

    id = Column(Integer, primary_key=True)
    numero = Column(String(100), nullable=False, unique=True)
    projeto_id = Column(Integer, ForeignKey("projetos.id"), nullable=False, index=True)

    # Origem e destino são texto: o destinatário costuma ser uma empresa ou um
    # setor, não necessariamente um usuário cadastrado. `destinatarios` liga os
    # usuários do Indoc que devem confirmar recebimento.
    origem = Column(String(200), nullable=True)
    destino = Column(String(200), nullable=False)

    # Item da taxonomia `finalidade` (Aprovação, Informação, Construção…).
    finalidade_id = Column(Integer, ForeignKey("taxonomia_itens.id"), nullable=True)
    motivo = Column(Text, nullable=True)
    observacao = Column(Text, nullable=True)

    status = Column(String(20), nullable=False, default=StatusGRD.RASCUNHO.value,
                    index=True)
    data_emissao = Column(Date, nullable=True)
    prazo_resposta = Column(Date, nullable=True)

    created_at = Column(DateTime, default=utcnow, nullable=False)
    created_by_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    emitida_em = Column(DateTime, nullable=True)
    emitida_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    cancelada_em = Column(DateTime, nullable=True)
    motivo_cancelamento = Column(Text, nullable=True)

    projeto = relationship("Projeto")
    finalidade = relationship("TaxonomyItem")
    created_by = relationship("User", foreign_keys=[created_by_id])
    emitida_por = relationship("User", foreign_keys=[emitida_por_id])
    itens = relationship(
        "TransmittalDocument", back_populates="transmittal",
        cascade="all, delete-orphan", order_by="TransmittalDocument.ordem",
    )
    destinatarios = relationship(
        "TransmittalDestinatario", back_populates="transmittal",
        cascade="all, delete-orphan",
    )

    @property
    def emitida(self) -> bool:
        return self.status in (StatusGRD.EMITIDA.value, StatusGRD.RECEBIDA.value)

    @property
    def editavel(self) -> bool:
        return self.status == StatusGRD.RASCUNHO.value


class TransmittalDocument(Base):
    """Um item da GRD: documento + revisão + arquivo, exatamente como saiu.

    Os campos de texto (`codigo`, `titulo`, `revisao_rotulo`) são cópias, pelo
    mesmo motivo do `LDItem`: a GRD precisa continuar legível mesmo que o
    documento seja renomeado ou recodificado depois.
    """

    __tablename__ = "transmittal_documentos"

    id = Column(Integer, primary_key=True)
    transmittal_id = Column(Integer, ForeignKey("transmittals.id"),
                            nullable=False, index=True)
    ordem = Column(Integer, nullable=False, default=0)

    documento_id = Column(Integer, ForeignKey("documentos.id"), nullable=False, index=True)
    revisao_id = Column(Integer, ForeignKey("revisoes.id"), nullable=False)
    arquivo_id = Column(Integer, ForeignKey("documento_arquivos.id"), nullable=True)

    codigo = Column(String(100), nullable=True)
    titulo = Column(String(500), nullable=True)
    revisao_rotulo = Column(String(20), nullable=True)
    # Checksum do arquivo no momento do envio: prova de qual conteúdo saiu.
    checksum_sha256 = Column(String(64), nullable=True)
    observacao = Column(Text, nullable=True)

    transmittal = relationship("Transmittal", back_populates="itens")
    documento = relationship("Documento")
    revisao = relationship("Revisao")
    arquivo = relationship("DocumentoArquivo")

    __table_args__ = (
        # O mesmo documento pode entrar duas vezes só se for revisão diferente.
        UniqueConstraint("transmittal_id", "documento_id", "revisao_id",
                         name="uq_grd_documento_revisao"),
        Index("ix_grd_item_ordem", "transmittal_id", "ordem"),
    )


class TransmittalDestinatario(Base):
    """Quem precisa confirmar o recebimento (FASE 25)."""

    __tablename__ = "transmittal_destinatarios"

    id = Column(Integer, primary_key=True)
    transmittal_id = Column(Integer, ForeignKey("transmittals.id"),
                            nullable=False, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)

    confirmado_em = Column(DateTime, nullable=True)
    confirmado_ip = Column(String(45), nullable=True)
    visualizado_em = Column(DateTime, nullable=True)

    transmittal = relationship("Transmittal", back_populates="destinatarios")
    usuario = relationship("User")

    __table_args__ = (
        UniqueConstraint("transmittal_id", "usuario_id", name="uq_grd_destinatario"),
    )

    @property
    def confirmado(self) -> bool:
        return self.confirmado_em is not None


class TemplateNumeroGRD(Base):
    """Template de numeração da GRD (FASE 24).

    Reaproveita o contador de `indoc/coding` — a garantia de unicidade e o
    comportamento sob concorrência são os mesmos, e não fazia sentido ter dois
    mecanismos de sequencial no sistema.
    """

    __tablename__ = "templates_numero_grd"

    id = Column(Integer, primary_key=True)
    nome = Column(String(200), nullable=False)
    template = Column(String(300), nullable=False)
    projeto_id = Column(Integer, ForeignKey("projetos.id"), nullable=True)
    tamanho_sequencial = Column(Integer, nullable=False, default=4)
    ativo = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=utcnow)

    projeto = relationship("Projeto")

    __table_args__ = (
        UniqueConstraint("projeto_id", name="uq_template_grd_projeto"),
    )


__all__ = [
    "Transmittal",
    "TransmittalDocument",
    "TransmittalDestinatario",
    "TemplateNumeroGRD",
    "StatusGRD",
    "STATUS_GRD",
]
