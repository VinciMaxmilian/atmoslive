"""Dead-letter: registro e reprocessamento de tarefas que falharam (FASE 61)."""
import logging

from sqlalchemy.orm import Session

from indoc.core.time import utcnow
from indoc.jobs import filas
from indoc.jobs.models import StatusFalha, TarefaFalha

logger = logging.getLogger("indoc.jobs")


def registrar_falha(tarefa, task_id, exc, args, kwargs, einfo=None) -> None:
    """Handler do sinal `task_failure`. Roda no worker; nunca levanta."""
    from database import SessionLocal

    db = SessionLocal()
    try:
        db.add(TarefaFalha(
            task_id=task_id, nome=tarefa.name, fila=filas.fila_de(tarefa.name),
            args_json=list(args or []), kwargs_json=dict(kwargs or {}),
            erro=f"{type(exc).__name__}: {exc}"[:500],
            traceback=str(einfo)[-8000:] if einfo else None,
            tentativas=(getattr(tarefa.request, "retries", 0) or 0) + 1,
        ))
        db.commit()
        logger.error("Tarefa %s (%s) foi para o dead-letter: %s", tarefa.name, task_id, exc)
    except Exception:
        logger.exception("Não foi possível registrar a falha da tarefa %s", task_id)
        db.rollback()
    finally:
        db.close()


def _preparar(db: Session, falha: TarefaFalha) -> None:
    """Ajustes de estado antes de refazer, quando a tarefa guarda estado próprio."""
    if falha.nome == "processar_upload":
        from indoc.documents.models import UploadJob

        job_id = falha.kwargs_json.get("job_id") or (falha.args_json or [None])[0]
        job = db.get(UploadJob, job_id) if job_id else None
        if job is not None and job.status != "concluido":
            job.status, job.erro_msg = "pendente", None


def reprocessar(db: Session, falha: TarefaFalha, user) -> str:
    """Reenfileira com os mesmos argumentos. Devolve o id da nova execução."""
    import tasks  # noqa: F401 - registra as tarefas no app deste processo
    from celery_app import celery_app

    if falha.status != StatusFalha.PENDENTE:
        raise ValueError(f"falha já {falha.status}")
    tarefa = celery_app.tasks.get(falha.nome)
    if tarefa is None:
        raise ValueError(f"tarefa desconhecida: {falha.nome}")
    _preparar(db, falha)
    falha.status = StatusFalha.REPROCESSADA.value
    falha.resolvida_em, falha.resolvida_por_id = utcnow(), user.id
    db.commit()
    resultado = tarefa.apply_async(args=falha.args_json, kwargs=falha.kwargs_json)
    falha.novo_task_id = resultado.id
    db.commit()
    return resultado.id


def descartar(db: Session, falha: TarefaFalha, user) -> None:
    if falha.status != StatusFalha.PENDENTE:
        raise ValueError(f"falha já {falha.status}")
    falha.status = StatusFalha.DESCARTADA.value
    falha.resolvida_em, falha.resolvida_por_id = utcnow(), user.id
    db.commit()


def tamanho_das_filas() -> dict[str, int] | None:
    """Mensagens esperando em cada fila (broker Redis). `None` se inacessível."""
    import redis

    import config

    try:
        r = redis.Redis.from_url(config.REDIS_URL, socket_connect_timeout=0.5,
                                 socket_timeout=0.5)
        return {f: int(r.llen(f)) for f in filas.FILAS}
    except Exception:
        return None
