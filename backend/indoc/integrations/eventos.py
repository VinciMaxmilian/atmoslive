"""Barramento de eventos de negócio (FASES 55 e 56).

`publicar(db, evento, dados)` é a única porta. Quem publica não sabe quem
escuta: webhooks inscritos e provedores de integração (Teams, e-mail...)
recebem pelo mesmo caminho, e acrescentar um assinante não muda o código de
negócio — o plano pede para "não misturar lógica de integração com models
centrais".

## Só depois do commit

Contrato: chama-se `publicar` DEPOIS do commit do fato de negócio — um webhook
nunca avisa de uma aprovação que acabou desfeita. As entregas são gravadas e
comitadas aqui, e só então (no `after_commit`) enfileiradas: o worker sempre
encontra a linha que vai entregar.

## Nunca derruba quem publica

Falha ao registrar ou enfileirar vai para o log. A aprovação não pode falhar
porque o servidor do ERP do cliente está fora do ar.
"""
import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import Session

logger = logging.getLogger("indoc.integracoes")

EVENTOS = (
    "documento_criado", "revisao_criada", "aprovado", "reprovado",
    "grd_emitida", "tarefa_criada", "processo_concluido",
)


def publicar(db: Session, evento: str, dados: dict[str, Any]) -> int:
    """Registra uma entrega por webhook inscrito. Devolve quantas."""
    from indoc.integrations.models import Webhook, WebhookEntrega

    if evento not in EVENTOS:
        logger.error("Evento desconhecido publicado: %s", evento)
        return 0
    try:
        payload = {"evento": evento,
                   "ocorrido_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "dados": dados}
        inscritos = [w for w in db.query(Webhook).filter(Webhook.ativo.is_(True)).all()
                     if evento in (w.eventos or [])]
        entregas = [WebhookEntrega(webhook_id=w.id, evento=evento, payload_json=payload)
                    for w in inscritos]
        db.add_all(entregas)
        db.flush()
        ids = [e.id for e in entregas]

        def _apos_commit(_sessao):
            _enfileirar(ids, evento, payload)

        event.listen(db, "after_commit", _apos_commit, once=True)
        db.commit()
        return len(ids)
    except Exception:
        logger.exception("Falha ao publicar evento %s", evento)
        return 0


def _enfileirar(ids: list[int], evento: str, payload: dict) -> None:
    try:
        from tasks import entregar_webhook, notificar_integracoes

        for entrega_id in ids:
            entregar_webhook.delay(entrega_id)
        notificar_integracoes.delay(evento, payload)
    except Exception:
        logger.exception("Falha ao enfileirar entregas do evento %s", evento)


__all__ = ["EVENTOS", "publicar"]
