"""FASE 5 — taxonomia configurável."""
import pytest

from indoc.taxonomy.constants import SLUG_DISCIPLINA, SLUG_TIPO_DOCUMENTAL
from indoc.taxonomy.models import Taxonomy, TaxonomyItem
from indoc.taxonomy.service import garantir_taxonomias, item_por_codigo, itens_de, validar_item


def id_do(db, slug, codigo):
    return item_por_codigo(db, slug, codigo).id


# ────────────────────────── semente ──────────────────────────

def test_taxonomias_semente_existem(db):
    slugs = {t.slug for t in db.query(Taxonomy).all()}
    assert {"disciplina", "tipo_documental", "confidencialidade",
            "categoria", "finalidade", "status_documental"} <= slugs


def test_semente_e_idempotente(db):
    antes_t = db.query(Taxonomy).count()
    antes_i = db.query(TaxonomyItem).count()
    garantir_taxonomias(db)
    garantir_taxonomias(db)
    assert db.query(Taxonomy).count() == antes_t
    assert db.query(TaxonomyItem).count() == antes_i


def test_semente_nao_sobrescreve_ajuste_do_administrador(db):
    """Renomear um item é decisão do administrador — a semente não desfaz."""
    item = item_por_codigo(db, SLUG_DISCIPLINA, "MEC")
    item.nome = "Mecânica e Utilidades"
    db.commit()

    garantir_taxonomias(db)
    assert item_por_codigo(db, SLUG_DISCIPLINA, "MEC").nome == "Mecânica e Utilidades"


# ────────────────────────── API ──────────────────────────

def test_listar_exige_apenas_autenticacao(client, h_comum):
    r = client.get("/taxonomias", headers=h_comum)
    assert r.status_code == 200
    assert any(t["slug"] == "disciplina" for t in r.json())


def test_escrita_exige_manage_metadata(client, h_comum, h_admin):
    corpo = {"slug": "nova", "nome": "Nova"}
    assert client.post("/taxonomias", headers=h_comum, json=corpo).status_code == 403
    assert client.post("/taxonomias", headers=h_admin, json=corpo).status_code == 201


def test_listar_itens_por_slug(client, h_comum):
    r = client.get("/taxonomias/disciplina/itens", headers=h_comum)
    assert r.status_code == 200
    assert {i["codigo"] for i in r.json()} >= {"MEC", "ELE", "CIV"}


def test_criar_item_e_rejeitar_codigo_duplicado(client, h_admin):
    corpo = {"codigo": "CAL", "nome": "Caldeiraria"}
    assert client.post("/taxonomias/disciplina/itens", headers=h_admin,
                       json=corpo).status_code == 201
    assert client.post("/taxonomias/disciplina/itens", headers=h_admin,
                       json=corpo).status_code == 400


def test_codigo_e_normalizado_para_maiusculas(client, h_admin):
    r = client.post("/taxonomias/disciplina/itens", headers=h_admin,
                    json={"codigo": "hid", "nome": "Hidráulica"})
    assert r.json()["codigo"] == "HID"


def test_slug_invalida_e_rejeitada(client, h_admin):
    for slug in ["Com Espaco", "1comeca-com-digito", "com-hifen", "acentuação", ""]:
        r = client.post("/taxonomias", headers=h_admin, json={"slug": slug, "nome": "X"})
        assert r.status_code == 422, slug


def test_slug_e_normalizada_para_minusculas(client, h_admin):
    """Mesmo tratamento dado ao código do item: normalizar em vez de recusar."""
    r = client.post("/taxonomias", headers=h_admin,
                    json={"slug": "  FaseDaObra  ", "nome": "Fase"})
    assert r.status_code == 201
    assert r.json()["slug"] == "fasedaobra"


def test_hierarquia_pai_filho(client, h_admin, db):
    pai_id = id_do(db, SLUG_DISCIPLINA, "ELE")
    r = client.post("/taxonomias/disciplina/itens", headers=h_admin,
                    json={"codigo": "ELE-AT", "nome": "Alta Tensão", "parent_id": pai_id})
    assert r.status_code == 201
    assert r.json()["caminho"] == "Elétrica / Alta Tensão"


def test_taxonomia_nao_hierarquica_recusa_pai(client, h_admin, db):
    pai_id = id_do(db, SLUG_TIPO_DOCUMENTAL, "DWG")
    r = client.post("/taxonomias/tipo_documental/itens", headers=h_admin,
                    json={"codigo": "DWG2", "nome": "Sub", "parent_id": pai_id})
    assert r.status_code == 400


def test_pai_de_outra_taxonomia_e_rejeitado(client, h_admin, db):
    estranho = id_do(db, SLUG_TIPO_DOCUMENTAL, "DWG")
    r = client.post("/taxonomias/disciplina/itens", headers=h_admin,
                    json={"codigo": "XPT", "nome": "X", "parent_id": estranho})
    assert r.status_code == 400


def test_ciclo_na_arvore_e_rejeitado(client, h_admin, db):
    pai = id_do(db, SLUG_DISCIPLINA, "ELE")
    filho = client.post("/taxonomias/disciplina/itens", headers=h_admin,
                        json={"codigo": "SUB", "nome": "Subestação",
                              "parent_id": pai}).json()
    # Tentar tornar o pai filho do próprio filho.
    r = client.put(f"/taxonomias/itens/{pai}", headers=h_admin,
                   json={"parent_id": filho["id"]})
    assert r.status_code == 400
    assert "ciclo" in r.json()["detail"]


def test_item_aponta_para_si_mesmo_e_rejeitado(client, h_admin, db):
    item = id_do(db, SLUG_DISCIPLINA, "CIV")
    r = client.put(f"/taxonomias/itens/{item}", headers=h_admin,
                   json={"parent_id": item})
    assert r.status_code == 400


def test_taxonomia_de_sistema_nao_e_excluida(client, h_admin):
    assert client.delete("/taxonomias/disciplina", headers=h_admin).status_code == 400


def test_taxonomia_de_sistema_nao_e_desativada(client, h_admin):
    r = client.put("/taxonomias/disciplina", headers=h_admin, json={"ativo": False})
    assert r.status_code == 400


def test_taxonomia_criada_pelo_usuario_pode_ser_excluida(client, h_admin):
    client.post("/taxonomias", headers=h_admin, json={"slug": "fase_obra", "nome": "Fase"})
    assert client.delete("/taxonomias/fase_obra", headers=h_admin).status_code == 200


def test_item_em_uso_nao_e_excluido(client, h_admin, db, documento, hierarquia):
    """Excluir apagaria a classificação de um documento já emitido."""
    disciplina = id_do(db, SLUG_DISCIPLINA, "MEC")
    client.put(f"/documentos/{documento['id']}/metadados", headers=h_admin,
               json={"disciplina_id": disciplina})

    r = client.delete(f"/taxonomias/itens/{disciplina}", headers=h_admin)
    assert r.status_code == 400
    assert "Desative" in r.json()["detail"]


def test_item_com_filhos_nao_e_excluido(client, h_admin, db):
    pai = id_do(db, SLUG_DISCIPLINA, "ELE")
    client.post("/taxonomias/disciplina/itens", headers=h_admin,
                json={"codigo": "BT", "nome": "Baixa Tensão", "parent_id": pai})
    r = client.delete(f"/taxonomias/itens/{pai}", headers=h_admin)
    assert r.status_code == 400


def test_item_desativado_some_da_listagem_padrao(client, h_admin, db):
    item = id_do(db, SLUG_DISCIPLINA, "SEG")
    client.put(f"/taxonomias/itens/{item}", headers=h_admin, json={"ativo": False})

    ativos = client.get("/taxonomias/disciplina/itens", headers=h_admin).json()
    assert all(i["id"] != item for i in ativos)

    todos = client.get("/taxonomias/disciplina/itens", headers=h_admin,
                       params={"incluir_inativos": True}).json()
    assert any(i["id"] == item for i in todos)


def test_arvore_vem_aninhada(client, h_admin, db):
    pai = id_do(db, SLUG_DISCIPLINA, "ELE")
    client.post("/taxonomias/disciplina/itens", headers=h_admin,
                json={"codigo": "MT", "nome": "Média Tensão", "parent_id": pai})

    arvore = client.get("/taxonomias/disciplina/arvore", headers=h_admin).json()
    eletrica = next(i for i in arvore if i["codigo"] == "ELE")
    assert [f["codigo"] for f in eletrica["filhos"]] == ["MT"]


def test_taxonomia_inexistente_e_404(client, h_comum):
    assert client.get("/taxonomias/nao_existe/itens", headers=h_comum).status_code == 404


# ────────────────────────── validação cruzada ──────────────────────────

def test_validar_item_recusa_item_de_outra_taxonomia(db):
    """A FK não impede: todos os itens moram na mesma tabela."""
    tipo = id_do(db, SLUG_TIPO_DOCUMENTAL, "DWG")
    with pytest.raises(ValueError):
        validar_item(db, tipo, SLUG_DISCIPLINA)


def test_validar_item_recusa_item_inativo(db, client, h_admin):
    item = item_por_codigo(db, SLUG_DISCIPLINA, "AUT")
    item.ativo = False
    db.commit()
    with pytest.raises(ValueError):
        validar_item(db, item.id, SLUG_DISCIPLINA)


def test_validar_item_aceita_none(db):
    assert validar_item(db, None, SLUG_DISCIPLINA) is None


def test_itens_de_filtra_inativos(db):
    total_antes = len(itens_de(db, SLUG_DISCIPLINA))
    item = item_por_codigo(db, SLUG_DISCIPLINA, "PRO")
    item.ativo = False
    db.commit()
    assert len(itens_de(db, SLUG_DISCIPLINA)) == total_antes - 1
    assert len(itens_de(db, SLUG_DISCIPLINA, apenas_ativos=False)) == total_antes


def test_auditoria_registra_mudanca_de_taxonomia(client, h_admin, db):
    from indoc.audit.models import AuditLog

    client.post("/taxonomias/disciplina/itens", headers=h_admin,
                json={"codigo": "NVA", "nome": "Nova disciplina"})
    registros = db.query(AuditLog).filter(
        AuditLog.entity_type == "taxonomia_item"
    ).all()
    assert len(registros) == 1


def test_documento_pode_referenciar_taxonomia(client, h_admin, db, documento):
    disciplina = id_do(db, SLUG_DISCIPLINA, "TUB")
    tipo = id_do(db, SLUG_TIPO_DOCUMENTAL, "ESP")

    r = client.put(f"/documentos/{documento['id']}/metadados", headers=h_admin,
                   json={"disciplina_id": disciplina, "tipo_documental_id": tipo})
    assert r.status_code == 200
    assert r.json()["disciplina"]["codigo"] == "TUB"
    assert r.json()["tipo_documental"]["codigo"] == "ESP"


def test_documento_recusa_item_da_taxonomia_errada(client, h_admin, db, documento):
    tipo = id_do(db, SLUG_TIPO_DOCUMENTAL, "DWG")
    r = client.put(f"/documentos/{documento['id']}/metadados", headers=h_admin,
                   json={"disciplina_id": tipo})
    assert r.status_code == 400
    assert "não pertence" in r.json()["detail"]
