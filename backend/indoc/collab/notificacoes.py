"""Emissão de notificações (FASE 18).

Mesma postura da auditoria: **falha ao notificar não derruba a operação**. Se
gravar o aviso falhar, o documento já foi aprovado e continua aprovado — o erro
vai para o log da aplicação.
"""
import logging
from collections.abc import Iterable
from typing import Optional

from sqlalchemy.orm import Session

import config
from indoc.collab.models import EstadoNotificacao, Notification, TipoNotificacao, quer_receber
from indoc.core.time import utcnow

logger = logging.getLogger("indoc.notificacoes")


def notificar(
    db: Session,
    usuarios: Iterable[int],
    tipo: TipoNotificacao | str,
    titulo: str,
    mensagem: Optional[str] = None,
    *,
    documento_id: Optional[int] = None,
    comentario_id: Optional[int] = None,
    link: Optional[str] = None,
    origem_usuario_id: Optional[int] = None,
    commit: bool = True,
) -> list[Notification]:
    """Cria notificações para os usuários indicados.

    Duas regras que evitam ruído:

    - **não notifica quem causou o evento** — quem aprovou não precisa ser
      avisado de que aprovou;
    - respeita a preferência do usuário para aquele tipo (FASE 19).
    """
    criadas: list[Notification] = []
    try:
        alvos = {u for u in usuarios if u and u != origem_usuario_id}
        for usuario_id in sorted(alvos):
            if not quer_receber(db, usuario_id, str(tipo)):
                continue
            n = Notification(
                usuario_id=usuario_id,
                tipo=str(tipo),
                titulo=titulo[:300],
                mensagem=mensagem,
                documento_id=documento_id,
                comentario_id=comentario_id,
                link=link,
                origem_usuario_id=origem_usuario_id,
                created_at=utcnow(),
            )
            db.add(n)
            criadas.append(n)

        if criadas:
            if commit:
                db.commit()
            else:
                db.flush()
            _por_email(db, criadas)
    except Exception:
        logger.exception("Falha ao notificar (tipo=%s)", tipo)
        # Mesmo critério da auditoria: só desfazemos o que é nosso.
        if commit:
            try:
                db.rollback()
            except Exception:
                logger.exception("Falha no rollback após erro de notificação")
        return []
    return criadas


def _por_email(db: Session, criadas: list) -> None:
    """Canal de e-mail (FASES 18/19/56): só para quem LIGOU o e-mail naquele tipo.

    O padrão da preferência de e-mail é desligado — o plano pede para evitar
    spam, e e-mail que ninguém pediu é exatamente isso. Sem SMTP configurado,
    nada é tentado.
    """
    from indoc.collab.models import preferencia_de
    from indoc.integrations.providers import EmailProvider
    from indoc.users.models import User

    if not EmailProvider().configurado():
        return
    try:
        from tasks import enviar_email

        for n in criadas:
            pref = preferencia_de(db, n.usuario_id, n.tipo)
            # Com o resumo diário ligado, o tipo vai no resumo e não a cada
            # evento — o mesmo aviso duas vezes é o spam da FASE 19.
            if not (pref and pref.email) or pref.digest_diario:
                continue
            user = db.query(User).filter(User.id == n.usuario_id, User.is_active.is_(True)).first()
            if user and user.email:
                link = f"\n\n{config.APP_URL}{n.link}" if config.APP_URL and n.link else ""
                enviar_email.delay(user.email, f"[Indoc] {n.titulo}", (n.mensagem or n.titulo) + link)
    except Exception:
        logger.exception("Falha ao enfileirar e-mails de notificação")


def nao_lidas(db: Session, usuario_id: int) -> int:
    return db.query(Notification).filter(
        Notification.usuario_id == usuario_id,
        Notification.estado == EstadoNotificacao.NAO_LIDA.value,
    ).count()


def marcar_lidas(db: Session, usuario_id: int, ids: Optional[list[int]] = None) -> int:
    q = db.query(Notification).filter(
        Notification.usuario_id == usuario_id,
        Notification.estado == EstadoNotificacao.NAO_LIDA.value,
    )
    if ids:
        q = q.filter(Notification.id.in_(ids))

    agora = utcnow()
    total = 0
    for n in q.all():
        n.estado = EstadoNotificacao.LIDA.value
        n.lida_em = agora
        total += 1
    db.commit()
    return total


# ────────────────────────── eventos de documento ──────────────────────────

def notificar_movimentacao(db: Session, doc, atividade, acao: str, user) -> None:
    """Avisa quem passa a deter o documento depois de uma transição."""
    from indoc.workflow import motor

    if atividade is None:
        return
    destinatarios = motor.usuarios_da_atividade(db, doc, atividade)
    if not destinatarios:
        return

    tipo = (
        TipoNotificacao.REPROVACAO if acao == "reprovado"
        else TipoNotificacao.APROVACAO if acao == "aprovado"
        else TipoNotificacao.DOCUMENTO_ATRIBUIDO
    )
    notificar(
        db, destinatarios, tipo,
        titulo=f"{doc.codigo} — {atividade.nome}",
        mensagem=f"O documento '{doc.nome}' está aguardando você em "
                 f"'{atividade.nome}'.",
        documento_id=doc.id,
        link=f"/documentos/{doc.id}",
        origem_usuario_id=getattr(user, "id", None),
    )


def notificar_comentario(db: Session, comentario, doc, mencionados: list[int], user) -> None:
    """Avisa o responsável e os mencionados.

    Menção e comentário são tipos distintos porque o usuário pode querer
    desligar um e manter o outro.
    """
    if mencionados:
        notificar(
            db, mencionados, TipoNotificacao.MENCAO,
            titulo=f"Você foi mencionado em {doc.codigo}",
            mensagem=comentario.texto[:500],
            documento_id=doc.id, comentario_id=comentario.id,
            link=f"/documentos/{doc.id}",
            origem_usuario_id=getattr(user, "id", None),
        )

    interessados = {doc.responsavel_id}
    if comentario.pai is not None:
        interessados.add(comentario.pai.usuario_id)
    interessados -= set(mencionados)

    notificar(
        db, interessados, TipoNotificacao.COMENTARIO,
        titulo=f"Novo comentário em {doc.codigo}",
        mensagem=comentario.texto[:500],
        documento_id=doc.id, comentario_id=comentario.id,
        link=f"/documentos/{doc.id}",
        origem_usuario_id=getattr(user, "id", None),
    )


def notificar_delegacao(db: Session, delegacao, user) -> None:
    notificar(
        db, [delegacao.delegado_id], TipoNotificacao.DELEGACAO,
        titulo="Você recebeu uma delegação",
        mensagem=delegacao.motivo or "Você pode agir em nome de outro usuário.",
        link="/tarefas?categoria=delegados",
        origem_usuario_id=getattr(user, "id", None),
    )


__all__ = [
    "notificar",
    "nao_lidas",
    "marcar_lidas",
    "notificar_movimentacao",
    "notificar_comentario",
    "notificar_delegacao",
]
