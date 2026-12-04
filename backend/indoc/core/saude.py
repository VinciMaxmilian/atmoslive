"""Saúde, prontidão e métricas (FASE 62).

- `/health`          — liveness: o processo responde. Não toca dependência
  nenhuma; reiniciar o pod porque o banco caiu não conserta o banco.
- `/ready`           — readiness: banco, storage e fila. 503 tira a instância
  do balanceador até as dependências voltarem.
- `/health/workers`  — há worker Celery vivo respondendo ao ping?
- `/metrics`         — formato de exposição do Prometheus.
"""
import os
import secrets

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import func, text

import config
from indoc.core import metricas

router = APIRouter(tags=["saude"])


@router.get("/health")
def health():
    return {"status": "ok"}


def _banco() -> dict:
    from database import SessionLocal

    with SessionLocal() as s:
        s.execute(text("SELECT 1"))
    return {"ok": True}


def _storage() -> dict:
    from indoc import storage

    st = storage.obter()
    if st.nome == "local":
        raiz = st.raiz
        if not raiz.is_dir() or not os.access(raiz, os.W_OK):
            return {"ok": False, "provedor": st.nome, "detalhe": "UPLOAD_DIR sem escrita"}
    else:
        # Consulta de uma chave qualquer: 404 é saúde; credencial/rede não.
        st.existe("__ready__")
    return {"ok": True, "provedor": st.nome}


def _fila() -> dict:
    from celery_app import celery_app

    if celery_app.conf.task_always_eager:
        return {"ok": True, "modo": "eager"}
    import redis

    redis.Redis.from_url(config.REDIS_URL, socket_connect_timeout=1, socket_timeout=1).ping()
    return {"ok": True}


def _antivirus() -> dict:
    from indoc import antivirus

    p = antivirus.provedor()
    if p is None:
        return {"ok": True, "provedor": "nenhum"}
    return {"ok": p.ping(), "provedor": p.nome}


def _checar(funcao) -> dict:
    try:
        return funcao()
    except Exception as exc:
        return {"ok": False, "detalhe": f"{type(exc).__name__}: {exc}"[:300]}


@router.get("/ready")
def ready():
    componentes = {"banco": _checar(_banco), "storage": _checar(_storage),
                   "fila": _checar(_fila), "antivirus": _checar(_antivirus)}
    # Antivírus fora não impede atender: os arquivos novos ficam retidos
    # (status erro) — a degradação aparece aqui sem derrubar a instância.
    criticos = ["banco", "storage"] + (["fila"] if config.READY_EXIGE_FILA else [])
    pronto = all(componentes[c]["ok"] for c in criticos)
    for nome, c in componentes.items():
        c["critico"] = nome in criticos
    return JSONResponse({"status": "pronto" if pronto else "indisponivel",
                         "componentes": componentes}, status_code=200 if pronto else 503)


@router.get("/health/workers")
def workers():
    from celery_app import celery_app

    if celery_app.conf.task_always_eager:
        return {"ok": True, "modo": "eager", "workers": []}
    try:
        respostas = celery_app.control.ping(timeout=1.0) or []
    except Exception as exc:
        return JSONResponse({"ok": False, "workers": [], "detalhe": str(exc)[:300]},
                            status_code=503)
    nomes = sorted(n for r in respostas for n in r)
    return JSONResponse({"ok": bool(nomes), "workers": nomes},
                        status_code=200 if nomes else 503)


def _medidores(app_versao: str) -> dict:
    """Gauges calculados na coleta: estado de negócio que o Prometheus não
    teria como contar sozinho."""
    from database import SessionLocal
    from indoc.documents.models import DocumentoArquivo, UploadJob
    from indoc.jobs import service as jobs
    from indoc.jobs.models import TarefaFalha

    m = {"indoc_info": ("Versão em execução", [({"versao": app_versao}, 1)])}
    with SessionLocal() as s:
        m["indoc_upload_jobs"] = ("Jobs de upload por status", [
            ({"status": st}, n) for st, n in
            s.query(UploadJob.status, func.count()).group_by(UploadJob.status).all()])
        m["indoc_tarefas_falhas_pendentes"] = ("Dead-letter aguardando decisão", [
            ({"tarefa": nome}, n) for nome, n in
            s.query(TarefaFalha.nome, func.count()).filter(TarefaFalha.status == "pendente")
            .group_by(TarefaFalha.nome).all()])
        m["indoc_arquivos_antivirus"] = ("Arquivos por estado do antivírus", [
            ({"status": st or "nao_verificado"}, n) for st, n in
            s.query(DocumentoArquivo.antivirus_status, func.count())
            .group_by(DocumentoArquivo.antivirus_status).all()])
    filas = jobs.tamanho_das_filas()
    if filas is not None:
        m["indoc_fila_mensagens"] = ("Mensagens aguardando por fila",
                                     [({"fila": f}, n) for f, n in filas.items()])
    return m


@router.get("/metrics", include_in_schema=False)
def metrics(request: Request):
    if config.METRICAS_TOKEN:
        recebido = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        if not secrets.compare_digest(recebido, config.METRICAS_TOKEN):
            raise HTTPException(401, "Token de métricas inválido")
    try:
        medidores = _medidores(request.app.version)
    except Exception:
        # Banco fora não pode apagar as métricas HTTP — são elas que mostram
        # o problema.
        medidores = {"indoc_metricas_negocio_ok": ("Coleta de métricas de negócio", [({}, 0)])}
    return PlainTextResponse(metricas.exportar(medidores),
                             media_type="text/plain; version=0.0.4; charset=utf-8")


__all__ = ["router"]
