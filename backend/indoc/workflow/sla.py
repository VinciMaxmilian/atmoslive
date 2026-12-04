"""A varredura de prazos (FASE 12).

Até aqui o sistema sabia dizer que um documento estava atrasado quando alguém
perguntava — a caixa de entrada calculava a situação na leitura. Ninguém
*avisava*. Este módulo é o que varre os prazos em aberto e dispara os avisos.

## Duas coisas diferentes

| | quando | para quem | uma vez? |
|---|---|---|---|
| **aviso antecipado** | `avisar_em` alcançado, ainda no prazo | quem detém a atividade | sim, `aviso_enviado_em` |
| **escalonamento** | já vencido, a cada degrau | o degrau configurado | um aviso por degrau, `escalonamentos` conta |

## Por que dispara todos os degraus devidos, não um por passagem

Se o worker ficar parado um dia e três degraus vencerem nesse meio-tempo, os
três disparam na volta. Avisar só o primeiro e deixar o gerente sem saber
durante mais três passagens seria esconder o atraso justamente de quem tem
poder de resolvê-lo. O contador garante que cada degrau avisa **uma vez**, e é
isso que impede a repetição.

## Sem degrau configurado, silêncio

Uma atividade sem `EscalonamentoSLA` não gera aviso de atraso — o documento
continua aparecendo como atrasado na caixa de entrada, que é onde ele já
aparecia. Inventar um destinatário padrão seria notificar alguém que ninguém
escolheu.

## A varredura não derruba nada

Roda fora de qualquer requisição. Um prazo que falhe é registrado no log e a
varredura segue para o próximo: um documento com dado inconsistente não pode
impedir o aviso de todos os outros.
"""
import logging
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from indoc.collab.models import TipoNotificacao
from indoc.collab.notificacoes import notificar
from indoc.core.time import utcnow
from indoc.documents.models import Documento
from indoc.workflow.escalonamento import DestinoEscalonamento, EscalonamentoSLA
from indoc.workflow.models import Atividade
from indoc.workflow.prazo import WorkflowDeadline

logger = logging.getLogger("indoc.sla")

# Teto por passagem. Uma base com 50 mil prazos vencidos não pode virar uma
# transação única de meia hora; a passagem seguinte pega o resto.
LIMITE_PADRAO = 500


def destinatarios(
    db: Session, doc: Documento, atividade: Atividade, regra: EscalonamentoSLA
) -> list[int]:
    """Quem recebe o aviso deste degrau."""
    from indoc.permissions.models import UsuarioGrupo, UsuarioPerfil
    from indoc.workflow.motor import usuarios_da_atividade

    destino = regra.destino

    if destino == DestinoEscalonamento.RESPONSAVEL_ATIVIDADE:
        return usuarios_da_atividade(db, doc, atividade)
    if destino == DestinoEscalonamento.RESPONSAVEL_DOCUMENTO:
        return [doc.responsavel_id] if doc.responsavel_id else []
    if destino == DestinoEscalonamento.USUARIO and regra.usuario_id:
        return [regra.usuario_id]
    if destino == DestinoEscalonamento.GRUPO and regra.grupo_id:
        return [u for (u,) in db.query(UsuarioGrupo.usuario_id).filter(
            UsuarioGrupo.grupo_id == regra.grupo_id
        ).all()]
    if destino == DestinoEscalonamento.PERFIL and regra.perfil_id:
        return [u for (u,) in db.query(UsuarioPerfil.usuario_id).filter(
            UsuarioPerfil.perfil_id == regra.perfil_id
        ).all()]
    return []


def _regras(db: Session, atividade_id: int) -> list[EscalonamentoSLA]:
    """Degraus ativos da atividade, do mais cedo para o mais tarde."""
    return db.query(EscalonamentoSLA).filter(
        EscalonamentoSLA.atividade_id == atividade_id,
        EscalonamentoSLA.ativo.is_(True),
    ).order_by(EscalonamentoSLA.apos_horas, EscalonamentoSLA.id).all()


def _rotulo(doc: Documento) -> str:
    return f"{doc.codigo} — {doc.nome}" if doc.codigo else doc.nome


def avisar_proximos(
    db: Session, agora: Optional[datetime] = None, limite: int = LIMITE_PADRAO
) -> int:
    """Aviso antecipado: está chegando a hora e ainda dá tempo.

    Uma vez só por prazo — `aviso_enviado_em` é o que garante isso. Repetir a
    cada passagem transformaria o aviso em ruído, e ruído é ignorado.
    """
    agora = agora or utcnow()
    pendentes = db.query(WorkflowDeadline).filter(
        WorkflowDeadline.concluido_em.is_(None),
        WorkflowDeadline.aviso_enviado_em.is_(None),
        WorkflowDeadline.avisar_em.isnot(None),
        WorkflowDeadline.avisar_em <= agora,
        WorkflowDeadline.vence_em > agora,
    ).limit(limite).all()

    enviados = 0
    for prazo in pendentes:
        try:
            doc, atividade = prazo.documento, prazo.atividade
            if doc is None or atividade is None:
                # Marca mesmo assim: sem documento não há a quem avisar, e
                # deixar em aberto faria a varredura reprocessá-lo para sempre.
                prazo.aviso_enviado_em = agora
                continue
            from indoc.workflow.motor import usuarios_da_atividade

            horas = prazo.horas_restantes(agora)
            notificar(
                db, usuarios_da_atividade(db, doc, atividade),
                TipoNotificacao.PRAZO_PROXIMO,
                f"Prazo próximo: {_rotulo(doc)}",
                f"'{atividade.nome}' vence em {horas}h.",
                documento_id=doc.id, link=f"/documentos/{doc.id}", commit=False,
            )
            prazo.aviso_enviado_em = agora
            enviados += 1
        except Exception:
            logger.exception("Falha no aviso antecipado do prazo %s", prazo.id)

    db.commit()
    return enviados


def escalonar_atrasados(
    db: Session, agora: Optional[datetime] = None, limite: int = LIMITE_PADRAO
) -> int:
    """Sobe o aviso de atraso pelos degraus configurados."""
    agora = agora or utcnow()
    atrasados = db.query(WorkflowDeadline).filter(
        WorkflowDeadline.concluido_em.is_(None),
        WorkflowDeadline.vence_em.isnot(None),
        WorkflowDeadline.vence_em < agora,
    ).order_by(WorkflowDeadline.vence_em).limit(limite).all()

    disparos = 0
    for prazo in atrasados:
        try:
            disparos += _escalonar_um(db, prazo, agora)
        except Exception:
            logger.exception("Falha ao escalonar o prazo %s", prazo.id)

    db.commit()
    return disparos


def _escalonar_um(db: Session, prazo: WorkflowDeadline, agora: datetime) -> int:
    doc, atividade = prazo.documento, prazo.atividade
    if doc is None or atividade is None:
        return 0

    regras = _regras(db, atividade.id)
    if not regras:
        return 0

    atraso_horas = (agora - prazo.vence_em).total_seconds() / 3600

    disparos = 0
    # `escalonamentos` guarda quantos degraus já avisaram. Como a lista vem
    # sempre na mesma ordem, o índice é a identidade do degrau.
    for indice, regra in enumerate(regras, start=1):
        if indice <= prazo.escalonamentos:
            continue
        if atraso_horas < regra.apos_horas:
            break  # os seguintes são ainda mais tarde

        alvos = destinatarios(db, doc, atividade, regra)
        notificar(
            db, alvos, TipoNotificacao.ATRASO,
            f"Atraso: {_rotulo(doc)}",
            f"'{atividade.nome}' está {int(atraso_horas)}h atrasada "
            f"(degrau {indice} de {len(regras)}).",
            documento_id=doc.id, link=f"/documentos/{doc.id}", commit=False,
        )
        # O contador sobe mesmo se `alvos` vier vazio: o degrau foi avaliado, e
        # um destino que não resolve ninguém não deve ser reavaliado para
        # sempre a cada passagem.
        prazo.escalonamentos = indice
        prazo.ultimo_aviso_em = agora
        disparos += 1

    return disparos


def varrer(
    db: Session, agora: Optional[datetime] = None, limite: int = LIMITE_PADRAO
) -> dict[str, int]:
    """Uma passagem completa. É o que a task periódica chama."""
    agora = agora or utcnow()
    avisos = avisar_proximos(db, agora, limite)
    atrasos = escalonar_atrasados(db, agora, limite)
    if avisos or atrasos:
        logger.info("Varredura de SLA: %s avisos, %s escalonamentos", avisos, atrasos)
    return {"avisos": avisos, "escalonamentos": atrasos}


__all__ = [
    "varrer", "avisar_proximos", "escalonar_atrasados", "destinatarios",
    "LIMITE_PADRAO",
]
