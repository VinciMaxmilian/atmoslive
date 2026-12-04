"""FASE 61 — filas, retry, idempotência, dead-letter e limpeza do temporário."""
import os
import time

import pytest

import config
import tasks
from celery_app import celery_app
from database import SessionLocal
from indoc import storage
from indoc.documents.models import UploadJob
from indoc.jobs import filas
from indoc.jobs.models import TarefaFalha
from indoc.storage.local import LocalStorageProvider


def _upload(client, headers, hierarquia, nome="Doc fila"):
    r = client.post("/documentos/upload", headers=headers, data={**hierarquia, "nome": nome},
                    files=[("arquivos", ("a.pdf", b"%PDF fila", "application/pdf"))])
    assert r.status_code == 202, r.text
    return r.json()["job_id"]


def _job(job_id):
    with SessionLocal() as s:
        j = s.get(UploadJob, job_id)
        return j.status, j.documento_id, j.erro_msg


class Falhando(LocalStorageProvider):
    """Storage local que falha nas `n` primeiras gravações."""

    def __init__(self, n, erro):
        super().__init__(config.UPLOAD_DIR)
        self.n, self.erro, self.chamadas = n, erro, 0

    def gravar(self, chave, origem, mover=True):
        self.chamadas += 1
        if self.chamadas <= self.n:
            raise self.erro
        super().gravar(chave, origem, mover)


@pytest.fixture
def storage_restaurado():
    yield
    storage.definir(None)


# ────────────────────────── configuração ──────────────────────────

def test_toda_rota_aponta_para_tarefa_e_fila_existentes():
    assert set(filas.ROTAS.values()) <= set(filas.FILAS)
    for nome in filas.ROTAS:
        assert nome in celery_app.tasks, f"rota para tarefa inexistente: {nome}"
    assert celery_app.conf.task_routes["processar_upload"] == {"queue": "upload"}
    assert celery_app.conf.task_acks_late and celery_app.conf.task_reject_on_worker_lost
    assert celery_app.conf.task_time_limit > celery_app.conf.task_soft_time_limit
    assert celery_app.conf.broker_transport_options["visibility_timeout"] > \
        celery_app.conf.task_time_limit
    # Toda tarefa herda a política comum.
    assert isinstance(celery_app.tasks["tasks.varrer_prazos"], filas.TarefaIndoc)


# ────────────────────────── upload ──────────────────────────

def test_mensagem_repetida_nao_refaz_o_upload(client, h_comum, hierarquia, fluxo_inicial):
    job_id = _upload(client, h_comum, hierarquia)
    status, doc_id, _ = _job(job_id)
    assert status == "concluido"
    antes = client.get(f"/documentos/{doc_id}", headers=h_comum).json()

    # A mesma mensagem entregue de novo (acks_late + worker reiniciado).
    r = tasks.processar_upload.apply(kwargs={
        "job_id": job_id, "arquivos_tmp": [],
        "metadata": {"nome": "Doc fila", "projeto_id": hierarquia["projeto_id"]}})
    assert r.result == doc_id

    depois = client.get(f"/documentos/{doc_id}", headers=h_comum).json()
    assert depois["revisao_label"] == antes["revisao_label"]
    assert len(depois["arquivos"]) == len(antes["arquivos"])


def test_falha_transitoria_tenta_de_novo_e_conclui(
    storage_restaurado, client, h_comum, hierarquia, fluxo_inicial
):
    st = Falhando(1, OSError("storage piscou"))
    storage.definir(st)
    job_id = _upload(client, h_comum, hierarquia, nome="Doc transitorio")
    status, doc_id, _ = _job(job_id)
    assert status == "concluido" and st.chamadas == 2
    doc = client.get(f"/documentos/{doc_id}", headers=h_comum).json()
    assert [a["arquivo_nome"] for a in doc["arquivos"]] == ["a.pdf"]  # sem "a (1).pdf"
    assert not (config.UPLOAD_DIR / "tmp" / job_id).exists()
    with SessionLocal() as s:
        assert s.query(TarefaFalha).count() == 0


def test_falha_definitiva_vai_para_o_dead_letter_e_reprocessa(
    storage_restaurado, client, h_comum, h_admin, hierarquia, fluxo_inicial
):
    storage.definir(Falhando(99, ValueError("bucket recusou")))
    job_id = _upload(client, h_comum, hierarquia, nome="Doc morto")
    status, _, erro = _job(job_id)
    assert status == "erro" and "bucket recusou" in erro
    # Temporário preservado para o reprocessamento; nada órfão no acervo.
    assert (config.UPLOAD_DIR / "tmp" / job_id).is_dir()
    assert not list(config.UPLOAD_DIR.glob("*/*/*/Doc morto/**/a.pdf"))

    falhas = client.get("/filas/falhas", headers=h_admin).json()
    assert len(falhas) == 1
    f = falhas[0]
    assert f["nome"] == "processar_upload" and f["fila"] == "upload"
    assert "ValueError" in f["erro"] and f["kwargs_json"]["job_id"] == job_id
    assert client.get("/filas/falhas", headers=h_comum).status_code == 403

    # Causa corrigida: reprocessar conclui o upload com os mesmos argumentos.
    storage.definir(None)
    r = client.post(f"/filas/falhas/{f['id']}/reprocessar", headers=h_admin)
    assert r.status_code == 200 and r.json()["status"] == "reprocessada"
    assert r.json()["novo_task_id"]
    status, doc_id, _ = _job(job_id)
    assert status == "concluido" and doc_id
    assert not (config.UPLOAD_DIR / "tmp" / job_id).exists()

    # Não se reprocessa duas vezes.
    assert client.post(f"/filas/falhas/{f['id']}/reprocessar",
                       headers=h_admin).status_code == 409
    estado = client.get("/filas/estado", headers=h_admin).json()
    assert estado["falhas"] == {"reprocessada": 1}
    assert "upload" in estado["filas"]


def test_descartar_falha(storage_restaurado, client, h_comum, h_admin, hierarquia,
                         fluxo_inicial):
    storage.definir(Falhando(99, ValueError("x")))
    _upload(client, h_comum, hierarquia)
    f = client.get("/filas/falhas", headers=h_admin).json()[0]
    r = client.post(f"/filas/falhas/{f['id']}/descartar", headers=h_admin)
    assert r.json()["status"] == "descartada"
    assert client.get("/filas/falhas", headers=h_admin).json() == []


# ────────────────────────── limpeza ──────────────────────────

def test_limpeza_do_temporario_respeita_idade_e_job_em_andamento(db):
    raiz = config.UPLOAD_DIR / "tmp"
    velho = time.time() - (config.TMP_RETENCAO_HORAS + 1) * 3600

    def pasta(nome, status, idade):
        p = raiz / nome
        p.mkdir(parents=True, exist_ok=True)
        (p / "a.pdf").write_bytes(b"x")
        os.utime(p, (idade, idade))
        if status:
            db.add(UploadJob(id=nome, status=status))
        return p

    falhou = pasta("job-falhou", "erro", velho)
    rodando = pasta("job-rodando", "processando", velho)
    recente = pasta("job-recente", "erro", time.time())
    orfa = pasta("sem-job", None, velho)
    db.commit()

    assert tasks.limpar_temporarios() == 2
    assert not falhou.exists() and not orfa.exists()
    assert rodando.exists() and recente.exists()
