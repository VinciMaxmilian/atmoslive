"""FASES 39 e 40 — retenção documental e lixeira."""
from datetime import date, timedelta

import pytest
from conftest import enviar_documento

import models
from indoc.retention import service as retencao


@pytest.fixture
def doc(client, h_comum, hierarquia, fluxo_inicial):
    return enviar_documento(client, h_comum, hierarquia, nome="Relatório antigo")


def excluir(client, h, doc_id, motivo="duplicado por engano"):
    return client.delete(f"/documentos/{doc_id}", headers=h, params={"motivo": motivo})


# ────────────────────────── lixeira ──────────────────────────

def test_excluir_esconde_de_todo_lugar(client, h_admin, h_comum, doc):
    assert excluir(client, h_admin, doc["id"]).status_code == 200
    assert client.get(f"/documentos/{doc['id']}", headers=h_admin).status_code in (403, 404)
    lista = client.get("/documentos", headers=h_admin).json()
    assert all(d["id"] != doc["id"] for d in lista["itens"])
    busca = client.get("/busca", params={"q": "antigo"}, headers=h_admin).json()
    assert busca["documentos"] == []


def test_arquivo_de_documento_excluido_fica_fechado(client, h_admin, doc):
    """Nem o admin baixa: o documento na lixeira não concede nada."""
    arq = doc["arquivos"][0]["id"]
    excluir(client, h_admin, doc["id"])
    assert client.get(f"/documentos/arquivos/{arq}/download", headers=h_admin).status_code == 403
    assert client.get(f"/visualizador/arquivos/{arq}/conteudo", headers=h_admin).status_code == 403


def test_excluir_exige_motivo_e_permissao(client, h_admin, h_comum, doc):
    assert client.delete(f"/documentos/{doc['id']}", headers=h_admin).status_code == 422
    assert excluir(client, h_comum, doc["id"]).status_code == 403


def test_lixeira_lista_e_restaura(client, db, h_admin, doc):
    from indoc.audit.models import AuditLog

    excluir(client, h_admin, doc["id"])
    itens = client.get("/lixeira/documentos", headers=h_admin).json()
    assert [i["id"] for i in itens] == [doc["id"]]
    assert itens[0]["motivo_exclusao"] == "duplicado por engano"
    assert itens[0]["excluido_por"] == "admin1"

    assert client.post(f"/lixeira/documentos/{doc['id']}/restaurar", headers=h_admin).status_code == 200
    assert client.get(f"/documentos/{doc['id']}", headers=h_admin).status_code == 200
    assert client.get("/lixeira/documentos", headers=h_admin).json() == []
    assert db.query(AuditLog).filter(AuditLog.document_id == doc["id"],
                                     AuditLog.metadata_json.contains("restauracao")).count() == 1


def test_nada_e_apagado(client, db, h_admin, doc):
    excluir(client, h_admin, doc["id"])
    linha = db.query(models.Documento).execution_options(incluir_excluidos=True) \
        .filter(models.Documento.id == doc["id"]).first()
    assert linha is not None and linha.excluido_em is not None
    assert db.query(models.DocumentoArquivo).filter_by(documento_id=doc["id"]).count() == 1


def test_lixeira_de_quem_nao_pode_excluir_vem_vazia(client, h_admin, h_comum, doc):
    excluir(client, h_admin, doc["id"])
    assert client.get("/lixeira/documentos", headers=h_comum).json() == []
    assert client.post(f"/lixeira/documentos/{doc['id']}/restaurar",
                       headers=h_comum).status_code == 403


def test_projeto_com_documento_na_lixeira_nao_e_excluido(client, h_admin, doc, hierarquia):
    excluir(client, h_admin, doc["id"])
    r = client.delete(f"/hierarquia/projetos/{hierarquia['projeto_id']}", headers=h_admin)
    assert r.status_code == 400 and "lixeira" in r.json()["detail"]


def test_excluir_duas_vezes(client, h_admin, doc):
    excluir(client, h_admin, doc["id"])
    assert excluir(client, h_admin, doc["id"]).status_code in (403, 404)


# ────────────────────────── retenção: regras puras ──────────────────────────

def test_somar_meses_respeita_fim_de_mes():
    assert retencao.somar_meses(date(2024, 1, 31), 1) == date(2024, 2, 29)
    assert retencao.somar_meses(date(2023, 11, 15), 14) == date(2025, 1, 15)


def test_politica_mais_especifica_vence():
    from types import SimpleNamespace as NS

    geral = NS(id=1, ativo=True, projeto_id=None, tipo_documental_id=None, categoria_id=None)
    do_tipo = NS(id=2, ativo=True, projeto_id=None, tipo_documental_id=7, categoria_id=None)
    doc_ = NS(projeto_id=3, tipo_documental_id=7, categoria_id=None)
    assert retencao.politica_para(doc_, [geral, do_tipo]) is do_tipo
    assert retencao.politica_para(NS(projeto_id=3, tipo_documental_id=8, categoria_id=None),
                                  [geral, do_tipo]) is geral


# ────────────────────────── retenção: fluxo ──────────────────────────

def politica(client, h, **dados):
    corpo = {"nome": "Relatórios — 5 anos", "prazo_meses": 60, "gatilho": "status_final",
             "destino": "eliminar", **dados}
    r = client.post("/retencao/politicas", headers=h, json=corpo)
    assert r.status_code == 201, r.text
    return r.json()


def envelhecer(db, doc_id, dias):
    d = db.get(models.Documento, doc_id)
    d.status_documental = "OBS"
    d.status_alterado_em = d.created_at - timedelta(days=dias)
    db.commit()


def test_vigente_nao_conta_prazo(client, db, h_admin, doc):
    politica(client, h_admin, prazo_meses=0)
    assert client.post("/retencao/varrer", headers=h_admin).json()["pendencias_criadas"] == 0


def test_vencido_gera_pendencia_e_nao_elimina(client, db, h_admin, doc):
    politica(client, h_admin, prazo_meses=12)
    envelhecer(db, doc["id"], 400)
    assert client.post("/retencao/varrer", headers=h_admin).json()["pendencias_criadas"] == 1
    # Nada sumiu: só a pendência existe.
    assert client.get(f"/documentos/{doc['id']}", headers=h_admin).status_code == 200
    pend = client.get("/retencao/pendencias", headers=h_admin).json()
    assert len(pend) == 1 and pend[0]["destino"] == "eliminar"
    # Varrer de novo não duplica.
    assert client.post("/retencao/varrer", headers=h_admin).json()["pendencias_criadas"] == 0


def test_dentro_do_prazo_nao_gera(client, db, h_admin, doc):
    politica(client, h_admin, prazo_meses=60)
    envelhecer(db, doc["id"], 30)
    assert client.post("/retencao/varrer", headers=h_admin).json()["pendencias_criadas"] == 0


def test_decidir_eliminar_manda_para_a_lixeira(client, db, h_admin, doc):
    politica(client, h_admin, prazo_meses=1)
    envelhecer(db, doc["id"], 100)
    client.post("/retencao/varrer", headers=h_admin)
    pid = client.get("/retencao/pendencias", headers=h_admin).json()[0]["id"]

    r = client.post(f"/retencao/pendencias/{pid}/decidir", headers=h_admin,
                    json={"decisao": "eliminar", "justificativa": "prazo legal cumprido"})
    assert r.status_code == 200 and r.json()["status"] == "eliminado"
    lixo = client.get("/lixeira/documentos", headers=h_admin).json()
    assert [x["id"] for x in lixo] == [doc["id"]]
    assert "Retenção" in lixo[0]["motivo_exclusao"]
    # E dá para voltar atrás.
    assert client.post(f"/lixeira/documentos/{doc['id']}/restaurar", headers=h_admin).status_code == 200


def test_manter_exige_nova_avaliacao_e_reabre_depois(client, db, h_admin, doc):
    politica(client, h_admin, prazo_meses=1)
    envelhecer(db, doc["id"], 100)
    client.post("/retencao/varrer", headers=h_admin)
    pid = client.get("/retencao/pendencias", headers=h_admin).json()[0]["id"]

    r = client.post(f"/retencao/pendencias/{pid}/decidir", headers=h_admin,
                    json={"decisao": "manter", "justificativa": "litígio em curso"})
    assert r.status_code == 400

    amanha = (date.today() + timedelta(days=1)).isoformat()
    r = client.post(f"/retencao/pendencias/{pid}/decidir", headers=h_admin,
                    json={"decisao": "manter", "justificativa": "litígio", "nova_avaliacao_em": amanha})
    assert r.json()["status"] == "mantido"
    assert retencao.varrer(db) == 0
    assert retencao.varrer(db, hoje=date.today() + timedelta(days=2)) == 1


def test_pendencia_decidida_nao_se_decide_de_novo(client, db, h_admin, doc):
    politica(client, h_admin, prazo_meses=1)
    envelhecer(db, doc["id"], 100)
    client.post("/retencao/varrer", headers=h_admin)
    pid = client.get("/retencao/pendencias", headers=h_admin).json()[0]["id"]
    corpo = {"decisao": "arquivar", "justificativa": "guarda permanente"}
    assert client.post(f"/retencao/pendencias/{pid}/decidir", headers=h_admin, json=corpo).status_code == 200
    assert client.post(f"/retencao/pendencias/{pid}/decidir", headers=h_admin, json=corpo).status_code == 400


def test_retencao_exige_manage_metadata(client, h_comum):
    assert client.get("/retencao/politicas", headers=h_comum).status_code == 403
    assert client.post("/retencao/varrer", headers=h_comum).status_code == 403


def test_politica_valida_gatilho_e_destino(client, h_admin):
    r = client.post("/retencao/politicas", headers=h_admin,
                    json={"nome": "Teste", "prazo_meses": 1, "gatilho": "quando_der"})
    assert r.status_code == 400
    r = client.post("/retencao/politicas", headers=h_admin,
                    json={"nome": "Teste", "prazo_meses": 1, "destino": "queimar"})
    assert r.status_code == 400
