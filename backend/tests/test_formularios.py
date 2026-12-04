"""FASES 46, 47 e 48 — form builder, layout de tela e regras de negócio."""
import pytest

import models
from indoc.taxonomy.service import item_por_codigo


def campo(client, h, tipo_id, **dados):
    r = client.post(f"/formularios/tipos/{tipo_id}/campos", headers=h, json=dados)
    assert r.status_code == 201, r.text
    return r.json()


def salvar(client, h, doc_id, valores: dict):
    return client.put(f"/documentos/{doc_id}/campos", headers=h,
                      json={"valores": [{"campo_id": k, "valor": v} for k, v in valores.items()]})


@pytest.fixture
def tipo(hierarquia):
    return hierarquia["tipo_documento_id"]


# ────────────────────────── tipos e validação ──────────────────────────

def test_numero_moeda_e_limites(client, h_admin, documento, tipo):
    vazao = campo(client, h_admin, tipo, nome="Vazão", tipo="number", minimo=0, maximo=500)
    valor = campo(client, h_admin, tipo, nome="Valor", tipo="moeda")
    assert salvar(client, h_admin, documento["id"], {vazao["id"]: "1.200,5"}).status_code == 422
    r = salvar(client, h_admin, documento["id"], {vazao["id"]: "120,5", valor["id"]: "1.500,00"})
    assert r.status_code == 200, r.text
    form = client.get(f"/formularios/documentos/{documento['id']}", headers=h_admin).json()
    valores = {c["nome"]: c["valor"] for c in form["campos"]}
    # Forma canônica: o que a regra e a busca leem.
    assert valores == {"Vazão": "120.5", "Valor": "1500.00"}


def test_regex_e_erro_por_campo(client, h_admin, documento, tipo):
    tag = campo(client, h_admin, tipo, nome="TAG", tipo="text", regex=r"[A-Z]{1,3}-\d{3}")
    r = salvar(client, h_admin, documento["id"], {tag["id"]: "bomba 1"})
    assert r.status_code == 422
    assert f"campo:{tag['id']}" in r.json()["detail"]["erros"]
    assert salvar(client, h_admin, documento["id"], {tag["id"]: "P-101"}).status_code == 200


def test_select_multiselect_checkbox_data(client, h_admin, documento, tipo):
    sel = campo(client, h_admin, tipo, nome="Classe", tipo="select", opcoes=["A", "B"])
    multi = campo(client, h_admin, tipo, nome="Normas", tipo="multiselect", opcoes=["NR10", "NR13"])
    chk = campo(client, h_admin, tipo, nome="Crítico", tipo="checkbox")
    dt = campo(client, h_admin, tipo, nome="Inspeção", tipo="date")
    assert salvar(client, h_admin, documento["id"], {sel["id"]: "C"}).status_code == 422
    assert salvar(client, h_admin, documento["id"], {multi["id"]: "NR10;NR99"}).status_code == 422
    r = salvar(client, h_admin, documento["id"], {sel["id"]: "A", multi["id"]: "NR10;NR13",
                                                  chk["id"]: "sim", dt["id"]: "2026-03-01"})
    assert r.status_code == 200
    vals = {c["nome"]: c["valor"] for c in
            client.get(f"/formularios/documentos/{documento['id']}", headers=h_admin).json()["campos"]}
    assert vals["Normas"] == '["NR10", "NR13"]' and vals["Crítico"] == "true"


def test_referencias_usuario_taxonomia(client, db, h_admin, documento, tipo, admin):
    resp = campo(client, h_admin, tipo, nome="Revisor", tipo="usuario")
    disc = campo(client, h_admin, tipo, nome="Disciplina secundária", tipo="taxonomia",
                 taxonomia_slug="disciplina")
    finalidade = item_por_codigo(db, "finalidade", "APR")
    assert salvar(client, h_admin, documento["id"], {resp["id"]: "99999"}).status_code == 422
    assert salvar(client, h_admin, documento["id"], {disc["id"]: str(finalidade.id)}).status_code == 422
    mec = item_por_codigo(db, "disciplina", "MEC")
    assert salvar(client, h_admin, documento["id"],
                  {resp["id"]: str(admin.id), disc["id"]: str(mec.id)}).status_code == 200


def test_configuracao_invalida_e_recusada(client, h_admin, tipo):
    r = client.post(f"/formularios/tipos/{tipo}/campos", headers=h_admin,
                    json={"nome": "X", "tipo": "select"})
    assert r.status_code == 400
    r = client.post(f"/formularios/tipos/{tipo}/campos", headers=h_admin,
                    json={"nome": "X", "tipo": "text", "regex": "("})
    assert r.status_code == 400
    r = client.post(f"/formularios/tipos/{tipo}/campos", headers=h_admin,
                    json={"nome": "X", "tipo": "number", "valor_padrao": "abc"})
    assert r.status_code == 400
    r = client.post(f"/formularios/tipos/{tipo}/campos", headers=h_admin,
                    json={"nome": "X", "tipo": "text", "visivel_se": {"op": "eval"}})
    assert r.status_code == 400


def test_configurar_exige_manage_metadata(client, h_comum, tipo):
    r = client.post(f"/formularios/tipos/{tipo}/campos", headers=h_comum, json={"nome": "X"})
    assert r.status_code == 403


# ────────────────────────── obrigatório e visível ──────────────────────────

def test_obrigatorio_so_quando_visivel(client, h_admin, documento, tipo):
    """Campo escondido pela condição não pode travar a gravação."""
    critico = campo(client, h_admin, tipo, nome="Crítico", tipo="checkbox")
    motivo = campo(client, h_admin, tipo, nome="Motivo crítico", tipo="text", obrigatorio=True,
                   visivel_se={"campo": "campo:Crítico", "op": "==", "valor": "true"})
    assert salvar(client, h_admin, documento["id"], {critico["id"]: "false"}).status_code == 200
    r = salvar(client, h_admin, documento["id"], {critico["id"]: "true"})
    assert r.status_code == 422 and f"campo:{motivo['id']}" in r.json()["detail"]["erros"]
    assert salvar(client, h_admin, documento["id"],
                  {critico["id"]: "true", motivo["id"]: "NR13"}).status_code == 200

    form = client.get(f"/formularios/documentos/{documento['id']}", headers=h_admin).json()
    assert next(c for c in form["campos"] if c["id"] == motivo["id"])["visivel"] is True


def test_valor_padrao_aparece_sem_ser_gravado(client, h_admin, documento, tipo):
    c = campo(client, h_admin, tipo, nome="Idioma", tipo="select", opcoes=["PT", "EN"], valor_padrao="PT")
    form = client.get(f"/formularios/documentos/{documento['id']}", headers=h_admin).json()
    item = next(x for x in form["campos"] if x["id"] == c["id"])
    assert item["valor"] == "PT" and item["preenchido"] is False


def test_campo_com_valor_e_desativado_nao_apagado(client, db, h_admin, documento, tipo):
    c = campo(client, h_admin, tipo, nome="Antigo", tipo="text")
    salvar(client, h_admin, documento["id"], {c["id"]: "x"})
    r = client.delete(f"/formularios/campos/{c['id']}", headers=h_admin)
    assert r.json()["desativado"] is True
    assert db.query(models.ValorCampo).filter_by(campo_id=c["id"]).count() == 1
    novo = campo(client, h_admin, tipo, nome="Sem valor", tipo="text")
    assert client.delete(f"/formularios/campos/{novo['id']}", headers=h_admin).json()["desativado"] is False


def test_nao_muda_tipo_com_valores(client, h_admin, documento, tipo):
    c = campo(client, h_admin, tipo, nome="Peso", tipo="text")
    salvar(client, h_admin, documento["id"], {c["id"]: "10"})
    r = client.put(f"/formularios/campos/{c['id']}", headers=h_admin,
                   json={"nome": "Peso", "tipo": "number"})
    assert r.status_code == 400


# ────────────────────────── layout de tela (FASE 46) ──────────────────────────

def test_layout_torna_sistemico_obrigatorio(client, h_admin, documento, tipo):
    r = client.put(f"/formularios/tipos/{tipo}/layout", headers=h_admin, json=[
        {"campo": "data_prevista", "rotulo": "Entrega contratual", "obrigatorio": True, "secao": "Prazos"}])
    assert r.status_code == 200
    sis = {s["campo"]: s for s in r.json()["sistemicos"]}
    assert sis["data_prevista"]["rotulo"] == "Entrega contratual"

    r = client.put(f"/documentos/{documento['id']}/metadados", headers=h_admin, json={"notas": "x"})
    assert r.status_code == 422 and "data_prevista" in r.json()["detail"]["erros"]
    r = client.put(f"/documentos/{documento['id']}/metadados", headers=h_admin,
                   json={"data_prevista": "2026-12-01"})
    assert r.status_code == 200


def test_codigo_e_titulo_nao_se_ocultam(client, h_admin, tipo):
    r = client.put(f"/formularios/tipos/{tipo}/layout", headers=h_admin,
                   json=[{"campo": "codigo", "visivel": False}])
    assert r.status_code == 400
    r = client.put(f"/formularios/tipos/{tipo}/layout", headers=h_admin,
                   json=[{"campo": "inventado"}])
    assert r.status_code == 400


# ────────────────────────── regras de negócio (FASE 48) ──────────────────────────

def regra(client, h, **dados):
    r = client.post("/formularios/regras", headers=h, json=dados)
    assert r.status_code == 201, r.text
    return r.json()


def test_tipo_desenho_exige_disciplina(client, db, h_admin, documento):
    """O exemplo do plano, literalmente."""
    regra(client, h_admin, nome="Desenho exige disciplina",
          condicao_json={"campo": "tipo_documental", "op": "==", "valor": "DWG"},
          efeito_json={"tipo": "exigir", "campo": "disciplina_id"})
    dwg = item_por_codigo(db, "tipo_documental", "DWG")
    mem = item_por_codigo(db, "tipo_documental", "MEM")
    disc = item_por_codigo(db, "disciplina", "MEC")

    r = client.put(f"/documentos/{documento['id']}/metadados", headers=h_admin,
                   json={"tipo_documental_id": dwg.id})
    assert r.status_code == 422 and "disciplina_id" in r.json()["detail"]["erros"]
    # Nada foi gravado.
    db.expire_all()
    assert db.get(models.Documento, documento["id"]).tipo_documental_id is None

    assert client.put(f"/documentos/{documento['id']}/metadados", headers=h_admin,
                      json={"tipo_documental_id": mem.id}).status_code == 200
    assert client.put(f"/documentos/{documento['id']}/metadados", headers=h_admin,
                      json={"tipo_documental_id": dwg.id, "disciplina_id": disc.id}).status_code == 200


def test_bloquear_e_avisar(client, h_admin, documento, tipo):
    valor = campo(client, h_admin, tipo, nome="Valor", tipo="moeda")
    regra(client, h_admin, nome="Teto", condicao_json={"campo": "campo:Valor", "op": ">", "valor": 1000000},
          efeito_json={"tipo": "bloquear", "mensagem": "Acima do teto do contrato"})
    regra(client, h_admin, nome="Alto", condicao_json={"campo": "campo:Valor", "op": ">", "valor": 100000},
          efeito_json={"tipo": "avisar", "mensagem": "Valor exige aprovação gerencial"})
    r = salvar(client, h_admin, documento["id"], {valor["id"]: "2000000"})
    assert r.status_code == 422 and "Acima do teto" in str(r.json()["detail"]["erros"])
    r = salvar(client, h_admin, documento["id"], {valor["id"]: "150000"})
    assert r.status_code == 200 and r.json()["avisos"] == ["Valor exige aprovação gerencial"]


def test_regra_por_escopo(client, h_admin, documento, hierarquia):
    regra(client, h_admin, nome="Outro tipo", tipo_documento_id=hierarquia["tipo_documento_id"] + 99,
          efeito_json={"tipo": "bloquear", "mensagem": "não deveria valer"})
    assert client.put(f"/documentos/{documento['id']}/metadados", headers=h_admin,
                      json={"notas": "ok"}).status_code == 200


def test_regra_invalida_recusada(client, h_admin):
    r = client.post("/formularios/regras", headers=h_admin, json={
        "nome": "Ruim", "efeito_json": {"tipo": "executar", "codigo": "rm -rf"}})
    assert r.status_code == 400
    r = client.post("/formularios/regras", headers=h_admin, json={
        "nome": "Ruim", "efeito_json": {"tipo": "exigir", "campo": "senha"}})
    assert r.status_code == 400


def test_dry_run_nao_grava(client, db, h_admin, documento, tipo):
    c = campo(client, h_admin, tipo, nome="Obrig", tipo="text", obrigatorio=True)
    r = client.post(f"/formularios/documentos/{documento['id']}/validar", headers=h_admin,
                    json={"valores": {str(c["id"]): ""}})
    assert r.json()["ok"] is False
    r = client.post(f"/formularios/documentos/{documento['id']}/validar", headers=h_admin,
                    json={"valores": {str(c["id"]): "preenchido"}})
    assert r.json()["ok"] is True
    assert db.query(models.ValorCampo).filter_by(campo_id=c["id"]).count() == 0
