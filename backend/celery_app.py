import sys
from pathlib import Path

# O `celery -A celery_app` só põe o diretório atual no sys.path ENQUANTO
# carrega o app (`cwd_in_path`) e depois o retira. Módulos do topo do backend
# importados tarde, dentro de função (`utils`, `schemas`…), davam
# ModuleNotFoundError só no worker — a API e o pytest não reproduzem.
#
# Inserido SEMPRE, mesmo se já estiver lá: quando este arquivo é importado, a
# entrada presente é justamente a que o `cwd_in_path` pôs e vai remover na
# saída. Com a nossa cópia a mais, sobra uma depois que ele limpa a dele.
_BACKEND = str(Path(__file__).resolve().parent)
sys.path.insert(0, _BACKEND)

from celery import Celery  # noqa: E402
from celery.signals import (  # noqa: E402
    before_task_publish,
    task_failure,
    task_postrun,
    task_prerun,
)

from config import (  # noqa: E402
    DIGEST_HORA,
    EXPORTACAO_RETENCAO_DIAS,
    REDIS_URL,
    RETENCAO_VARREDURA_HORAS,
    SLA_VARREDURA_MINUTOS,
    TMP_RETENCAO_HORAS,
    WEBHOOK_REENVIO_SEGUNDOS,
    setup_logging,
)
from indoc.jobs import filas  # noqa: E402

setup_logging()

# FASE 62: erros do worker também vão para o Sentry, se configurado.
from indoc.core.observabilidade import iniciar_sentry  # noqa: E402

iniciar_sentry("worker")

celery_app = Celery(
    "indoc",
    broker=REDIS_URL,
    backend=REDIS_URL,
    include=["tasks", "atmos.tarefas"],
    # FASE 61: retry com backoff, acks_late e timeout em toda tarefa.
    task_cls=filas.TarefaIndoc,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="America/Sao_Paulo",
    enable_utc=True,
    task_track_started=True,
    worker_prefetch_multiplier=1,
)
filas.configurar(celery_app)


# ── FASE 62: correlação API → worker ──
# O request_id de quem enfileirou viaja no header da mensagem; no worker, o id
# da tarefa vira `job_id` nos logs. Uma busca pelo request_id acha a
# requisição E o processamento assíncrono que ela disparou.
CABECALHO_REQUEST_ID = "indoc_request_id"
# Pilha por task_id: em modo eager o retry roda aninhado com o MESMO id.
_tokens: dict[str, list[tuple]] = {}


@before_task_publish.connect
def _propagar_request_id(headers=None, **_):
    from indoc.core.request_context import SEM_REQUISICAO, get_request_id

    rid = get_request_id()
    if headers is not None and rid != SEM_REQUISICAO:
        headers.setdefault(CABECALHO_REQUEST_ID, rid)


@task_prerun.connect
def _abrir_contexto(task_id=None, task=None, **_):
    from indoc.core import request_context as ctx

    pedido = task.request
    rid = pedido.get(CABECALHO_REQUEST_ID) or (pedido.headers or {}).get(CABECALHO_REQUEST_ID)
    # Em modo eager a tarefa roda dentro da requisição: o request_id já está
    # no contexto e não deve ser trocado.
    token_rid = ctx.set_request_id(rid) if ctx.request_id_valido(rid) else None
    _tokens.setdefault(task_id, []).append((token_rid, ctx.set_job_id(task_id or "-")))


@task_postrun.connect
def _fechar_contexto(task_id=None, **_):
    from indoc.core import request_context as ctx

    pilha = _tokens.get(task_id) or [(None, None)]
    token_rid, token_job = pilha.pop()
    if not pilha:
        _tokens.pop(task_id, None)
    if token_job is not None:
        ctx.reset_job_id(token_job)
    if token_rid is not None:
        ctx.reset_request_id(token_rid)


@task_failure.connect
def _dead_letter(sender=None, task_id=None, exception=None, args=None, kwargs=None,
                 einfo=None, **_):
    """Falha definitiva (sem mais tentativas) vai para `tarefas_falhas`."""
    from indoc.jobs import service

    service.registrar_falha(sender, task_id, exception, args, kwargs, einfo)


# ── FASE 12: varredura periódica de prazos ──
# `SLA_VARREDURA_MINUTOS=0` desliga o agendamento sem tirar a task do código:
# em desenvolvimento e nos testes não se quer um worker cutucando o banco, e a
# task continua chamável à mão.
agenda = {}
if SLA_VARREDURA_MINUTOS > 0:
    agenda["varrer-prazos"] = {
        "task": "tasks.varrer_prazos",
        "schedule": SLA_VARREDURA_MINUTOS * 60.0,
    }
# ── FASE 39: retenção — só cria pendências, nunca elimina ──
if RETENCAO_VARREDURA_HORAS > 0:
    agenda["varrer-retencao"] = {
        "task": "tasks.varrer_retencao",
        "schedule": RETENCAO_VARREDURA_HORAS * 3600.0,
    }
# ── FASE 55: nova tentativa dos webhooks que falharam ──
if WEBHOOK_REENVIO_SEGUNDOS > 0:
    agenda["reenviar-webhooks"] = {
        "task": "tasks.reenviar_webhooks",
        "schedule": float(WEBHOOK_REENVIO_SEGUNDOS),
    }
# ── FASE 61: área temporária de uploads que falharam ──
if TMP_RETENCAO_HORAS > 0:
    agenda["limpar-temporarios"] = {
        "task": "tasks.limpar_temporarios",
        "schedule": 3600.0,
    }
# ── FASE 58: ZIPs de exportação vencidos saem do storage ──
if EXPORTACAO_RETENCAO_DIAS > 0:
    agenda["expirar-exportacoes"] = {
        "task": "tasks.expirar_exportacoes",
        "schedule": 3600.0,
    }
# ── FASE 19: resumo diário de notificações ──
# De hora em hora, e não uma vez às DIGEST_HORA: se o beat estiver parado
# naquela hora (deploy, reinício), o resumo sai na passada seguinte do mesmo
# dia. A unique por (usuário, dia) impede o segundo envio.
if DIGEST_HORA >= 0:
    agenda["resumo-diario-notificacoes"] = {
        "task": "tasks.enviar_resumos_diarios",
        "schedule": 3600.0,
    }
# ── Atmos ──
agenda["atmos-atendimento-varrer"] = {"task": "atmos.atendimento.varrer", "schedule": 60.0}
agenda["atmos-pessoas-vencimentos"] = {"task": "atmos.pessoas.varrer_vencimentos", "schedule": 6 * 3600.0}
agenda["atmos-medir-uso"] = {"task": "atmos.plataforma.medir_uso", "schedule": 6 * 3600.0}
celery_app.conf.beat_schedule = agenda
