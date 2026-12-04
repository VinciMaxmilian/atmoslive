"""FASE 50 — relacionamento entre documentos: tipos, regras, ACL e grafo.

Os auxiliares do topo (`docs`, `negar`, `conceder_projeto`) são reaproveitados
pelos outros testes da engenharia (FASES 51–53).
"""
import pytest
from conftest import auth, criar_usuario, enviar_documento, token_de

import models
from indoc.permissions.models import ACLEntry


def negar(db, user, doc_id, permission="read"):
    db.add(ACLEntry(subject_type="usuario", subject_id=user.id, resource_type="documento",
                    resource_id=doc_id, permission=permission, allow=False))
    db.commit()


def conceder_projeto(db, user, projeto_id, *permissions):
    for p in permissions:
        db.add(ACLEntry(subject_type="usuario", subject_id=user.id, resource_type="projeto",
                        resource_id=projeto_id, permission=p, allow=True))
    db.commit()


@pytest.fixture
def docs(client, h_admin, hierarquia, fluxo_inicial):
    """Quatro documentos do mesmo projeto: {"A": {...}, "B": ..., "C": ..., "D": ...}."""
    return {n: enviar_documento(client, h_admin, hierarquia, nome=f"Documento {n}")
            for n in "ABCD"}


def relacionar(client, h, origem, destino, tipo, **extra):
    return client.post(f"/engenharia/documentos/{origem['id']}/relacoes", headers=h,
                       json={"destino_id": destino["id"], "tipo": tipo, **extra})


def test_catalogo_de_tipos(client, h_comum):
    tipos = {t["tipo"]: t for t in client.get("/engenharia/relacoes/tipos", headers=h_comum).json()}
    assert set(tipos) == {"substitui", "complementa", "referencia", "depende_de",
                          "relacionado", "as_built_de"}
    assert tipos["substitui"]["derivada"] is True
    assert tipos["relacionado"]["simetrica"] is True


def test_cria_e_lista_dos_dois_lados(client, h_admin, docs):
    a, b = docs["A"], docs["B"]
    r = relacionar(client, h_admin, a, b, "depende_de", observacao="cálculo de carga")
    assert r.status_code == 201, r.text
    assert r.json()["derivada"] is False

    de_a = client.get(f"/engenharia/documentos/{a['id']}/relacoes", headers=h_admin).json()
    assert len(de_a) == 1
    assert de_a[0]["direcao"] == "saida" and de_a[0]["rotulo"] == "depende de"
    assert de_a[0]["documento"]["codigo"] == b["codigo"]
    assert de_a[0]["observacao"] == "cálculo de carga"

    de_b = client.get(f"/engenharia/documentos/{b['id']}/relacoes", headers=h_admin).json()
    assert de_b[0]["direcao"] == "entrada" and de_b[0]["rotulo"] == "é dependência de"


def test_regras_de_validacao(client, h_admin, docs):
    a, b, c = docs["A"], docs["B"], docs["C"]
    assert relacionar(client, h_admin, a, a, "referencia").status_code == 400
    assert relacionar(client, h_admin, a, b, "inventado").status_code == 400
    assert relacionar(client, h_admin, a, b, "referencia").status_code == 201
    # Duplicada.
    assert relacionar(client, h_admin, a, b, "referencia").status_code == 400
    # Simétrica: B relacionado A já existe se A relacionado B.
    assert relacionar(client, h_admin, a, b, "relacionado").status_code == 201
    r = relacionar(client, h_admin, b, a, "relacionado")
    assert r.status_code == 400 and "inversa" in r.json()["detail"]
    # Dependência circular, também indireta: A→B→C e C→A fecharia o ciclo.
    assert relacionar(client, h_admin, a, b, "depende_de").status_code == 201
    assert relacionar(client, h_admin, b, c, "depende_de").status_code == 201
    r = relacionar(client, h_admin, c, a, "depende_de")
    assert r.status_code == 400 and "circular" in r.json()["detail"].lower()
    # Destino inexistente.
    r = client.post(f"/engenharia/documentos/{a['id']}/relacoes", headers=h_admin,
                    json={"destino_id": 99999, "tipo": "referencia"})
    assert r.status_code == 404


def test_substitui_passa_pelo_ciclo_documental(client, db, h_admin, docs):
    """`substitui` não é linha nova: é o `substituido_por_id` da FASE 38."""
    novo, velho = docs["A"], docs["B"]
    r = relacionar(client, h_admin, novo, velho, "substitui", observacao="revisão geral")
    assert r.status_code == 201, r.text
    assert r.json()["derivada"] is True and r.json()["id"] is None

    ciclo = client.get(f"/documentos/{velho['id']}/ciclo", headers=h_admin).json()
    assert ciclo["status_documental"] == "SUB"
    assert ciclo["substituido_por"]["id"] == novo["id"]
    assert db.query(models.DocumentRelation).count() == 0

    de_novo = client.get(f"/engenharia/documentos/{novo['id']}/relacoes", headers=h_admin).json()
    assert [(x["tipo"], x["rotulo"], x["derivada"]) for x in de_novo] == \
        [("substitui", "substitui", True)]
    de_velho = client.get(f"/engenharia/documentos/{velho['id']}/relacoes", headers=h_admin).json()
    assert de_velho[0]["rotulo"] == "substituído por"

    # Auditado como mudança de ciclo, na trilha do documento substituído.
    log = db.query(models.AuditLog).filter(models.AuditLog.document_id == velho["id"],
                                           models.AuditLog.action == "alteracao_metadata").all()
    assert any("relacao_substitui" in (x.metadata_json or "") for x in log)

    # A regra do ciclo vale: substituição circular é recusada.
    r = relacionar(client, h_admin, velho, novo, "substitui")
    assert r.status_code == 400


def test_escrita_exige_manage_metadata(client, db, h_comum, comum, docs):
    a, b = docs["A"], docs["B"]
    assert relacionar(client, h_comum, a, b, "referencia").status_code == 403
    conceder_projeto(db, comum, a["projeto_id"], "manage_metadata")
    assert relacionar(client, h_comum, a, b, "referencia").status_code == 201


def test_remover_relacao(client, db, h_admin, docs):
    r = relacionar(client, h_admin, docs["A"], docs["B"], "complementa").json()
    assert client.delete(f"/engenharia/relacoes/{r['id']}", headers=h_admin).status_code == 200
    assert client.get(f"/engenharia/documentos/{docs['A']['id']}/relacoes",
                      headers=h_admin).json() == []
    assert db.query(models.AuditLog).filter(
        models.AuditLog.entity_type == "documento_relacao",
        models.AuditLog.action == "exclusao").count() == 1
    assert client.delete(f"/engenharia/relacoes/{r['id']}", headers=h_admin).status_code == 404


def test_relacao_nao_revela_documento_ilegivel(client, db, h_admin, docs):
    a, b = docs["A"], docs["B"]
    relacionar(client, h_admin, a, b, "referencia")
    u = criar_usuario(db, "leitor")
    negar(db, u, b["id"])
    h = auth(token_de(client, "leitor"))
    assert client.get(f"/engenharia/documentos/{a['id']}/relacoes", headers=h).json() == []
    # E não se cria relação apontando para o que não se vê: 404, não 403.
    conceder_projeto(db, u, a["projeto_id"], "manage_metadata")
    assert relacionar(client, h, a, b, "complementa").status_code == 404


def test_grafo_por_profundidade(client, h_admin, docs):
    a, b, c, d = docs["A"], docs["B"], docs["C"], docs["D"]
    relacionar(client, h_admin, a, b, "depende_de")
    relacionar(client, h_admin, b, c, "referencia")
    relacionar(client, h_admin, c, d, "complementa")

    g1 = client.get(f"/engenharia/documentos/{a['id']}/grafo?profundidade=1",
                    headers=h_admin).json()
    assert {n["id"] for n in g1["nos"]} == {a["id"], b["id"]}
    assert [n for n in g1["nos"] if n["raiz"]][0]["id"] == a["id"]

    g2 = client.get(f"/engenharia/documentos/{a['id']}/grafo?profundidade=2",
                    headers=h_admin).json()
    assert {n["id"] for n in g2["nos"]} == {a["id"], b["id"], c["id"]}
    assert {(e["origem"], e["destino"], e["tipo"]) for e in g2["arestas"]} == {
        (a["id"], b["id"], "depende_de"), (b["id"], c["id"], "referencia")}

    # Filtro por tipo.
    gf = client.get(f"/engenharia/documentos/{a['id']}/grafo?profundidade=3&tipos=depende_de",
                    headers=h_admin).json()
    assert {n["id"] for n in gf["nos"]} == {a["id"], b["id"]}
    assert client.get(f"/engenharia/documentos/{a['id']}/grafo?tipos=xyz",
                      headers=h_admin).status_code == 400


def test_grafo_nao_atravessa_no_ilegivel(client, db, h_admin, docs):
    """A → (oculto) → C: mostrar C revelaria que há algo entre os dois."""
    a, b, c = docs["A"], docs["B"], docs["C"]
    relacionar(client, h_admin, a, b, "depende_de")
    relacionar(client, h_admin, b, c, "depende_de")
    u = criar_usuario(db, "parcial")
    negar(db, u, b["id"])
    h = auth(token_de(client, "parcial"))
    g = client.get(f"/engenharia/documentos/{a['id']}/grafo?profundidade=3", headers=h).json()
    assert {n["id"] for n in g["nos"]} == {a["id"]}
    assert g["arestas"] == []
    # Sem leitura na raiz, nem o grafo.
    assert client.get(f"/engenharia/documentos/{b['id']}/grafo", headers=h).status_code == 403


def test_documento_na_lixeira_some_das_relacoes(client, h_admin, docs):
    a, b = docs["A"], docs["B"]
    relacionar(client, h_admin, a, b, "referencia")
    r = client.delete(f"/documentos/{b['id']}", headers=h_admin, params={"motivo": "duplicado"})
    assert r.status_code == 200, r.text
    assert client.get(f"/engenharia/documentos/{a['id']}/relacoes", headers=h_admin).json() == []
    g = client.get(f"/engenharia/documentos/{a['id']}/grafo", headers=h_admin).json()
    assert {n["id"] for n in g["nos"]} == {a["id"]}
