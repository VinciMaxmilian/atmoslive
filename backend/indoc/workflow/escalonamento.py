"""Escalonamento de SLA (FASE 12).

O plano descreve o escalonamento assim:

    Após X horas de atraso → avisar responsável
    Após Y                → avisar coordenador
    Após Z                → avisar gerente

Isso é uma **lista**, não três campos. Três colunas em `Atividade` limitariam o
escalonamento a três degraus e cravariam no schema os nomes "coordenador" e
"gerente", que não existem como papel neste sistema. Uma linha por degrau
permite dois degraus numa atividade e cinco noutra, e deixa o destino ser
escolhido entre o que o sistema de fato conhece: um usuário, um grupo, um
perfil, o responsável do documento ou quem detém a atividade.
"""
from enum import StrEnum

from sqlalchemy import Boolean, Column, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import relationship

from indoc.core.database import Base


class DestinoEscalonamento(StrEnum):
    """Para quem sobe o aviso neste degrau."""

    RESPONSAVEL_ATIVIDADE = "responsavel_atividade"
    RESPONSAVEL_DOCUMENTO = "responsavel_documento"
    USUARIO = "usuario"
    GRUPO = "grupo"
    PERFIL = "perfil"


DESTINOS_ESCALONAMENTO = tuple(d.value for d in DestinoEscalonamento)

# Destinos que exigem um alvo explícito. Os outros saem do documento ou da
# própria atividade.
DESTINOS_COM_ALVO = frozenset({
    DestinoEscalonamento.USUARIO.value,
    DestinoEscalonamento.GRUPO.value,
    DestinoEscalonamento.PERFIL.value,
})


class EscalonamentoSLA(Base):
    """Um degrau: depois de tantas horas DE ATRASO, avisar alguém.

    `apos_horas` conta a partir do vencimento, não do início — é o atraso que
    escala. Zero significa "assim que vencer".
    """

    __tablename__ = "escalonamentos_sla"

    id = Column(Integer, primary_key=True)
    atividade_id = Column(Integer, ForeignKey("atividades.id"), nullable=False, index=True)
    apos_horas = Column(Integer, nullable=False)

    destino = Column(String(30), nullable=False)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    grupo_id = Column(Integer, ForeignKey("grupos.id"), nullable=True)
    perfil_id = Column(Integer, ForeignKey("perfis.id"), nullable=True)

    ativo = Column(Boolean, default=True, nullable=False)

    atividade = relationship("Atividade")
    usuario = relationship("User")
    grupo = relationship("Grupo")
    perfil = relationship("Perfil")

    __table_args__ = (
        # Dois degraus no mesmo instante seriam dois avisos idênticos.
        UniqueConstraint("atividade_id", "apos_horas", name="uq_escalonamento_degrau"),
    )


__all__ = [
    "EscalonamentoSLA",
    "DestinoEscalonamento",
    "DESTINOS_ESCALONAMENTO",
    "DESTINOS_COM_ALVO",
]
