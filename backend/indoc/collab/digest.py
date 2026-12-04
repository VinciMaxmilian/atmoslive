"""Resumo diário de notificações por e-mail (FASE 19).

A preferência já existia (`PreferenciaNotificacao.digest_diario`, por tipo de
evento); faltava a entrega. Uma vez por dia, depois de `DIGEST_HORA` no fuso
`DIGEST_FUSO`, cada usuário que ligou o resumo em algum tipo recebe UM e-mail
com as notificações desses tipos desde o resumo anterior.

## O resumo reúne o que chegou na central

A fonte é a tabela de notificações (a central interna é "a fonte da verdade do
que foi avisado", FASE 18). Tipo com a central desligada não gera notificação
e, portanto, não aparece no resumo — o resumo é um jeito de LER a central por
e-mail, não um canal paralelo.

## Resumo substitui o e-mail imediato

Tipo com resumo ligado não manda e-mail a cada evento (`notificacoes._por_email`)
— receber o mesmo aviso duas vezes é o spam que a FASE 19 pede para evitar.

## Idempotente por dia

`digests_notificacao` tem unique (usuário, dia). A linha é gravada ANTES de
enfileirar o e-mail — é ela que reserva o dia; o beat que rodar de novo (ou
dois workers ao mesmo tempo) encontra a reserva e não envia. Se enfileirar
falhar (broker fora), a reserva é desfeita e a próxima passada tenta de novo.
A tarefa roda de hora em hora; antes de `DIGEST_HORA` não faz nada.
"""
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import Column, Date, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import config
from indoc.collab.models import Notification, PreferenciaNotificacao, TipoNotificacao
from indoc.core.database import Base
from indoc.core.time import utcnow

logger = logging.getLogger("indoc.digest")

# Janela máxima: quem ficou uma semana sem resumo (SMTP fora, digest recém
# ligado) não recebe o histórico do ano inteiro.
JANELA_MAXIMA = timedelta(days=7)


class DigestNotificacao(Base):
    __tablename__ = "digests_notificacao"

    id = Column(Integer, primary_key=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    dia = Column(Date, nullable=False)              # dia local (DIGEST_FUSO)
    desde = Column(DateTime, nullable=False)        # janela coberta, UTC
    ate = Column(DateTime, nullable=False)
    total = Column(Integer, nullable=False, default=0)
    status = Column(String(20), nullable=False, default="reservado")   # reservado | enfileirado
    criado_em = Column(DateTime, nullable=False, default=utcnow)
    enfileirado_em = Column(DateTime, nullable=True)

    __table_args__ = (UniqueConstraint("usuario_id", "dia", name="uq_digest_usuario_dia"),)


def _fuso() -> ZoneInfo:
    try:
        return ZoneInfo(config.DIGEST_FUSO)
    except Exception:
        logger.warning("DIGEST_FUSO inválido (%s); usando America/Sao_Paulo", config.DIGEST_FUSO)
        return ZoneInfo("America/Sao_Paulo")


def agora_local(agora_utc: Optional[datetime] = None) -> datetime:
    base = (agora_utc or utcnow()).replace(tzinfo=timezone.utc)
    return base.astimezone(_fuso())


_ROTULOS = {
    TipoNotificacao.DOCUMENTO_ATRIBUIDO: "documento atribuído",
    TipoNotificacao.DOCUMENTO_ENVIADO: "documento enviado",
    TipoNotificacao.APROVACAO: "aprovação",
    TipoNotificacao.REPROVACAO: "reprovação",
    TipoNotificacao.COMENTARIO: "comentário",
    TipoNotificacao.MENCAO: "menção",
    TipoNotificacao.PRAZO_PROXIMO: "prazo próximo",
    TipoNotificacao.ATRASO: "atraso",
    TipoNotificacao.NOVA_REVISAO: "nova revisão",
    TipoNotificacao.DELEGACAO: "delegação",
    TipoNotificacao.NOVA_GRD: "nova GRD",
    TipoNotificacao.ASSINATURA: "assinatura",
    TipoNotificacao.PROCESSO: "processo",
}


def _rotulo_tipo(tipo: str) -> str:
    return _ROTULOS.get(tipo, tipo)


def usuarios_com_digest(db: Session) -> list[int]:
    from indoc.users.models import User

    linhas = (db.query(PreferenciaNotificacao.usuario_id)
              .join(User, User.id == PreferenciaNotificacao.usuario_id)
              .filter(PreferenciaNotificacao.digest_diario.is_(True), User.is_active.is_(True))
              .distinct().all())
    return sorted(u for (u,) in linhas)


def _janela_inicio(db: Session, usuario_id: int, agora: datetime) -> datetime:
    anterior = (db.query(DigestNotificacao.ate)
                .filter(DigestNotificacao.usuario_id == usuario_id)
                .order_by(DigestNotificacao.dia.desc()).first())
    inicio = anterior[0] if anterior else agora - timedelta(days=1)
    return max(inicio, agora - JANELA_MAXIMA)


def notificacoes_do_resumo(db: Session, usuario_id: int, desde: datetime, ate: datetime) -> list:
    tipos = [t for (t,) in db.query(PreferenciaNotificacao.tipo).filter(
        PreferenciaNotificacao.usuario_id == usuario_id,
        PreferenciaNotificacao.digest_diario.is_(True)).all()]
    if not tipos:
        return []
    return (db.query(Notification)
            .filter(Notification.usuario_id == usuario_id, Notification.tipo.in_(tipos),
                    Notification.created_at > desde, Notification.created_at <= ate)
            .order_by(Notification.created_at).all())


def montar_email(notificacoes: list, dia: date) -> tuple[str, str]:
    total = len(notificacoes)
    assunto = f"[Indoc] Resumo de {dia.strftime('%d/%m/%Y')}: {total} notificação(ões)"
    linhas = [f"Resumo das suas notificações — {dia.strftime('%d/%m/%Y')}", ""]
    for n in notificacoes[:config.DIGEST_MAX_ITENS]:
        link = f" — {config.APP_URL}{n.link}" if config.APP_URL and n.link else ""
        linhas.append(f"- [{_rotulo_tipo(n.tipo)}] {n.titulo}{link}")
    if total > config.DIGEST_MAX_ITENS:
        linhas.append(f"… e mais {total - config.DIGEST_MAX_ITENS}. Veja todas na central.")
    linhas += ["", "Para mudar o que entra neste resumo, ajuste as preferências em Notificações"
               + (f": {config.APP_URL}/notificacoes" if config.APP_URL else ".")]
    return assunto, "\n".join(linhas)


def enviar_resumos(db: Session, agora_utc: Optional[datetime] = None, *, forcar_hora: bool = False) -> dict:
    """Uma passada do beat. Nunca levanta: erro de um usuário não para os outros."""
    from indoc.integrations.providers import EmailProvider
    from indoc.users.models import User

    agora = agora_utc or utcnow()
    local = agora_local(agora)
    resultado = {"dia": local.date().isoformat(), "enviados": 0, "ja_enviados": 0, "vazios": 0,
                 "sem_email": 0, "falhas": 0}
    if not forcar_hora and local.hour < config.DIGEST_HORA:
        resultado["motivo"] = "antes do horário"
        return resultado
    if not EmailProvider().configurado():
        # Nada é reservado: quando o SMTP for configurado, o dia ainda sai.
        resultado["motivo"] = "SMTP não configurado"
        return resultado

    from tasks import enviar_email

    dia = local.date()
    for uid in usuarios_com_digest(db):
        try:
            if db.query(DigestNotificacao.id).filter(DigestNotificacao.usuario_id == uid,
                                                     DigestNotificacao.dia == dia).first():
                resultado["ja_enviados"] += 1
                continue
            user = db.get(User, uid)
            if not user or not user.email:
                resultado["sem_email"] += 1
                continue
            desde = _janela_inicio(db, uid, agora)
            itens = notificacoes_do_resumo(db, uid, desde, agora)
            if not itens:
                resultado["vazios"] += 1
                continue

            reserva = DigestNotificacao(usuario_id=uid, dia=dia, desde=desde, ate=agora,
                                        total=len(itens), status="reservado")
            db.add(reserva)
            try:
                db.commit()
            except IntegrityError:
                db.rollback()       # outro worker reservou primeiro
                resultado["ja_enviados"] += 1
                continue

            assunto, texto = montar_email(itens, dia)
            try:
                enviar_email.delay(user.email, assunto, texto)
            except Exception:
                logger.exception("Falha ao enfileirar o resumo do usuário %s", uid)
                db.delete(reserva)
                db.commit()
                resultado["falhas"] += 1
                continue
            reserva.status, reserva.enfileirado_em = "enfileirado", utcnow()
            db.commit()
            resultado["enviados"] += 1
        except Exception:
            logger.exception("Falha no resumo diário do usuário %s", uid)
            db.rollback()
            resultado["falhas"] += 1
    return resultado


__all__ = ["DigestNotificacao", "enviar_resumos", "montar_email", "notificacoes_do_resumo",
           "usuarios_com_digest"]
