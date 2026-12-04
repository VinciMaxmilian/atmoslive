"""FASES 20, 21, 22 e 45 — Lista de Documentos, avanço e visões salvas."""
from datetime import date, timedelta

from conftest import auth, criar_usuario, enviar_documento, token_de

import models
from indoc.ld import service
from indoc.ld.models import LDItem, ListaDocumentos, PesoAvanco, SavedView
from indoc.taxonomy.constants import SLUG_DISCIPLINA
from indoc.taxonomy.service import item_por_codigo


def doc_de(db, documento):
    return db.query(models.Documento).filter(
        models.Documento.id == documento["id"]
    ).first()


def classificar(db, doc, codigo="MEC", prevista=None, real=None, status="VIG"):
    doc.disciplina_id = item_por_codigo(db, SLUG_DISCIPLINA, codigo).id
    doc.data_prevista = prevista
    doc.data_real = real
    doc.status_documental = status
    db.commit()


# ────────────────────────── LD viva ──────────────────────────

def test_ld_lista_os_documentos(client, h_comum, documento):
    r = client.get("/ld", headers=h_comum)
    assert r.status_code == 200
    assert r.json()["total"] == 1
    assert r.json()["itens"][0]["codigo"] == documento["codigo"]


def test_ld_publica_as_colunas(client, h_comum, documento):
    r = client.get("/ld", headers=h_comum)
    assert "dias_atraso" in r.json()["colunas"]
    assert "avanco" in r.json()["colunas"]
    assert set(r.json()["colunas_padrao"]) <= set(r.json()["colunas"])


def test_ld_respeita_a_acl(client, db, documento):
    from indoc.permissions.models import UsuarioPerfil

    u = criar_usuario(db, "semld")
    db.query(UsuarioPerfil).filter(UsuarioPerfil.usuario_id == u.id).delete()
    db.commit()
    h = auth(token_de(client, "semld"))
    assert client.get("/ld", headers=h).json()["total"] == 0


def test_filtro_por_disciplina(client, db, h_comum, h_admin, hierarquia,
                               fluxo_inicial, documento):
    outro = enviar_documento(client, h_comum, hierarquia, nome="Elétrico")
    classificar(db, doc_de(db, documento), "MEC")
    classificar(db, doc_de(db, outro), "ELE")

    mec = item_por_codigo(db, SLUG_DISCIPLINA, "MEC").id
    r = client.get("/ld", headers=h_comum, params={"disciplina_id": mec})
    assert r.json()["total"] == 1
    assert r.json()["itens"][0]["disciplina"] == "Mecânica"


def test_filtro_apenas_atrasados(client, db, h_comum, hierarquia,
                                 fluxo_inicial, documento):
    no_prazo = enviar_documento(client, h_comum, hierarquia, nome="No prazo")
    classificar(db, doc_de(db, documento), prevista=date.today() - timedelta(days=5))
    classificar(db, doc_de(db, no_prazo), prevista=date.today() + timedelta(days=5))

    r = client.get("/ld", headers=h_comum, params={"apenas_atrasados": True})
    assert r.json()["total"] == 1
    assert r.json()["itens"][0]["dias_atraso"] == 5


def test_documento_entregue_nao_conta_como_atrasado(client, db, h_comum, documento):
    """Já entregue sai do filtro de atraso, mesmo tendo saído fora do prazo."""
    classificar(db, doc_de(db, documento),
                prevista=date.today() - timedelta(days=10),
                real=date.today() - timedelta(days=3))
    r = client.get("/ld", headers=h_comum, params={"apenas_atrasados": True})
    assert r.json()["total"] == 0


def test_atraso_da_entrega_e_medido_contra_a_data_real(db, documento):
    """Entregue com 7 dias de atraso continua mostrando 7, não o atraso de hoje."""
    doc = doc_de(db, documento)
    classificar(db, doc, prevista=date(2026, 1, 10), real=date(2026, 1, 17))
    assert service.dias_de_atraso(doc) == 7


def test_adiantamento_aparece_como_negativo(db, documento):
    """Entregar antes é informação útil — não é truncado em zero."""
    doc = doc_de(db, documento)
    classificar(db, doc, prevista=date(2026, 1, 10), real=date(2026, 1, 7))
    assert service.dias_de_atraso(doc) == -3


def test_sem_data_prevista_nao_ha_atraso(db, documento):
    assert service.dias_de_atraso(doc_de(db, documento)) is None


def test_ordenacao(client, db, h_comum, hierarquia, fluxo_inicial, documento):
    enviar_documento(client, h_comum, hierarquia, nome="AAA primeiro")
    asc = client.get("/ld", headers=h_comum,
                     params={"ordenar_por": "titulo"}).json()["itens"]
    desc = client.get("/ld", headers=h_comum,
                      params={"ordenar_por": "titulo", "descendente": True}).json()["itens"]
    assert asc[0]["titulo"] != desc[0]["titulo"]


# ────────────────────────── avanço (FASE 22) ──────────────────────────

def test_sem_peso_configurado_o_avanco_e_nulo(client, h_comum, documento):
    """Melhor não informar do que inventar um número."""
    r = client.get("/ld", headers=h_comum)
    assert r.json()["itens"][0]["avanco"] is None


def test_peso_por_atividade(client, db, h_admin, h_comum, documento, fluxo_inicial):
    client.put("/ld/pesos", headers=h_admin, json={"chave": "Elaboração", "peso": 30})
    r = client.get("/ld", headers=h_comum)
    assert r.json()["itens"][0]["avanco"] == 30


def test_peso_por_status_documental(client, db, h_admin, h_comum, documento):
    doc = doc_de(db, documento)
    doc.atividade_atual_id = None
    db.commit()
    client.put("/ld/pesos", headers=h_admin, json={"chave": "VIG", "peso": 80})
    r = client.get("/ld", headers=h_comum)
    assert r.json()["itens"][0]["avanco"] == 80


def test_peso_do_projeto_vence_o_global(client, db, h_admin, h_comum,
                                        documento, hierarquia, fluxo_inicial):
    client.put("/ld/pesos", headers=h_admin, json={"chave": "Elaboração", "peso": 10})
    client.put("/ld/pesos", headers=h_admin, json={
        "chave": "Elaboração", "peso": 55, "projeto_id": hierarquia["projeto_id"],
    })
    r = client.get("/ld", headers=h_comum,
                   params={"projeto_id": hierarquia["projeto_id"]})
    assert r.json()["itens"][0]["avanco"] == 55


def test_definir_peso_exige_manage_metadata(client, h_comum):
    r = client.put("/ld/pesos", headers=h_comum, json={"chave": "X", "peso": 50})
    assert r.status_code == 403


def test_peso_e_atualizado_nao_duplicado(client, db, h_admin):
    for valor in (10, 40):
        client.put("/ld/pesos", headers=h_admin, json={"chave": "Emitido", "peso": valor})
    linhas = db.query(PesoAvanco).filter(PesoAvanco.chave == "Emitido").all()
    assert len(linhas) == 1
    assert linhas[0].peso == 40


def test_peso_fora_do_intervalo_e_recusado(client, h_admin):
    assert client.put("/ld/pesos", headers=h_admin,
                      json={"chave": "X", "peso": 150}).status_code == 422


# ────────────────────────── congelamento ──────────────────────────

def test_criar_ld_exige_distribute(client, h_comum, h_admin):
    corpo = {"nome": "LD de Teste"}
    assert client.post("/ld/listas", headers=h_comum, json=corpo).status_code == 403
    assert client.post("/ld/listas", headers=h_admin, json=corpo).status_code == 201


def test_ld_nasce_em_rascunho(client, h_admin):
    r = client.post("/ld/listas", headers=h_admin, json={"nome": "Rascunho"})
    assert r.json()["status"] == "rascunho"
    assert r.json()["congelada"] is False


def test_rascunho_reaplica_os_filtros(client, db, h_admin, h_comum,
                                      documento, hierarquia, fluxo_inicial):
    lista = client.post("/ld/listas", headers=h_admin, json={
        "nome": "Viva", "filtros_json": {"projeto_id": hierarquia["projeto_id"]},
    }).json()

    assert client.get(f"/ld/listas/{lista['id']}", headers=h_admin).json()["total"] == 1

    enviar_documento(client, h_comum, hierarquia, nome="Chegou depois")
    # Rascunho acompanha a realidade.
    assert client.get(f"/ld/listas/{lista['id']}", headers=h_admin).json()["total"] == 2


def test_congelada_e_uma_fotografia(client, db, h_admin, h_comum,
                                    documento, hierarquia, fluxo_inicial):
    """O ponto de congelar: a LD que saiu continua mostrando o que mostrava."""
    lista = client.post("/ld/listas", headers=h_admin, json={
        "nome": "Emitida", "filtros_json": {"projeto_id": hierarquia["projeto_id"]},
    }).json()
    client.post(f"/ld/listas/{lista['id']}/congelar", headers=h_admin)

    enviar_documento(client, h_comum, hierarquia, nome="Chegou depois")

    congelada = client.get(f"/ld/listas/{lista['id']}", headers=h_admin).json()
    assert congelada["total"] == 1, "a fotografia não pode mudar"


def test_congelar_copia_os_valores(client, db, h_admin, documento, hierarquia):
    classificar(db, doc_de(db, documento), "TUB")
    lista = client.post("/ld/listas", headers=h_admin, json={"nome": "Cópia"}).json()
    client.post(f"/ld/listas/{lista['id']}/congelar", headers=h_admin)

    item = db.query(LDItem).filter(LDItem.lista_id == lista["id"]).first()
    assert item.disciplina == "Tubulação"

    # Mudar o documento depois não altera a linha congelada.
    classificar(db, doc_de(db, documento), "ELE")
    db.refresh(item)
    assert item.disciplina == "Tubulação"


def test_nao_congela_duas_vezes(client, h_admin, documento):
    lista = client.post("/ld/listas", headers=h_admin, json={"nome": "Uma vez"}).json()
    assert client.post(f"/ld/listas/{lista['id']}/congelar",
                       headers=h_admin).status_code == 200
    r = client.post(f"/ld/listas/{lista['id']}/congelar", headers=h_admin)
    assert r.status_code == 400
    assert "nova versão" in r.json()["detail"]


def test_nova_versao_preserva_a_anterior(client, db, h_admin, documento):
    lista = client.post("/ld/listas", headers=h_admin, json={"nome": "Versionada"}).json()
    client.post(f"/ld/listas/{lista['id']}/congelar", headers=h_admin)

    nova = client.post(f"/ld/listas/{lista['id']}/nova-versao", headers=h_admin).json()
    assert nova["versao"] == 2
    assert nova["origem_id"] == lista["id"]

    # A anterior continua existindo e congelada.
    anterior = db.query(ListaDocumentos).filter(
        ListaDocumentos.id == lista["id"]
    ).first()
    assert anterior.congelada is True


def test_congelada_nao_pode_ser_excluida(client, h_admin, documento):
    """É evidência do que foi distribuído."""
    lista = client.post("/ld/listas", headers=h_admin, json={"nome": "Emitida"}).json()
    client.post(f"/ld/listas/{lista['id']}/congelar", headers=h_admin)
    assert client.delete(f"/ld/listas/{lista['id']}",
                         headers=h_admin).status_code == 400


def test_rascunho_pode_ser_excluido(client, h_admin):
    lista = client.post("/ld/listas", headers=h_admin, json={"nome": "Descartável"}).json()
    assert client.delete(f"/ld/listas/{lista['id']}",
                         headers=h_admin).status_code == 200


def test_congelamento_e_auditado(client, db, h_admin, documento):
    from indoc.audit.models import AuditLog

    lista = client.post("/ld/listas", headers=h_admin, json={"nome": "Auditada"}).json()
    client.post(f"/ld/listas/{lista['id']}/congelar", headers=h_admin)

    registros = db.query(AuditLog).filter(
        AuditLog.entity_type == "lista_documentos"
    ).all()
    assert any("congelamento" in (r.metadata_json or "") for r in registros)


# ────────────────────────── exportação ──────────────────────────

def test_exportar_csv(client, h_comum, documento):
    r = client.get("/ld/exportar", headers=h_comum)
    assert r.status_code == 200
    assert "text/csv" in r.headers["content-type"]
    assert "attachment" in r.headers["content-disposition"]
    # BOM + separador ';': o Excel em pt-BR abre sem assistente de importação.
    assert r.text.startswith("﻿")
    assert ";" in r.text.splitlines()[0]


def test_exportar_escolhendo_colunas(client, h_comum, documento):
    r = client.get("/ld/exportar", headers=h_comum,
                   params={"colunas": "codigo,titulo"})
    cabecalho = r.text.lstrip("﻿").splitlines()[0]
    assert cabecalho == "codigo;titulo"


def test_exportacao_e_auditada(client, db, h_comum, documento):
    from indoc.audit.models import AuditLog

    client.get("/ld/exportar", headers=h_comum)
    assert db.query(AuditLog).filter(AuditLog.action == "exportacao").count() == 1


def test_coluna_desconhecida_e_ignorada(client, h_comum, documento):
    r = client.get("/ld/exportar", headers=h_comum,
                   params={"colunas": "codigo,inventada"})
    assert r.text.lstrip("﻿").splitlines()[0] == "codigo"


# ────────────────────────── visões salvas (FASE 45) ──────────────────────────

def test_salvar_e_listar_visao(client, h_comum):
    r = client.post("/visoes", headers=h_comum, json={
        "nome": "Mecânicos atrasados",
        "filtros_json": {"apenas_atrasados": True},
        "colunas_json": ["codigo", "titulo"],
    })
    assert r.status_code == 201
    assert client.get("/visoes", headers=h_comum).json()[0]["nome"] == "Mecânicos atrasados"


def test_visao_privada_nao_aparece_para_outro(client, db, h_comum):
    client.post("/visoes", headers=h_comum, json={"nome": "Só minha"})
    criar_usuario(db, "outro_usuario")
    h = auth(token_de(client, "outro_usuario"))
    assert client.get("/visoes", headers=h).json() == []


def test_visao_compartilhada_aparece_para_todos(client, db, h_comum):
    client.post("/visoes", headers=h_comum,
                json={"nome": "Da equipe", "compartilhada": True})
    criar_usuario(db, "colega")
    h = auth(token_de(client, "colega"))
    assert [v["nome"] for v in client.get("/visoes", headers=h).json()] == ["Da equipe"]


def test_salvar_com_mesmo_nome_atualiza(client, db, h_comum, comum):
    for ordem in ("codigo", "titulo"):
        client.post("/visoes", headers=h_comum,
                    json={"nome": "Minha visão", "ordenacao": ordem})
    visoes = db.query(SavedView).filter(SavedView.usuario_id == comum.id).all()
    assert len(visoes) == 1
    assert visoes[0].ordenacao == "titulo"


def test_so_o_dono_exclui_a_visao(client, db, h_comum, h_admin):
    vid = client.post("/visoes", headers=h_comum,
                      json={"nome": "Alheia", "compartilhada": True}).json()["id"]
    criar_usuario(db, "intruso")
    h = auth(token_de(client, "intruso"))
    assert client.delete(f"/visoes/{vid}", headers=h).status_code == 403
    # Admin pode, para limpar visão de quem saiu da empresa.
    assert client.delete(f"/visoes/{vid}", headers=h_admin).status_code == 200


def test_ld_exige_autenticacao(client):
    from conftest import sem_sessao

    assert sem_sessao(client).get("/ld").status_code == 401
