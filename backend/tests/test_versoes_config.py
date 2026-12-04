"""Versionamento de configuração (FASE 82).

Guarda: toda alteração de configuração vira versão no mesmo commit, sem que
o router precise lembrar; mover nó não é versão; diff e restauração são
fiéis; restaurar nunca apaga o que o histórico referencia; e o histórico do
workflow aponta para a versão do fluxo sob a qual a transição aconteceu.
"""
from indoc.audit.models import AuditLog
from indoc.configversions import service
from indoc.configversions.models import ConfigVersao
from indoc.flags import service as flags
from indoc.taxonomy.models import TaxonomyItem
from indoc.workflow.models import Atividade, HistoricoWorkflow


def versoes(client, h, escopo, chave):
    r = client.get("/config-versoes", params={"escopo": escopo, "chave": chave}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_editar_fluxo_gera_versoes_no_commit(client, admin, h_admin, fluxo_inicial):
    vs = versoes(client, h_admin, "fluxo", fluxo_inicial["fluxo_id"])
    # criar fluxo, 2 atividades, 2 transições = 5 commits, 5 versões
    assert [v["numero"] for v in vs] == [5, 4, 3, 2, 1]
    assert all(v["origem"] == "edicao" and v["autor"] == admin.username for v in vs)
    assert vs[0]["rotulo"] == "0 — Padrão"

    detalhe = client.get(f"/config-versoes/{vs[0]['id']}", headers=h_admin).json()
    tabelas = detalhe["conteudo"]["tabelas"]
    assert {a["nome"] for a in tabelas["atividades"]} == {"Elaboração", "Aprovação"}
    assert len(tabelas["config_transicoes"]) == 2


def test_mover_no_no_editor_nao_e_versao(client, h_admin, fluxo_inicial):
    antes = len(versoes(client, h_admin, "fluxo", fluxo_inicial["fluxo_id"]))
    r = client.put(f"/workflow/fluxos/{fluxo_inicial['fluxo_id']}/layout", headers=h_admin,
                   json={"posicoes": [{"id": fluxo_inicial["elaboracao_id"], "x": 10, "y": 20}]})
    assert r.status_code == 200
    assert len(versoes(client, h_admin, "fluxo", fluxo_inicial["fluxo_id"])) == antes


def test_diff_mostra_o_que_mudou(client, h_admin, fluxo_inicial):
    client.put(f"/workflow/atividades/{fluxo_inicial['aprovacao_id']}", headers=h_admin,
               json={"nome": "Aprovação técnica", "prazo_horas": 48})
    ultima = versoes(client, h_admin, "fluxo", fluxo_inicial["fluxo_id"])[0]
    d = client.get(f"/config-versoes/{ultima['id']}/diff", headers=h_admin).json()
    assert d["de"]["numero"] == ultima["numero"] - 1
    [mud] = d["mudancas"]
    assert mud["tabela"] == "atividades"
    [alt] = mud["alteradas"]
    assert alt["campos"]["nome"] == {"antes": "Aprovação", "depois": "Aprovação técnica"}
    assert alt["campos"]["prazo_horas"] == {"antes": None, "depois": 48}


def test_restaurar_volta_o_fluxo_e_cria_versao_nova(client, db, h_admin, fluxo_inicial):
    fid = fluxo_inicial["fluxo_id"]
    v5 = versoes(client, h_admin, "fluxo", fid)[0]
    client.put(f"/workflow/atividades/{fluxo_inicial['aprovacao_id']}", headers=h_admin,
               json={"nome": "Aprovação técnica"})
    extra = client.post("/workflow/atividades", headers=h_admin,
                        json={"nome": "Extra", "fluxo_id": fid, "ordem": 3}).json()
    client.post("/workflow/transicoes", headers=h_admin, json={
        "atividade_origem_id": fluxo_inicial["aprovacao_id"], "acao": "aprovado",
        "atividade_destino_id": extra["id"], "gera_nova_revisao": False})

    previa = client.get(f"/config-versoes/{v5['id']}/previa", headers=h_admin).json()
    assert {m["tabela"] for m in previa["mudancas"]} == {"atividades", "config_transicoes"}

    r = client.post(f"/config-versoes/{v5['id']}/restaurar", headers=h_admin)
    assert r.status_code == 200, r.text
    nova = r.json()["nova"]
    assert nova["origem"] == "restauracao" and nova["restaurada_de_numero"] == v5["numero"]

    db.expire_all()
    nomes = {a.nome for a in db.query(Atividade).filter(Atividade.fluxo_id == fid)}
    assert nomes == {"Elaboração", "Aprovação"}
    # O conteúdo da versão nova é o da restaurada (o mesmo hash).
    assert db.get(ConfigVersao, nova["id"]).hash == db.get(ConfigVersao, v5["id"]).hash
    log = db.query(AuditLog).filter(AuditLog.entity_type == "config_versao").one()
    assert log.action == "configuracao" and '"versao_restaurada": 5' in log.after_json

    # Restaurar de novo a mesma versão não muda nada nem cria versão.
    r2 = client.post(f"/config-versoes/{v5['id']}/restaurar", headers=h_admin)
    assert r2.status_code == 200 and r2.json()["nova"] is None


def test_restaurar_nao_apaga_atividade_em_uso(client, db, h_admin, documento, fluxo_inicial):
    fid = fluxo_inicial["fluxo_id"]
    antiga = versoes(client, h_admin, "fluxo", fid)[0]
    extra = client.post("/workflow/atividades", headers=h_admin,
                        json={"nome": "Extra", "fluxo_id": fid, "ordem": 3}).json()
    from indoc.documents.models import Documento

    doc = db.get(Documento, documento["id"])
    doc.atividade_atual_id = extra["id"]
    db.commit()

    r = client.post(f"/config-versoes/{antiga['id']}/restaurar", headers=h_admin)
    assert r.status_code == 409
    assert "Extra" in r.json()["detail"]
    db.expire_all()
    assert db.get(Atividade, extra["id"]) is not None


def test_historico_aponta_para_a_versao_do_fluxo(client, db, h_admin, h_comum, documento,
                                                  fluxo_inicial):
    r = client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum,
                    json={"acao": "aprovado"})
    assert r.status_code == 200, r.text
    vigente = versoes(client, h_admin, "fluxo", fluxo_inicial["fluxo_id"])[0]
    hist = (db.query(HistoricoWorkflow).filter(HistoricoWorkflow.documento_id == documento["id"])
            .order_by(HistoricoWorkflow.id.desc()).first())
    assert hist.versao_config_id == vigente["id"]

    # Editar o fluxo depois não reescreve o histórico: continua na versão antiga.
    client.put(f"/workflow/atividades/{fluxo_inicial['aprovacao_id']}", headers=h_admin,
               json={"nome": "Aprovação final"})
    db.expire_all()
    assert db.get(HistoricoWorkflow, hist.id).versao_config_id == vigente["id"]


def test_fluxo_sem_versao_ganha_captura_no_primeiro_uso(client, db, h_comum, documento,
                                                       fluxo_inicial):
    db.query(HistoricoWorkflow).update({HistoricoWorkflow.versao_config_id: None})
    db.query(ConfigVersao).delete()
    db.commit()
    client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum, json={"acao": "aprovado"})
    [v] = db.query(ConfigVersao).filter(ConfigVersao.escopo == "fluxo").all()
    assert v.origem == "captura" and v.numero == 1
    assert db.query(HistoricoWorkflow).filter(HistoricoWorkflow.versao_config_id == v.id).count() == 1


def test_taxonomia_item_novo_e_desativado_na_restauracao(client, db, h_admin):
    tax = next(t for t in client.get("/taxonomias", headers=h_admin).json()
               if t["slug"] == "disciplina")
    service.capturar(db, "taxonomia", tax["id"])
    db.commit()
    base = versoes(client, h_admin, "taxonomia", tax["id"])[0]
    novo = client.post("/taxonomias/disciplina/itens", headers=h_admin,
                       json={"codigo": "XYZ", "nome": "Nova disciplina"}).json()
    r = client.post(f"/config-versoes/{base['id']}/restaurar", headers=h_admin)
    assert r.status_code == 200, r.text
    db.expire_all()
    item = db.get(TaxonomyItem, novo["id"])
    assert item is not None and item.ativo is False   # desativado, nunca apagado


def test_matriz_de_distribuicao_por_projeto(client, h_admin, comum, hierarquia):
    pid = hierarquia["projeto_id"]
    r = client.post("/distribuicao/regras", headers=h_admin, json={
        "projeto_id": pid, "destinatario_tipo": "usuario", "destinatario_id": comum.id})
    assert r.status_code == 201, r.text
    [v1] = versoes(client, h_admin, "distribuicao", pid)
    assert v1["rotulo"] == "Ponte"
    assert versoes(client, h_admin, "distribuicao", 0) == []   # a global não mudou

    client.delete(f"/distribuicao/regras/{r.json()['id']}", headers=h_admin)
    v2 = versoes(client, h_admin, "distribuicao", pid)[0]
    restaurado = client.post(f"/config-versoes/{v1['id']}/restaurar", headers=h_admin)
    assert restaurado.status_code == 200, restaurado.text
    regras = client.get("/distribuicao/regras", params={"projeto_id": pid}, headers=h_admin).json()
    assert v2["numero"] == 2
    assert len(regras["regras"] if isinstance(regras, dict) else regras) == 1


def test_restaurar_flags_invalida_o_cache(client, db, h_admin):
    client.put("/flags/ia", json={"habilitada": False}, headers=h_admin)
    [v1] = versoes(client, h_admin, "flags", 0)
    client.put("/flags/ia", json={"habilitada": True}, headers=h_admin)
    assert flags.ativa(db, "ia") is True
    assert client.post(f"/config-versoes/{v1['id']}/restaurar", headers=h_admin).status_code == 200
    db.expire_all()
    assert flags.ativa(db, "ia") is False


def test_versao_de_exclusao_nao_se_restaura_mas_a_anterior_recria(client, db, h_admin):
    f = client.post("/workflow/fluxos", json={"nome": "Temporário"}, headers=h_admin).json()
    a = client.post("/workflow/atividades", headers=h_admin,
                    json={"nome": "Única", "fluxo_id": f["id"], "ordem": 1}).json()
    antes = versoes(client, h_admin, "fluxo", f["id"])[0]
    assert client.delete(f"/workflow/fluxos/{f['id']}", headers=h_admin).status_code == 200
    excl = versoes(client, h_admin, "fluxo", f["id"])[0]
    assert excl["rotulo"].endswith("(excluído)")
    assert client.post(f"/config-versoes/{excl['id']}/restaurar", headers=h_admin).status_code == 409

    r = client.post(f"/config-versoes/{antes['id']}/restaurar", headers=h_admin)
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(Atividade, a["id"]).nome == "Única"   # mesmo id de antes


def test_capturar_e_idempotente_e_so_admin(client, db, h_admin, h_comum, hierarquia):
    assert client.post("/config-versoes/capturar", json={}, headers=h_comum).status_code == 403
    assert client.get("/config-versoes/escopos", headers=h_comum).status_code == 403
    # Simula a instalação anterior à FASE 82: configuração existe, versão não.
    db.query(ConfigVersao).delete()
    db.commit()
    primeira = client.post("/config-versoes/capturar", json={}, headers=h_admin).json()["criadas"]
    assert primeira > 0
    assert client.post("/config-versoes/capturar", json={}, headers=h_admin).json()["criadas"] == 0
    ents = client.get("/config-versoes/entidades", params={"escopo": "taxonomia"}, headers=h_admin).json()
    assert ents and all(e["versoes"] >= 1 for e in ents)
