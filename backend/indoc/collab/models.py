"""Comentários e notificações (FASES 16, 17 e 18).

## Comentário é sempre de uma REVISÃO

Um comentário feito sobre a revisão B não vale automaticamente para a C — ele
pode ter sido resolvido justamente pela nova revisão. Por isso `revisao_id` é
obrigatório: sem ele, "há 3 comentários abertos" seria ambíguo.

## Nada é apagado

O plano é explícito: "nunca perder histórico de comentários". Excluir marca
`excluido_em` e esvazia o texto; a linha, o autor e a data permanecem, e as
respostas continuam encadeadas.
"""
from enum import StrEnum
from typing import Optional

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from indoc.core.database import Base
from indoc.core.time import utcnow


class StatusComentario(StrEnum):
    """Ciclo do comentário técnico (FASE 17)."""

    ABERTO = "aberto"
    RESPONDIDO = "respondido"
    ACEITO = "aceito"
    REJEITADO = "rejeitado"
    ENCERRADO = "encerrado"


STATUS_COMENTARIO = tuple(s.value for s in StatusComentario)

# Status que ainda cobram ação de alguém.
STATUS_PENDENTES = frozenset({StatusComentario.ABERTO, StatusComentario.RESPONDIDO})


class DocumentComment(Base):
    __tablename__ = "documento_comentarios"

    id = Column(Integer, primary_key=True)
    documento_id = Column(Integer, ForeignKey("documentos.id"), nullable=False, index=True)
    revisao_id = Column(Integer, ForeignKey("revisoes.id"), nullable=False, index=True)

    # Resposta a outro comentário. NULL = comentário raiz da thread.
    parent_id = Column(Integer, ForeignKey("documento_comentarios.id"), nullable=True, index=True)

    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    texto = Column(Text, nullable=False)

    created_at = Column(DateTime, default=utcnow, nullable=False)
    editado_em = Column(DateTime, nullable=True)
    excluido_em = Column(DateTime, nullable=True)

    # ── FASE 17: folha de comentários técnicos ──
    # Preenchidos só quando o comentário é técnico; um comentário de conversa
    # deixa tudo nulo e continua sendo um comentário comum.
    codigo = Column(String(30), nullable=True)
    disciplina_id = Column(Integer, ForeignKey("taxonomia_itens.id"), nullable=True)
    pagina = Column(Integer, nullable=True)
    item = Column(String(100), nullable=True)
    status = Column(String(20), nullable=False, default=StatusComentario.ABERTO.value,
                    index=True)

    resolvido = Column(Boolean, nullable=False, default=False)
    resolvido_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    resolvido_em = Column(DateTime, nullable=True)

    documento = relationship("Documento")
    revisao = relationship("Revisao")
    usuario = relationship("User", foreign_keys=[usuario_id])
    resolvido_por = relationship("User", foreign_keys=[resolvido_por_id])
    disciplina = relationship("TaxonomyItem")
    respostas = relationship(
        "DocumentComment", back_populates="pai",
        cascade="all, delete-orphan", order_by="DocumentComment.created_at",
    )
    pai = relationship("DocumentComment", back_populates="respostas", remote_side=[id])
    mencoes = relationship(
        "ComentarioMencao", back_populates="comentario", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_comentario_doc_revisao", "documento_id", "revisao_id"),
        Index("ix_comentario_status", "documento_id", "status", "excluido_em"),
    )

    @property
    def excluido(self) -> bool:
        return self.excluido_em is not None

    @property
    def tecnico(self) -> bool:
        """Comentário com código/página/item é folha técnica (FASE 17)."""
        return any((self.codigo, self.pagina, self.item, self.disciplina_id))


class ComentarioMencao(Base):
    """@menção dentro de um comentário.

    Tabela própria em vez de varrer o texto a cada consulta: é assim que a
    caixa "mencionados" e a notificação sabem quem citar sem reparsear tudo.
    """

    __tablename__ = "comentario_mencoes"

    id = Column(Integer, primary_key=True)
    comentario_id = Column(Integer, ForeignKey("documento_comentarios.id"),
                           nullable=False, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)

    comentario = relationship("DocumentComment", back_populates="mencoes")
    usuario = relationship("User")


# ────────────────────────── notificações (FASE 18) ──────────────────────────

class TipoNotificacao(StrEnum):
    DOCUMENTO_ATRIBUIDO = "documento_atribuido"
    DOCUMENTO_ENVIADO = "documento_enviado"
    APROVACAO = "aprovacao"
    REPROVACAO = "reprovacao"
    COMENTARIO = "comentario"
    MENCAO = "mencao"
    PRAZO_PROXIMO = "prazo_proximo"
    ATRASO = "atraso"
    NOVA_REVISAO = "nova_revisao"
    DELEGACAO = "delegacao"
    # Reservados para as fases correspondentes.
    NOVA_GRD = "nova_grd"
    ASSINATURA = "assinatura"
    PROCESSO = "processo"   # FASE 49: tarefa de processo genérico
    # Atmos: avisos dos módulos Pessoas e Atendimento na mesma central.
    DOCUMENTO_VENCENDO = "documento_vencendo"
    PESSOA_DOCUMENTO_ENVIADO = "pessoa_documento_enviado"
    PESSOA_DOCUMENTO_ANALISADO = "pessoa_documento_analisado"
    ATENDIMENTO_ESCALADO = "atendimento_escalado"
    ATENDIMENTO_PEDIDO = "atendimento_pedido"


TIPOS_NOTIFICACAO = tuple(t.value for t in TipoNotificacao)


class EstadoNotificacao(StrEnum):
    NAO_LIDA = "nao_lida"
    LIDA = "lida"
    ARQUIVADA = "arquivada"


ESTADOS_NOTIFICACAO = tuple(e.value for e in EstadoNotificacao)


class Notification(Base):
    """Notificação interna.

    A entrega por e-mail/Teams/webhook é de fases posteriores; o que existe
    aqui é a central interna, que é a fonte da verdade do que foi avisado.

    Sem FK em `documento_id`: a notificação sobrevive à exclusão do documento,
    do mesmo modo que a auditoria.
    """

    __tablename__ = "notificacoes"

    id = Column(Integer, primary_key=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)

    tipo = Column(String(40), nullable=False, index=True)
    titulo = Column(String(300), nullable=False)
    mensagem = Column(Text, nullable=True)

    documento_id = Column(Integer, nullable=True, index=True)
    comentario_id = Column(Integer, nullable=True)
    # Link relativo para a tela que resolve a notificação.
    link = Column(String(400), nullable=True)

    estado = Column(String(20), nullable=False, default=EstadoNotificacao.NAO_LIDA.value,
                    index=True)
    created_at = Column(DateTime, default=utcnow, nullable=False, index=True)
    lida_em = Column(DateTime, nullable=True)

    # Quem causou o evento. Serve para não notificar a própria pessoa.
    origem_usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)

    usuario = relationship("User", foreign_keys=[usuario_id])
    origem_usuario = relationship("User", foreign_keys=[origem_usuario_id])

    __table_args__ = (
        Index("ix_notificacao_usuario_estado", "usuario_id", "estado", "created_at"),
    )


class PreferenciaNotificacao(Base):
    """Preferências por usuário e tipo (FASE 19).

    Ausência de linha significa "quer receber": o padrão é notificar, e quem
    não quer desliga. O contrário faria o sistema nascer mudo.
    """

    __tablename__ = "preferencias_notificacao"

    id = Column(Integer, primary_key=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    tipo = Column(String(40), nullable=False)

    interna = Column(Boolean, nullable=False, default=True)
    email = Column(Boolean, nullable=False, default=False)
    digest_diario = Column(Boolean, nullable=False, default=False)

    usuario = relationship("User")

    __table_args__ = (
        Index("ix_preferencia_usuario_tipo", "usuario_id", "tipo", unique=True),
    )


def preferencia_de(db, usuario_id: int, tipo: str) -> Optional[PreferenciaNotificacao]:
    return db.query(PreferenciaNotificacao).filter(
        PreferenciaNotificacao.usuario_id == usuario_id,
        PreferenciaNotificacao.tipo == tipo,
    ).first()


def quer_receber(db, usuario_id: int, tipo: str) -> bool:
    """Sem preferência gravada, recebe. Ver a nota em `PreferenciaNotificacao`."""
    pref = preferencia_de(db, usuario_id, tipo)
    return True if pref is None else pref.interna


__all__ = [
    "DocumentComment",
    "ComentarioMencao",
    "Notification",
    "PreferenciaNotificacao",
    "StatusComentario",
    "STATUS_COMENTARIO",
    "STATUS_PENDENTES",
    "TipoNotificacao",
    "TIPOS_NOTIFICACAO",
    "EstadoNotificacao",
    "ESTADOS_NOTIFICACAO",
    "quer_receber",
    "preferencia_de",
]
