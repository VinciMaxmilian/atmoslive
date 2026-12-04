"""FASE 53 — handover / as-built: requisitos, avaliação, pendências e entrega."""
import pytest
from conftest import auth, criar_usuario, enviar_documento, token_de
from test_engenharia_relacoes import conceder_projeto, negar

import models


def aprovar(db, doc_id):
    db.expire_all()
    doc = db.get(models.Documento, doc_id)
    doc.revisao_atual.status = "aprovada"
    db.commit()


@pytest.fixture
def cenario(client, h_admin, hierarquia, fluxo_inicial):
    """Memorial, desenho, as-built do desenho e datasheet da bomba P-101."""
    nomes = {"md": "Memorial descritivo", "de": "Desenho de tubulação",
             "ab": "Desenho de tubulação as-built", "ds": "Folha de dados P-101"}
    docs = {k: enviar_documento(client, h_admin, hierarquia, nome=v) for k, v in nomes.items()}
    ativo = client.post("/engenharia/ativos", headers=h_admin,
                        json={"projeto_id": hierarquia["projeto_id"], "tag": "P-101"}).json()
    h = client.post("/engenharia/handovers", headers=h_admin,
                    json={"projeto_id": hierarquia["projeto_id"],
                          "nome": "Entrega ao cliente"}).json()
    return {"docs": docs, "ativo": ativo, "handover": h, "projeto_id": hierarquia["projeto_id"]}


def requisito(client, h, handover_id, **dados):
    r = client.post(f"/engenharia/handovers/{handover_id}/requisitos", headers=h, json=dados)
    assert r.status_code == 201, r.text
    return r.json()


def situacao(client, h, handover_id):
    return client.get(f"/engenharia/handovers/{handover_id}", headers=h).json()["situacao"]


def test_fluxo_completo_ate_o_pacote_de_entrega(client, db, h_admin, cenario):
    d, ho = cenario["docs"], cenario["handover"]
    hid = ho["id"]
    requisito(client, h_admin, hid, descricao="Memorial final", documento_id=d["md"]["id"],
              secao="Memoriais")
    requisito(client, h_admin, hid, descricao="Datasheet da P-101",
              ativo_id=cenario["ativo"]["id"], papel="datasheet", secao="Datasheets")
    requisito(client, h_admin, hid, descricao="As-built da tubulação",
              documento_id=d["de"]["id"], exige_as_built=True, secao="As-built")

    s = situacao(client, h_admin, hid)
    assert s["requisitos_total"] == 3 and s["requisitos_atendidos"] == 0 and s["pronto"] is False
    motivos = {r["descricao"]: [m for p in r["pendencias"] for m in p["motivos"]]
               for r in s["requisitos"]}
    assert any("exige 'aprovada'" in m for m in motivos["Memorial final"])
    assert motivos["Datasheet da P-101"] == ["nenhum documento atende ao critério"]
    assert "sem as-built" in motivos["As-built da tubulação"]

    r = client.post(f"/engenharia/handovers/{hid}/concluir", headers=h_admin)
    assert r.status_code == 400 and "pendências" in r.json()["detail"]

    # Resolve: revisão final aprovada, datasheet vinculado, as-built relacionado.
    for k in ("md", "de", "ab", "ds"):
        aprovar(db, d[k]["id"])
    client.post(f"/engenharia/documentos/{d['ds']['id']}/ativos", headers=h_admin,
                json={"ativo_id": cenario["ativo"]["id"], "papel": "datasheet"})
    r = client.post(f"/engenharia/documentos/{d['ab']['id']}/relacoes", headers=h_admin,
                    json={"destino_id": d["de"]["id"], "tipo": "as_built_de"})
    assert r.status_code == 201

    # Punch list: pendência manual aberta ainda bloqueia.
    corpo = client.post(f"/engenharia/handovers/{hid}/pendencias", headers=h_admin,
                        json={"descricao": "Conferir carimbo do cliente"}).json()
    s = corpo["situacao"]
    assert s["requisitos_atendidos"] == 3 and s["pendencias_manuais_abertas"] == 1
    assert s["pronto"] is False
    pend = corpo["pendencias"][0]["id"]
    r = client.post(f"/engenharia/handovers/{hid}/pendencias/{pend}/resolver", headers=h_admin,
                    json={"resolucao": "Carimbo conferido"})
    assert r.json()["situacao"]["pronto"] is True
    # O que vai na entrega do requisito de as-built é o as-built, não o original.
    req_ab = next(x for x in r.json()["situacao"]["requisitos"]
                  if x["descricao"] == "As-built da tubulação")
    assert [e["id"] for e in req_ab["entrega"]] == [d["ab"]["id"]]

    r = client.post(f"/engenharia/handovers/{hid}/concluir", headers=h_admin)
    assert r.status_code == 200, r.text
    fim = r.json()
    assert fim["status"] == "concluido" and fim["pacote_id"]

    pacote = client.get(f"/engenharia/pacotes/{fim['pacote_id']}", headers=h_admin).json()
    assert pacote["tipo"] == "handover" and pacote["status"] == "emitido"
    assert {(i["secao"], i["documento_id"]) for i in pacote["itens"]} == {
        ("Memoriais", d["md"]["id"]), ("Datasheets", d["ds"]["id"]),
        ("As-built", d["ab"]["id"])}
    assert all(i["revisao_fixada"] for i in pacote["itens"])
    assert pacote["geracoes"][0]["status"] == "concluido"
    assert pacote["pode_editar"] is False

    # Concluído não muda mais.
    r = client.post(f"/engenharia/handovers/{hid}/requisitos", headers=h_admin,
                    json={"descricao": "Tarde demais"})
    assert r.status_code == 400
    assert client.post(f"/engenharia/handovers/{hid}/concluir", headers=h_admin).status_code == 400
    assert db.query(models.AuditLog).filter(models.AuditLog.entity_type == "handover",
                                            models.AuditLog.metadata_json.like("%concluir%")
                                            ).count() == 1


def test_requisito_por_filtro_exige_todos_conformes(client, db, h_admin, cenario):
    """Filtro sobre o projeto: todos os encontrados precisam estar conformes."""
    from indoc.taxonomy.models import Taxonomy, TaxonomyItem

    d, hid = cenario["docs"], cenario["handover"]["id"]
    item = db.query(TaxonomyItem).join(Taxonomy).filter(Taxonomy.slug == "disciplina").first()
    for k in ("de", "ab"):
        doc = db.get(models.Documento, d[k]["id"])
        doc.disciplina_id = item.id
    db.commit()
    requisito(client, h_admin, hid, descricao="Tubulação", disciplina_id=item.id,
              quantidade_minima=2)
    aprovar(db, d["de"]["id"])
    s = situacao(client, h_admin, hid)["requisitos"][0]
    assert s["encontrados"] == 2 and s["conformes"] == 1 and s["atendido"] is False
    aprovar(db, d["ab"]["id"])
    assert situacao(client, h_admin, hid)["requisitos"][0]["atendido"] is True
    # Taxonomia errada é recusada.
    r = client.post(f"/engenharia/handovers/{hid}/requisitos", headers=h_admin,
                    json={"descricao": "x", "tipo_documental_id": item.id})
    assert r.status_code == 400


def test_status_documental_conta(client, db, h_admin, cenario):
    d, hid = cenario["docs"], cenario["handover"]["id"]
    aprovar(db, d["md"]["id"])
    requisito(client, h_admin, hid, descricao="Memorial", documento_id=d["md"]["id"])
    assert situacao(client, h_admin, hid)["pronto"] is True
    client.post(f"/documentos/{d['md']['id']}/ciclo", headers=h_admin,
                json={"status": "CAN", "motivo": "cancelado"})
    s = situacao(client, h_admin, hid)
    assert s["pronto"] is False
    assert "status cancelado" in s["requisitos"][0]["pendencias"][0]["motivos"]


def test_avaliacao_nao_nomeia_documento_ilegivel(client, db, h_admin, cenario):
    d, hid = cenario["docs"], cenario["handover"]["id"]
    client.post(f"/engenharia/documentos/{d['ds']['id']}/ativos", headers=h_admin,
                json={"ativo_id": cenario["ativo"]["id"], "papel": "datasheet"})
    requisito(client, h_admin, hid, descricao="Datasheet", ativo_id=cenario["ativo"]["id"])
    u = criar_usuario(db, "cliente1")
    negar(db, u, d["ds"]["id"])
    h = auth(token_de(client, "cliente1"))
    req = situacao(client, h, hid)["requisitos"][0]
    assert {"documento": None, "motivos": ["1 documento(s) sem acesso não atendem"]} \
        in req["pendencias"]
    assert all(p["documento"] is None for p in req["pendencias"])
    assert req["documentos"] == [] and req["entrega"] == []
    assert d["ds"]["codigo"] not in str(req)


def test_permissoes_e_pendencia_do_responsavel(client, db, h_admin, cenario):
    d, hid, pid = cenario["docs"], cenario["handover"]["id"], cenario["projeto_id"]
    resp = criar_usuario(db, "responsavel")
    h_resp = auth(token_de(client, "responsavel"))
    # Sem manage_metadata: lê, não cria nem edita.
    assert client.get(f"/engenharia/handovers/{hid}", headers=h_resp).status_code == 200
    assert client.post("/engenharia/handovers", headers=h_resp,
                       json={"projeto_id": pid, "nome": "x"}).status_code == 403
    assert client.post(f"/engenharia/handovers/{hid}/requisitos", headers=h_resp,
                       json={"descricao": "x"}).status_code == 403

    corpo = client.post(f"/engenharia/handovers/{hid}/pendencias", headers=h_admin,
                        json={"descricao": "Assinar termo", "responsavel_id": resp.id,
                              "prazo": "2026-12-01"}).json()
    pend = corpo["pendencias"][0]
    assert pend["responsavel"] == "responsavel" and pend["prazo"] == "2026-12-01"
    outro = criar_usuario(db, "outro")
    h_outro = auth(token_de(client, "outro"))
    assert client.post(f"/engenharia/handovers/{hid}/pendencias/{pend['id']}/resolver",
                       headers=h_outro, json={}).status_code == 403
    # O responsável resolve a própria pendência sem precisar de manage_metadata.
    r = client.post(f"/engenharia/handovers/{hid}/pendencias/{pend['id']}/resolver",
                    headers=h_resp, json={"resolucao": "Assinado"})
    assert r.status_code == 200 and r.json()["pendencias"][0]["resolvida"] is True
    # Reabrir exige manage_metadata.
    assert client.post(f"/engenharia/handovers/{hid}/pendencias/{pend['id']}/reabrir",
                       headers=h_resp, json={}).status_code == 403
    r = client.post(f"/engenharia/handovers/{hid}/pendencias/{pend['id']}/reabrir",
                    headers=h_admin, json={"resolucao": "Assinatura ilegível"})
    assert r.json()["pendencias"][0]["resolvida"] is False

    # Concluir exige distribute e download em tudo o que será entregue.
    client.post(f"/engenharia/handovers/{hid}/pendencias/{pend['id']}/resolver",
                headers=h_admin, json={})
    aprovar(db, d["md"]["id"])
    requisito(client, h_admin, hid, descricao="Memorial", documento_id=d["md"]["id"])
    conceder_projeto(db, outro, pid, "distribute")
    negar(db, outro, d["md"]["id"], "download")
    r = client.post(f"/engenharia/handovers/{hid}/concluir", headers=h_outro)
    assert r.status_code == 403
    assert client.post(f"/engenharia/handovers/{hid}/concluir",
                       headers=h_resp).status_code == 403


def test_lista_filtrada_por_projeto(client, db, h_admin, cenario):
    assert len(client.get("/engenharia/handovers", headers=h_admin).json()) == 1
    u = criar_usuario(db, "fora")
    db.add(models.ACLEntry(subject_type="usuario", subject_id=u.id, resource_type="projeto",
                           resource_id=cenario["projeto_id"], permission="read", allow=False))
    db.commit()
    h = auth(token_de(client, "fora"))
    assert client.get("/engenharia/handovers", headers=h).json() == []
    assert client.get(f"/engenharia/handovers/{cenario['handover']['id']}",
                      headers=h).status_code == 404
