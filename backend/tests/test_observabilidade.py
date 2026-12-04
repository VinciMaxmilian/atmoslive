"""FASE 62 — health/ready, métricas Prometheus e correlação API → worker."""
import json
import logging

import pytest

import config
from celery_app import _propagar_request_id, celery_app
from indoc.core import metricas, saude
from indoc.core.logging import JsonFormatter
from indoc.core.middleware import RequestIdFilter
from indoc.core.request_context import (
    get_job_id,
    get_request_id,
    reset_request_id,
    set_request_id,
)


@celery_app.task(name="tests.contexto_da_tarefa")
def contexto_da_tarefa():
    return get_request_id(), get_job_id()


# ────────────────────────── health / ready ──────────────────────────

def test_health_e_ready(client):
    assert client.get("/health").json() == {"status": "ok"}
    r = client.get("/ready")
    assert r.status_code == 200
    c = r.json()["componentes"]
    assert c["banco"]["ok"] and c["storage"]["ok"] and c["fila"]["modo"] == "eager"
    assert c["antivirus"] == {"ok": True, "provedor": "nenhum", "critico": False}
    assert client.get("/health/workers").json()["ok"]


def test_ready_503_quando_dependencia_critica_cai(client, monkeypatch):
    def quebra():
        raise ConnectionError("banco fora")

    monkeypatch.setattr(saude, "_banco", quebra)
    r = client.get("/ready")
    assert r.status_code == 503 and r.json()["status"] == "indisponivel"
    assert "banco fora" in r.json()["componentes"]["banco"]["detalhe"]
    # Liveness não depende do banco.
    assert client.get("/health").status_code == 200


def test_fila_obrigatoria_ou_nao(client, monkeypatch):
    monkeypatch.setattr(celery_app.conf, "task_always_eager", False)
    monkeypatch.setattr(config, "REDIS_URL", "redis://127.0.0.1:1/0")  # ninguém escuta
    r = client.get("/ready")
    assert r.status_code == 503 and not r.json()["componentes"]["fila"]["ok"]
    monkeypatch.setattr(config, "READY_EXIGE_FILA", False)
    r = client.get("/ready")
    assert r.status_code == 200 and r.json()["componentes"]["fila"]["critico"] is False


# ────────────────────────── métricas ──────────────────────────

def test_metricas_http_por_molde_de_rota_e_negocio(client, documento, h_comum):
    metricas.zerar()
    client.get(f"/documentos/{documento['id']}", headers=h_comum)
    client.get(f"/documentos/{documento['id']}", headers=h_comum)
    client.get("/rota-que-nao-existe")

    corpo = client.get("/metrics").text
    assert ('indoc_http_requisicoes_total{metodo="GET",rota="/documentos/{doc_id}",'
            'status="200"} 2') in corpo
    assert 'rota="<sem_rota>",status="404"' in corpo
    assert f"/documentos/{documento['id']}\"" not in corpo  # nunca a URL concreta
    assert ('indoc_http_duracao_segundos_count{metodo="GET",rota="/documentos/{doc_id}"} 2'
            in corpo)
    assert 'le="+Inf"' in corpo and "# TYPE indoc_http_duracao_segundos histogram" in corpo
    assert 'indoc_upload_jobs{status="concluido"} 1' in corpo
    assert 'indoc_arquivos_antivirus{status="nao_verificado"} 1' in corpo
    assert 'indoc_info{versao="1.0.0"} 1' in corpo


def test_metricas_com_token(client, monkeypatch):
    monkeypatch.setattr(config, "METRICAS_TOKEN", "segredo-prometheus")
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Bearer errado"}).status_code == 401
    r = client.get("/metrics", headers={"Authorization": "Bearer segredo-prometheus"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")


def test_exportacao_escapa_rotulos():
    metricas.zerar()
    metricas.contar("x_total", "teste", rota='a"b\\c\nd')
    assert 'x_total{rota="a\\"b\\\\c\\nd"} 1' in metricas.exportar()


# ────────────────────────── correlação ──────────────────────────

def test_tarefa_tem_job_id_e_herda_request_id():
    r = contexto_da_tarefa.apply()
    rid, job = r.result
    assert job == r.id and rid == "-"
    # Fora da tarefa o contexto volta ao normal.
    assert get_job_id() == "-"

    r = contexto_da_tarefa.apply(headers={"indoc_request_id": "req-da-api-123"})
    assert r.result == ["req-da-api-123", r.id] or r.result == ("req-da-api-123", r.id)
    assert get_request_id() == "-"


def test_request_id_vai_no_header_da_mensagem():
    headers = {}
    _propagar_request_id(headers=headers)
    assert headers == {}  # sem requisição, nada a propagar
    token = set_request_id("abc123")
    try:
        _propagar_request_id(headers=headers)
    finally:
        reset_request_id(token)
    assert headers == {"indoc_request_id": "abc123"}


@pytest.mark.parametrize("job,esperado", [("-", "rid1"), ("t-9", "rid1 job=t-9")])
def test_log_mostra_job_no_worker(job, esperado):
    rec = logging.LogRecord("x", logging.INFO, "", 0, "oi", None, None)
    rec.request_id, rec.job_id = "rid1", job
    RequestIdFilter().filter(rec)
    assert rec.contexto == esperado
    assert json.loads(JsonFormatter().format(rec))["job_id"] == job
