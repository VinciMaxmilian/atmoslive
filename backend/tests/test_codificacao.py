"""FASE 6 — codificação documental automática."""
import pytest
from conftest import enviar_documento

import models
from indoc.coding import service as coding
from indoc.coding.models import ContadorCodigo, TemplateCodigo
from indoc.taxonomy.constants import SLUG_DISCIPLINA, SLUG_TIPO_DOCUMENTAL
from indoc.taxonomy.service import item_por_codigo

TEMPLATE_PADRAO = "{empresa}-{disciplina}-{projeto}-{tipo}-{seq}"


def criar_template(client, headers, template=TEMPLATE_PADRAO, **extra):
    corpo = {"nome": "Padrão", "template": template, "escopo": "global", **extra}
    return client.post("/codificacao/templates", headers=headers, json=corpo)


def classificar(client, headers, db, doc_id, disciplina="MEC", tipo="DWG"):
    return client.put(f"/documentos/{doc_id}/metadados", headers=headers, json={
        "disciplina_id": item_por_codigo(db, SLUG_DISCIPLINA, disciplina).id,
        "tipo_documental_id": item_por_codigo(db, SLUG_TIPO_DOCUMENTAL, tipo).id,
    })


# ────────────────────────── validação do template ──────────────────────────

def test_template_precisa_de_sequencial():
    """Sem {seq}, dois documentos iguais gerariam o mesmo código."""
    with pytest.raises(coding.TemplateInvalido, match="seq"):
        coding.validar_template("{empresa}-{disciplina}")


def test_placeholder_desconhecido_e_recusado():
    with pytest.raises(coding.TemplateInvalido, match="desconhecido"):
        coding.validar_template("{empresa}-{inventado}-{seq}")


def test_chave_solta_e_recusada():
    with pytest.raises(coding.TemplateInvalido, match="chave"):
        coding.validar_template("{empresa}-{Disciplina}-{seq}")


def test_template_vazio_e_recusado():
    with pytest.raises(coding.TemplateInvalido):
        coding.validar_template("   ")


def test_placeholder_com_digito_e_reconhecido():
    """`{ano2}` tem dígito no nome; um regex só de letras o tornaria invisível
    ao parser e ele cairia na checagem de 'chave solta'."""
    assert "ano2" in coding.validar_template("{empresa}-{ano2}-{seq}")


def test_template_com_ano2_gera_codigo(
    client, h_admin, h_comum, hierarquia, fluxo_inicial
):
    from indoc.core.time import utcnow

    criar_template(client, h_admin, template="{projeto}-{ano2}-{seq}")
    doc = enviar_documento(client, h_comum, hierarquia, nome="Com ano2")
    assert f"-{utcnow().year % 100:02d}-" in doc["codigo"]


def test_template_valido_devolve_os_placeholders():
    assert set(coding.validar_template(TEMPLATE_PADRAO)) == {
        "empresa", "disciplina", "projeto", "tipo", "seq"
    }


def test_api_recusa_template_invalido(client, h_admin):
    r = criar_template(client, h_admin, template="{empresa}-{nada}-{seq}")
    assert r.status_code == 422


# ────────────────────────── sigla ──────────────────────────

def test_sigla_remove_acento_e_pontuacao():
    assert coding.sigla("Ponte Estaiada") == "PONTEE"
    assert coding.sigla("Subestação 230kV") == "SUBEST"
    assert coding.sigla("") == ""


def test_sigla_e_deterministica():
    """O prefixo do contador não pode mudar sozinho entre chamadas."""
    assert coding.sigla("Refinaria Norte") == coding.sigla("Refinaria Norte")


# ────────────────────────── geração ──────────────────────────

def test_sem_template_o_codigo_fica_provisorio(db, documento):
    doc = db.query(models.Documento).filter(
        models.Documento.id == documento["id"]
    ).first()
    assert coding.e_provisorio(doc.codigo)
    assert doc.codigo.startswith("DOC-")


def test_upload_usa_o_template_quando_ha_metadado(
    client, h_admin, h_comum, hierarquia, fluxo_inicial, db
):
    """O template exige disciplina/tipo, que o upload não informa — então o
    documento nasce provisório e é recodificado depois."""
    criar_template(client, h_admin)
    doc = enviar_documento(client, h_comum, hierarquia, nome="Com Template")
    assert coding.e_provisorio(doc["codigo"])

    classificar(client, h_admin, db, doc["id"])
    r = client.post(f"/codificacao/documentos/{doc['id']}/gerar", headers=h_admin)
    assert r.status_code == 200
    assert r.json()["codigo"] == "A1-MEC-PONTE-DWG-00001"


def test_template_sem_metadado_gera_direto_no_upload(
    client, h_admin, h_comum, hierarquia, fluxo_inicial
):
    """Template só com dados da hierarquia não depende de classificação."""
    criar_template(client, h_admin, template="{empresa}-{projeto}-{ano}-{seq}")
    doc = enviar_documento(client, h_comum, hierarquia, nome="Direto")
    assert not coding.e_provisorio(doc["codigo"])
    assert doc["codigo"].startswith("A1-PONTE-")
    assert doc["codigo"].endswith("-00001")


def test_sequencial_avanca_por_prefixo(
    client, h_admin, h_comum, hierarquia, fluxo_inicial, db
):
    criar_template(client, h_admin, template="{empresa}-{projeto}-{seq}")
    a = enviar_documento(client, h_comum, hierarquia, nome="Doc 1")
    b = enviar_documento(client, h_comum, hierarquia, nome="Doc 2")
    c = enviar_documento(client, h_comum, hierarquia, nome="Doc 3")

    assert a["codigo"] == "A1-PONTE-00001"
    assert b["codigo"] == "A1-PONTE-00002"
    assert c["codigo"] == "A1-PONTE-00003"


def test_prefixos_diferentes_tem_contadores_separados(
    client, h_admin, h_comum, hierarquia, fluxo_inicial, db
):
    """Mecânica e Elétrica numeram de forma independente."""
    criar_template(client, h_admin, template="{empresa}-{disciplina}-{seq}")
    a = enviar_documento(client, h_comum, hierarquia, nome="Mec 1")
    b = enviar_documento(client, h_comum, hierarquia, nome="Ele 1")

    classificar(client, h_admin, db, a["id"], disciplina="MEC")
    classificar(client, h_admin, db, b["id"], disciplina="ELE")

    ca = client.post(f"/codificacao/documentos/{a['id']}/gerar", headers=h_admin).json()
    cb = client.post(f"/codificacao/documentos/{b['id']}/gerar", headers=h_admin).json()

    assert ca["codigo"] == "A1-MEC-00001"
    assert cb["codigo"] == "A1-ELE-00001"


def test_tamanho_do_sequencial_e_configuravel(
    client, h_admin, h_comum, hierarquia, fluxo_inicial
):
    criar_template(client, h_admin, template="{projeto}-{seq}", tamanho_sequencial=3)
    doc = enviar_documento(client, h_comum, hierarquia, nome="Curto")
    assert doc["codigo"] == "PONTE-001"


def test_codigo_do_projeto_vence_a_sigla_derivada(
    client, h_admin, h_comum, hierarquia, fluxo_inicial, db
):
    projeto = db.query(models.Projeto).filter(
        models.Projeto.id == hierarquia["projeto_id"]
    ).first()
    projeto.codigo = "PROJ001"
    db.commit()

    criar_template(client, h_admin, template="{projeto}-{seq}")
    doc = enviar_documento(client, h_comum, hierarquia, nome="Com Código")
    assert doc["codigo"] == "PROJ001-00001"


def test_template_mais_especifico_vence(
    client, h_admin, h_comum, hierarquia, fluxo_inicial
):
    criar_template(client, h_admin, template="GLOBAL-{seq}")
    client.post("/codificacao/templates", headers=h_admin, json={
        "nome": "Do projeto", "template": "PROJETO-{seq}",
        "escopo": "projeto", "escopo_id": hierarquia["projeto_id"],
    })
    doc = enviar_documento(client, h_comum, hierarquia, nome="Específico")
    assert doc["codigo"].startswith("PROJETO-")


def test_template_inativo_e_ignorado(
    client, h_admin, h_comum, hierarquia, fluxo_inicial
):
    tid = criar_template(client, h_admin, template="{projeto}-{seq}").json()["id"]
    client.put(f"/codificacao/templates/{tid}", headers=h_admin, json={"ativo": False})

    doc = enviar_documento(client, h_comum, hierarquia, nome="Sem Template Ativo")
    assert coding.e_provisorio(doc["codigo"])


def test_gerar_avisa_qual_metadado_falta(
    client, h_admin, h_comum, hierarquia, fluxo_inicial
):
    criar_template(client, h_admin)
    doc = enviar_documento(client, h_comum, hierarquia, nome="Sem Classificação")
    r = client.post(f"/codificacao/documentos/{doc['id']}/gerar", headers=h_admin)
    assert r.status_code == 400
    assert "disciplina" in r.json()["detail"]


def test_gerar_sem_template_algum(client, h_admin, documento):
    r = client.post(f"/codificacao/documentos/{documento['id']}/gerar", headers=h_admin)
    assert r.status_code == 400
    assert "template" in r.json()["detail"].lower()


# ────────────────────────── contador ──────────────────────────

def test_contador_nunca_repete_numero(db):
    """Chamadas sucessivas devolvem valores estritamente crescentes."""
    valores = [coding.proximo_sequencial(db, "TESTE-") for _ in range(50)]
    db.commit()
    assert valores == list(range(1, 51))
    assert len(set(valores)) == 50


def test_contador_e_isolado_por_chave(db):
    a = [coding.proximo_sequencial(db, "A-") for _ in range(3)]
    b = [coding.proximo_sequencial(db, "B-") for _ in range(2)]
    db.commit()
    assert a == [1, 2, 3]
    assert b == [1, 2]


def test_gerador_pula_codigo_ja_ocupado(
    client, h_admin, h_comum, hierarquia, fluxo_inicial, db
):
    """Código importado à mão pode estar à frente do contador."""
    criar_template(client, h_admin, template="{projeto}-{seq}")

    # Ocupa o 00001 manualmente, como se viesse de um sistema antigo.
    doc = enviar_documento(client, h_comum, hierarquia, nome="Importado")
    client.put(f"/codificacao/documentos/{doc['id']}/manual", headers=h_admin,
               json={"codigo": "PONTE-00001"})
    # Zera o contador para forçar a colisão.
    contador = db.query(ContadorCodigo).filter(
        ContadorCodigo.chave == "PONTE-#"
    ).first()
    if contador:
        contador.valor = 0
        db.commit()

    novo = enviar_documento(client, h_comum, hierarquia, nome="Seguinte")
    assert novo["codigo"] != "PONTE-00001"
    assert novo["codigo"].startswith("PONTE-")


def test_ajustar_contador_para_migracao(client, h_admin, h_comum, hierarquia, fluxo_inicial, db):
    """Migrando de outro sistema, o contador começa de onde o antigo parou."""
    criar_template(client, h_admin, template="{projeto}-{seq}")
    enviar_documento(client, h_comum, hierarquia, nome="Primeiro")

    contador = db.query(ContadorCodigo).filter(ContadorCodigo.chave == "PONTE-#").first()
    r = client.put(f"/codificacao/contadores/{contador.id}", headers=h_admin,
                   json={"valor": 847, "observacao": "Migração do sistema antigo"})
    assert r.status_code == 200

    seguinte = enviar_documento(client, h_comum, hierarquia, nome="Depois da Migração")
    assert seguinte["codigo"] == "PONTE-00848"


def test_listar_contadores_e_restrito_a_admin(client, h_comum, h_admin):
    assert client.get("/codificacao/contadores", headers=h_comum).status_code == 403
    assert client.get("/codificacao/contadores", headers=h_admin).status_code == 200


# ────────────────────────── código manual ──────────────────────────

def test_codigo_manual_e_aceito(client, h_admin, documento):
    r = client.put(f"/codificacao/documentos/{documento['id']}/manual",
                   headers=h_admin, json={"codigo": "EXT-2026-0042"})
    assert r.status_code == 200
    assert r.json()["codigo"] == "EXT-2026-0042"
    assert r.json()["origem"] == "manual"


def test_codigo_manual_duplicado_e_recusado(
    client, h_admin, h_comum, hierarquia, fluxo_inicial
):
    a = enviar_documento(client, h_comum, hierarquia, nome="A")
    b = enviar_documento(client, h_comum, hierarquia, nome="B")
    client.put(f"/codificacao/documentos/{a['id']}/manual", headers=h_admin,
               json={"codigo": "UNICO-1"})
    r = client.put(f"/codificacao/documentos/{b['id']}/manual", headers=h_admin,
                   json={"codigo": "UNICO-1"})
    assert r.status_code == 400


def test_codigo_manual_exige_manage_metadata(client, h_comum, documento):
    r = client.put(f"/codificacao/documentos/{documento['id']}/manual",
                   headers=h_comum, json={"codigo": "QUALQUER"})
    assert r.status_code == 403


def test_nao_recodifica_documento_com_codigo_definitivo(
    client, h_admin, h_comum, hierarquia, fluxo_inicial, db
):
    """Código definitivo pode ter saído em GRD — trocá-lo quebra rastreabilidade."""
    criar_template(client, h_admin, template="{projeto}-{seq}")
    doc = enviar_documento(client, h_comum, hierarquia, nome="Já Codificado")
    assert not coding.e_provisorio(doc["codigo"])

    r = client.post(f"/codificacao/documentos/{doc['id']}/gerar", headers=h_admin)
    assert r.status_code == 400
    assert "definitivo" in r.json()["detail"]


# ────────────────────────── API de templates ──────────────────────────

def test_crud_de_template_e_restrito_a_admin(client, h_comum, h_admin):
    assert criar_template(client, h_comum).status_code == 403
    assert criar_template(client, h_admin).status_code == 201


def test_um_template_por_escopo(client, h_admin):
    assert criar_template(client, h_admin).status_code == 201
    assert criar_template(client, h_admin).status_code == 400


def test_escopo_com_id_incoerente_e_recusado(client, h_admin):
    r = client.post("/codificacao/templates", headers=h_admin, json={
        "nome": "X", "template": "{seq}", "escopo": "global", "escopo_id": 1,
    })
    assert r.status_code == 422

    r = client.post("/codificacao/templates", headers=h_admin, json={
        "nome": "Y", "template": "{seq}", "escopo": "projeto",
    })
    assert r.status_code == 422


def test_placeholders_sao_publicados(client, h_comum):
    r = client.get("/codificacao/placeholders", headers=h_comum)
    assert r.status_code == 200
    assert "disciplina" in r.json()["placeholders"]
    assert "seq" in r.json()["placeholders"]


def test_previa_nao_consome_o_contador(
    client, h_admin, h_comum, hierarquia, fluxo_inicial, db
):
    doc = enviar_documento(client, h_comum, hierarquia, nome="Prévia")
    classificar(client, h_admin, db, doc["id"])

    for _ in range(3):
        r = client.post("/codificacao/templates/previa", headers=h_admin, json={
            "template": TEMPLATE_PADRAO, "documento_id": doc["id"],
        })
        assert r.status_code == 200
        assert r.json()["exemplo"] == "A1-MEC-PONTE-DWG-00001"

    assert db.query(ContadorCodigo).count() == 0, "prévia não pode reservar número"


def test_previa_informa_o_que_falta(client, h_admin, documento):
    r = client.post("/codificacao/templates/previa", headers=h_admin, json={
        "template": TEMPLATE_PADRAO, "documento_id": documento["id"],
    })
    assert r.json()["faltando"] == ["disciplina", "tipo"]


def test_mudar_template_nao_recodifica_documentos_existentes(
    client, h_admin, h_comum, hierarquia, fluxo_inicial
):
    tid = criar_template(client, h_admin, template="{projeto}-{seq}").json()["id"]
    doc = enviar_documento(client, h_comum, hierarquia, nome="Antigo")
    codigo_original = doc["codigo"]

    client.put(f"/codificacao/templates/{tid}", headers=h_admin,
               json={"template": "NOVO-{seq}"})

    atual = client.get(f"/documentos/{doc['id']}", headers=h_admin).json()
    assert atual["codigo"] == codigo_original


def test_auditoria_registra_a_codificacao(client, h_admin, documento, db):
    from indoc.audit.models import AuditLog

    client.put(f"/codificacao/documentos/{documento['id']}/manual",
               headers=h_admin, json={"codigo": "AUDIT-1"})
    registros = db.query(AuditLog).filter(
        AuditLog.entity_type == "documento", AuditLog.action == "edicao"
    ).all()
    assert any("AUDIT-1" in (r.after_json or "") for r in registros)


def test_falha_de_codificacao_nao_derruba_o_upload(
    client, h_admin, h_comum, hierarquia, fluxo_inicial, db
):
    """Template gravado direto no banco com placeholder impossível."""
    db.add(TemplateCodigo(nome="Quebrado", template="{empresa}-{seq}",
                          escopo="global", tamanho_sequencial=5))
    db.commit()
    # Torna o valor de {empresa} vazio para forçar MetadadoAusente.
    import config

    original = config.CODIGO_EMPRESA
    config.CODIGO_EMPRESA = ""
    try:
        doc = enviar_documento(client, h_comum, hierarquia, nome="Apesar do Erro")
        assert doc["id"], "o upload precisa concluir mesmo sem conseguir codificar"
        assert coding.e_provisorio(doc["codigo"])
    finally:
        config.CODIGO_EMPRESA = original
