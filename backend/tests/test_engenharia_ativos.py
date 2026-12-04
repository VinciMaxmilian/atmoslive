"""FASE 51 — tags de equipamento / ativos: cadastro, hierarquia, vínculos e ACL."""
import pytest
from conftest import auth, criar_usuario, enviar_documento, token_de
from test_engenharia_relacoes import conceder_projeto, negar

import models


@pytest.fixture
def projeto(hierarquia):
    return hierarquia["projeto_id"]


def criar_ativo(client, h, projeto_id, tag, **extra):
    return client.post("/engenharia/ativos", headers=h,
                       json={"projeto_id": projeto_id, "tag": tag, **extra})


def test_catalogo(client, h_comum):
    c = client.get("/engenharia/ativos/catalogo", headers=h_comum).json()
    assert {p["valor"] for p in c["papeis"]} >= {"datasheet", "desenho", "manual", "relatorio"}
    assert [s["valor"] for s in c["status"]][0] == "projetado"


def test_cadastro_normaliza_tag_e_impede_duplicata(client, db, h_admin, projeto):
    r = criar_ativo(client, h_admin, projeto, "  p-101  a ", descricao="Bomba de recalque",
                    classe="bomba", atributos={"vazao_m3h": 120})
    assert r.status_code == 201, r.text
    a = r.json()
    assert a["tag"] == "P-101 A" and a["status"] == "projetado"
    assert a["atributos"] == {"vazao_m3h": 120} and a["caminho"] == ["P-101 A"]
    assert criar_ativo(client, h_admin, projeto, "P-101 A").status_code == 409
    assert criar_ativo(client, h_admin, projeto, "P#101").status_code == 400
    assert criar_ativo(client, h_admin, projeto, "X-1", status="quebrado").status_code == 400
    assert db.query(models.AuditLog).filter(models.AuditLog.entity_type == "ativo",
                                            models.AuditLog.action == "criacao").count() == 1


def test_hierarquia_e_ciclo(client, h_admin, projeto):
    u = criar_ativo(client, h_admin, projeto, "U-100").json()
    s = criar_ativo(client, h_admin, projeto, "SIS-01", pai_id=u["id"]).json()
    p = criar_ativo(client, h_admin, projeto, "P-101", pai_id=s["id"]).json()
    assert p["caminho"] == ["U-100", "SIS-01", "P-101"]
    # U-100 abaixo de P-101 seria um ciclo.
    r = client.put(f"/engenharia/ativos/{u['id']}", headers=h_admin, json={"pai_id": p["id"]})
    assert r.status_code == 400 and "circular" in r.json()["detail"].lower()
    det = client.get(f"/engenharia/ativos/{u['id']}", headers=h_admin).json()
    assert [f["tag"] for f in det["filhos"]] == ["SIS-01"]


def test_ciclo_de_vida_e_arquivamento(client, h_admin, projeto):
    a = criar_ativo(client, h_admin, projeto, "P-101").json()
    r = client.put(f"/engenharia/ativos/{a['id']}", headers=h_admin,
                   json={"status": "em_operacao", "fabricante": "KSB", "numero_serie": "123"})
    assert r.status_code == 200 and r.json()["status"] == "em_operacao"
    assert client.delete(f"/engenharia/ativos/{a['id']}", headers=h_admin).json()["ativo"] is False
    assert client.get("/engenharia/ativos", headers=h_admin).json() == []
    todos = client.get("/engenharia/ativos?incluir_arquivados=true", headers=h_admin).json()
    assert [x["tag"] for x in todos] == ["P-101"]


def test_vinculo_documento_ativo_por_papel(client, db, h_admin, hierarquia, fluxo_inicial,
                                          projeto):
    a = criar_ativo(client, h_admin, projeto, "P-101").json()
    ds = enviar_documento(client, h_admin, hierarquia, nome="Folha de dados P-101")
    man = enviar_documento(client, h_admin, hierarquia, nome="Manual P-101")
    for doc, papel in ((ds, "datasheet"), (man, "manual")):
        r = client.post(f"/engenharia/documentos/{doc['id']}/ativos", headers=h_admin,
                        json={"ativo_id": a["id"], "papel": papel})
        assert r.status_code == 201, r.text
    # Mesmo documento com o mesmo papel: duplicata. Outro papel: permitido.
    assert client.post(f"/engenharia/documentos/{ds['id']}/ativos", headers=h_admin,
                       json={"ativo_id": a["id"], "papel": "datasheet"}).status_code == 409
    assert client.post(f"/engenharia/documentos/{ds['id']}/ativos", headers=h_admin,
                       json={"ativo_id": a["id"], "papel": "bobagem"}).status_code == 400

    det = client.get(f"/engenharia/ativos/{a['id']}", headers=h_admin).json()
    assert det["total_documentos"] == 2
    assert {g["papel"]: [i["documento"]["id"] for i in g["itens"]] for g in det["documentos"]} \
        == {"datasheet": [ds["id"]], "manual": [man["id"]]}
    lista = client.get("/engenharia/ativos", headers=h_admin).json()
    assert lista[0]["total_documentos"] == 2

    do_doc = client.get(f"/engenharia/documentos/{ds['id']}/ativos", headers=h_admin).json()
    assert [(v["ativo"]["tag"], v["papel"]) for v in do_doc] == [("P-101", "datasheet")]

    vinculo = do_doc[0]["id"]
    assert client.delete(f"/engenharia/vinculos-ativo/{vinculo}", headers=h_admin).status_code == 200
    assert client.get(f"/engenharia/documentos/{ds['id']}/ativos", headers=h_admin).json() == []
    assert db.query(models.AuditLog).filter(
        models.AuditLog.entity_type == "documento_ativo").count() == 3


def test_acl_do_ativo(client, db, h_admin, hierarquia, fluxo_inicial, projeto):
    a = criar_ativo(client, h_admin, projeto, "P-101").json()
    visivel = enviar_documento(client, h_admin, hierarquia, nome="Desenho P-101")
    oculto = enviar_documento(client, h_admin, hierarquia, nome="Relatório confidencial")
    for doc in (visivel, oculto):
        client.post(f"/engenharia/documentos/{doc['id']}/ativos", headers=h_admin,
                    json={"ativo_id": a["id"], "papel": "desenho"})

    u = criar_usuario(db, "operador")
    negar(db, u, oculto["id"])
    h = auth(token_de(client, "operador"))
    # Lê o projeto: vê o ativo, mas só a parte do acervo que lê.
    det = client.get(f"/engenharia/ativos/{a['id']}", headers=h).json()
    assert det["total_documentos"] == 1
    assert [i["documento"]["id"] for g in det["documentos"] for i in g["itens"]] == [visivel["id"]]
    # Escrever exige manage_metadata (no projeto para o ativo, no documento para o vínculo).
    assert criar_ativo(client, h, projeto, "P-102").status_code == 403
    assert client.put(f"/engenharia/ativos/{a['id']}", headers=h,
                      json={"status": "instalado"}).status_code == 403
    assert client.post(f"/engenharia/documentos/{visivel['id']}/ativos", headers=h,
                       json={"ativo_id": a["id"], "papel": "manual"}).status_code == 403
    conceder_projeto(db, u, projeto, "manage_metadata")
    assert criar_ativo(client, h, projeto, "P-102").status_code == 201

    # Sem leitura no projeto, o ativo "não existe".
    sem = criar_usuario(db, "estranho")
    db.add(models.ACLEntry(subject_type="usuario", subject_id=sem.id, resource_type="projeto",
                           resource_id=projeto, permission="read", allow=False))
    db.commit()
    h2 = auth(token_de(client, "estranho"))
    assert client.get(f"/engenharia/ativos/{a['id']}", headers=h2).status_code == 404
    assert client.get("/engenharia/ativos", headers=h2).json() == []


def test_busca_e_filtros(client, h_admin, projeto):
    criar_ativo(client, h_admin, projeto, "P-101", descricao="Bomba de água", classe="bomba")
    criar_ativo(client, h_admin, projeto, "TK-001", descricao="Tanque", classe="vaso")
    assert [a["tag"] for a in client.get("/engenharia/ativos?q=bomba", headers=h_admin).json()] \
        == ["P-101"]
    assert [a["tag"] for a in client.get("/engenharia/ativos?classe=VASO",
                                         headers=h_admin).json()] == ["TK-001"]
