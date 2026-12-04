"""Revisão como entidade de primeira classe (FASE 7).

Antes, "revisão" era um inteiro em `Documento.revisao_indice`. Isso bastava
para numerar, mas não para nada que o EDMS precisa depois:

- a GRD (FASE 23) tem de fotografar **qual revisão** foi enviada;
- o checksum (FASE 8) é de um arquivo **de uma revisão**;
- a comparação (FASE 35) precisa de duas revisões identificáveis;
- a confirmação de recebimento (FASE 25) registra a revisão recebida.

Nada de histórico é apagado: revisão antiga permanece, e a marcação de obsoleta
é um status, não uma exclusão.

## Esquemas de rótulo

O índice interno é sempre 0, 1, 2… O que o usuário vê é o RÓTULO, derivado do
índice pelo esquema configurado no projeto:

    numerico    0, 1, 2, 3        (índice como está — usado por padrão)
    alfabetico  A, B, C, …, Z, AA
    preliminar  P0, P1, P2
    um_based    1, 2, 3           (o que o Indoc exibia antes desta fase)

`um_based` é o padrão porque reproduz exatamente o rótulo que a interface já
mostrava (`revisao_indice + 1`). Trocar o esquema de um projeto muda apenas a
exibição — o índice, que é o que liga arquivos e histórico, nunca muda.
"""
from sqlalchemy import Column, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import relationship

from indoc.core.database import Base
from indoc.core.time import utcnow

# ── status da revisão ──
STATUS_RASCUNHO = "rascunho"
STATUS_EMITIDA = "emitida"
STATUS_EM_ANALISE = "em_analise"
STATUS_APROVADA = "aprovada"
STATUS_REPROVADA = "reprovada"
STATUS_OBSOLETA = "obsoleta"

STATUS_REVISAO = (
    STATUS_RASCUNHO, STATUS_EMITIDA, STATUS_EM_ANALISE,
    STATUS_APROVADA, STATUS_REPROVADA, STATUS_OBSOLETA,
)

# ── esquemas de rótulo ──
ESQUEMA_NUMERICO = "numerico"
ESQUEMA_ALFABETICO = "alfabetico"
ESQUEMA_PRELIMINAR = "preliminar"
ESQUEMA_UM_BASED = "um_based"

ESQUEMAS = (ESQUEMA_UM_BASED, ESQUEMA_NUMERICO, ESQUEMA_ALFABETICO, ESQUEMA_PRELIMINAR)

# Preserva o rótulo que a interface já exibia antes da FASE 7.
ESQUEMA_PADRAO = ESQUEMA_UM_BASED


def _alfabetico(indice: int) -> str:
    """0→A, 25→Z, 26→AA. Base 26 bijetiva, como coluna de planilha."""
    rotulo = ""
    n = indice
    while True:
        rotulo = chr(ord("A") + n % 26) + rotulo
        n = n // 26 - 1
        if n < 0:
            break
    return rotulo


def rotulo_para(indice: int, esquema: str = ESQUEMA_PADRAO) -> str:
    """Rótulo exibido para um índice interno."""
    if indice < 0:
        raise ValueError("índice de revisão não pode ser negativo")
    if esquema == ESQUEMA_ALFABETICO:
        return _alfabetico(indice)
    if esquema == ESQUEMA_PRELIMINAR:
        return f"P{indice}"
    if esquema == ESQUEMA_NUMERICO:
        return str(indice)
    return str(indice + 1)  # um_based


class Revisao(Base):
    __tablename__ = "revisoes"

    id = Column(Integer, primary_key=True)
    documento_id = Column(Integer, ForeignKey("documentos.id"), nullable=False, index=True)

    # Índice interno, 0-based. É o que liga arquivos, histórico e caminho no
    # disco — nunca muda, mesmo que o esquema de rótulo seja trocado.
    indice = Column(Integer, nullable=False)
    rotulo = Column(String(20), nullable=False)

    descricao = Column(Text, nullable=True)
    motivo = Column(Text, nullable=True)
    status = Column(String(20), nullable=False, default=STATUS_RASCUNHO, index=True)

    criada_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    criada_em = Column(DateTime, default=utcnow, nullable=False)
    emitida_em = Column(Date, nullable=True)
    obsoleta_em = Column(DateTime, nullable=True)

    documento = relationship("Documento", back_populates="revisoes",
                             foreign_keys=[documento_id])
    criada_por = relationship("User")
    arquivos = relationship("DocumentoArquivo", back_populates="revisao",
                            order_by="DocumentoArquivo.created_at")

    __table_args__ = (
        UniqueConstraint("documento_id", "indice", name="uq_revisao_documento_indice"),
    )

    @property
    def obsoleta(self) -> bool:
        return self.status == STATUS_OBSOLETA


__all__ = [
    "Revisao",
    "rotulo_para",
    "ESQUEMAS",
    "ESQUEMA_PADRAO",
    "ESQUEMA_NUMERICO",
    "ESQUEMA_ALFABETICO",
    "ESQUEMA_PRELIMINAR",
    "ESQUEMA_UM_BASED",
    "STATUS_REVISAO",
    "STATUS_RASCUNHO",
    "STATUS_EMITIDA",
    "STATUS_EM_ANALISE",
    "STATUS_APROVADA",
    "STATUS_REPROVADA",
    "STATUS_OBSOLETA",
]
