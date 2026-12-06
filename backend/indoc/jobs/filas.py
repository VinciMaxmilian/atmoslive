"""Filas, rotas e política de execução das tarefas (FASE 61).

Uma fila por natureza de trabalho, para que um lote de OCR não atrase o
e-mail de aprovação e para escalar cada uma separadamente:

    celery -A celery_app worker -Q upload,notification --concurrency 4
    celery -A celery_app worker -Q ocr,index,preview   --concurrency 2

Sem `-Q` o worker consome todas — é o modo de desenvolvimento.

Política comum (classe `TarefaIndoc`):

- **retry com backoff exponencial e jitter** só para erro transitório (E/S,
  banco fora do ar). Erro de regra de negócio falharia igual na próxima vez;
- **timeout** suave e duro em toda tarefa — nenhuma fica pendurada para
  sempre segurando um processo;
- **acks_late**: a mensagem só sai da fila quando a tarefa termina. Se o
  worker morrer no meio, outro refaz. Por isso toda tarefa precisa ser
  **idempotente** — e cada uma documenta como é;
- **dead-letter**: falha definitiva vira `TarefaFalha` (ver `service`).
"""
from celery import Task
from kombu import Queue
from sqlalchemy.exc import InterfaceError, OperationalError

import config

FILA_PADRAO = "default"
FILAS = ("upload", "ocr", "index", "preview", "report", "notification", "ai",
         "manutencao", FILA_PADRAO)

# preview, report e ai já existem para que o deploy declare os workers desde
# já; as tarefas chegam com as fases correspondentes.
ROTAS = {
    "processar_upload": "upload",
    "tasks.extrair_conteudo": "ocr",
    "tasks.reindexar_conteudo": "index",
    "tasks.enviar_email": "notification",
    "tasks.entregar_webhook": "notification",
    "tasks.reenviar_webhooks": "notification",
    "tasks.notificar_integracoes": "notification",
    "tasks.varrer_prazos": "manutencao",
    "tasks.varrer_retencao": "manutencao",
    "tasks.limpar_temporarios": "manutencao",
    "tasks.gerar_pacote_documental": "report",   # FASE 52/53: ZIP do databook/entrega
    "tasks.indexar_ia": "ai",                    # FASE 72: trechos/embedding do RAG
    "tasks.reindexar_ia": "ai",
    # FASES 57/83: importação cria documentos e passa pelo antivírus como o
    # upload; em passagens curtas, para não prender a fila (ver transfer).
    "tasks.executar_importacao": "upload",
    "tasks.gerar_exportacao": "report",          # FASE 58: ZIP da exportação
    "tasks.expirar_exportacoes": "manutencao",
    "tasks.enviar_resumos_diarios": "notification",   # FASE 19: resumo diário
    # Atmos
    "atmos.atendimento.processar_mensagem": "ai",
    "atmos.atendimento.indexar_conhecimento": "ai",
    "atmos.atendimento.varrer": "manutencao",
    "atmos.pessoas.varrer_vencimentos": "notification",
    "atmos.plataforma.medir_uso": "manutencao",
    "atmos.comercial.importar_base_receita": "report",
}

# Erro que pode sumir sozinho: storage/rede (OSError cobre socket e disco) e
# banco momentaneamente indisponível.
TRANSITORIOS = (OSError, OperationalError, InterfaceError)


class TarefaIndoc(Task):
    autoretry_for = TRANSITORIOS
    retry_backoff = True
    retry_backoff_max = 600
    retry_jitter = True
    max_retries = config.TAREFA_MAX_TENTATIVAS
    acks_late = True


def fila_de(nome: str) -> str:
    return ROTAS.get(nome, FILA_PADRAO)


def configurar(app) -> None:
    limite = config.TAREFA_LIMITE_SEGUNDOS
    app.conf.update(
        task_queues=[Queue(f) for f in FILAS],
        task_default_queue=FILA_PADRAO,
        task_routes={nome: {"queue": fila} for nome, fila in ROTAS.items()},
        task_acks_late=True,
        # Worker morto (OOM, kill) devolve a mensagem em vez de perdê-la.
        task_reject_on_worker_lost=True,
        task_soft_time_limit=limite,
        task_time_limit=limite + 60,
        # Maior que o limite das tarefas: senão o Redis reentrega a mensagem
        # enquanto ela ainda está rodando.
        broker_transport_options={"visibility_timeout": limite + 300},
        # Recicla o processo de tempos em tempos (vazamento de memória de
        # biblioteca de PDF/imagem não acumula para sempre).
        worker_max_tasks_per_child=config.WORKER_MAX_TAREFAS_POR_PROCESSO,
        result_expires=24 * 3600,
    )
