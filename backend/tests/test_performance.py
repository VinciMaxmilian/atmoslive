"""FASE 63 — consultas por requisição não crescem com o volume (sem N+1),
volume simulado e cache seletivo."""
import time
from contextlib import contextmanager

import pytest
from sqlalchemy import event, inspect

import config
from indoc.core import cache
from indoc.core.database import engine
from indoc.documents.models import Documento


@contextmanager
def contar_consultas():
    """Conta os comandos SQL que chegam ao banco dentro do bloco."""
    contagem = {"n": 0}

    def _antes(*_args, **_kw):
        contagem["n"] += 1

    event.listen(engine, "before_cursor_execute", _antes)
    try:
        yield contagem
    finally:
        event.remove(engine, "before_cursor_execute", _antes)


def clonar_documentos(db, doc_id: int, n: int) -> None:
    """Volume simulado: `n` cópias de um documento real, sem passar pelo upload."""
    base = db.get(Documento, doc_id)
    colunas = {a.key: getattr(base, a.key) for a in inspect(Documento).mapper.column_attrs
               if a.key != "id"}
    db.bulk_insert_mappings(Documento, [
        {**colunas, "nome": f"{base.nome} {i}", "codigo": f"{base.codigo}-V{i:05d}"}
        for i in range(n)])
    db.commit()


# Listagens que mais rodam. Cada uma precisa custar o mesmo número de
# consultas com 1 documento ou com 30 — senão há N+1 escondido.
ROTAS = ["/documentos?limit=100", "/ld?limit=100", "/tarefas?categoria=meus_documentos",
         "/tarefas/contagens", "/busca?q=Memorial", "/notificacoes", "/grds",
         "/dashboards/operacional", "/dashboards/engenharia", "/lixeira/documentos",
         "/planejamento", "/copias-controladas/desatualizadas",
         # FASES 57/58
         "/importacoes", "/exportacoes"]


@pytest.mark.parametrize("quem", ["h_comum", "h_admin"])
@pytest.mark.parametrize("rota", ROTAS)
def test_listagem_sem_n_mais_1(rota, quem, client, db, documento, request):
    h = request.getfixturevalue(quem)
    with contar_consultas() as antes:
        assert client.get(rota, headers=h).status_code == 200
    clonar_documentos(db, documento["id"], 30)
    with contar_consultas() as depois:
        assert client.get(rota, headers=h).status_code == 200
    assert depois["n"] == antes["n"], f"{rota}: {antes['n']} -> {depois['n']} consultas"


def test_volume_simulado(client, db, documento, h_comum):
    """Milhares de documentos: as listagens paginadas seguem com custo fixo."""
    clonar_documentos(db, documento["id"], 3000)
    for rota in ("/documentos?limit=50", "/tarefas?categoria=meus_documentos",
                 "/busca?q=Memorial", "/tarefas/contagens"):
        inicio = time.perf_counter()
        with contar_consultas() as c:
            r = client.get(rota, headers=h_comum)
        duracao = time.perf_counter() - inicio
        assert r.status_code == 200
        assert c["n"] < 40, f"{rota}: {c['n']} consultas"
        # Folgado de propósito (máquina de CI lenta): pega regressão de ordem
        # de grandeza, não de milissegundos.
        assert duracao < 5, f"{rota}: {duracao:.2f}s"
    assert client.get("/documentos?limit=50", headers=h_comum).json()["total"] == 3001


# ────────────────────────── cache ──────────────────────────

@pytest.fixture
def cache_ligado(monkeypatch):
    monkeypatch.setattr(config, "CACHE_BACKEND", "memoria")
    cache.limpar()
    yield
    cache.limpar()


def test_cache_de_taxonomia_e_invalidacao(cache_ligado, client, h_admin, h_comum):
    t = client.post("/taxonomias", headers=h_admin,
                    json={"slug": "cache_teste", "nome": "Cache"}).json()
    client.get("/taxonomias/cache_teste/itens", headers=h_comum)
    with contar_consultas() as c:
        r = client.get("/taxonomias/cache_teste/itens", headers=h_comum)
    assert r.json() == []
    with contar_consultas() as sem_cache_auth:
        client.get("/auth/me", headers=h_comum)
    # Da segunda vez, só o custo da autenticação: nada de taxonomia no banco.
    assert c["n"] <= sem_cache_auth["n"]

    # Escrita por qualquer caminho invalida — aqui pela API.
    client.post(f"/taxonomias/{t['id']}/itens", headers=h_admin,
                json={"codigo": "X1", "nome": "Novo"})
    assert [i["codigo"] for i in client.get("/taxonomias/cache_teste/itens",
                                            headers=h_comum).json()] == ["X1"]


def test_escrita_direta_no_orm_tambem_invalida(cache_ligado, db):
    from indoc.taxonomy.models import Taxonomy

    chamadas = []

    def produtor():
        chamadas.append(1)
        return [t.slug for t in db.query(Taxonomy).all()]

    cache.obter("taxonomia", "x", produtor)
    cache.obter("taxonomia", "x", produtor)
    assert len(chamadas) == 1
    db.add(Taxonomy(slug="direto", nome="Direto"))
    db.commit()
    assert "direto" in cache.obter("taxonomia", "x", produtor)
    assert len(chamadas) == 2


def test_cache_fora_do_ar_nao_derruba(monkeypatch):
    class Quebrado:
        def geracao(self, _):
            raise ConnectionError("redis caiu")

    monkeypatch.setattr(cache, "_obter_backend", lambda: Quebrado())
    assert cache.obter("x", "y", lambda: 42) == 42
