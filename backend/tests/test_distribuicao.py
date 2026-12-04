"""FASE 11 — matriz de distribuição documental."""
import pytest
from conftest import auth, criar_usuario, enviar_documento, token_de

import models
from indoc.distribution import service
from indoc.distribution.models import RegraDistribuicao
from indoc.permissions.models import ACLEntry, Grupo, UsuarioGrupo
from indoc.portal.models import OrganizacaoExterna
from indoc.taxonomy.models import TaxonomyItem
from indoc.taxonomy.service import item_por_codigo


def disciplina(db, codigo):
    return item_por_codigo(db, "disciplina", codigo)


def classificar(db, doc_id, codigo_disciplina):
    doc = db.get(models.Documento, doc_id)
    doc.disciplina_id = disciplina(db, codigo_disciplina).id
    db.commit()


def grupo_com(db, nome, *usuarios):
    g = Grupo(nome=nome)
    db.add(g)
    db.flush()
    for u in usuarios:
        db.add(UsuarioGrupo(usuario_id=u.id, grupo_id=g.id))
    db.commit()
    return g


def regra(client, headers, **dados):
    return client.post("/distribuicao/regras", headers=headers, json=dados)


def grd_com(client, headers, projeto_id, *doc_ids):
    grd = client.post("/grds", headers=headers, json={
        "projeto_id": projeto_id, "destino": "Cliente X",
    }).json()
    for doc_id in doc_ids:
        r = client.post(f"/grds/{grd['id']}/itens", headers=headers,
                        json={"documento_id": doc_id})
        assert r.status_code == 201, r.text
    return grd


# ────────────────────────── casamento ──────────────────────────

def test_criterio_vazio_casa_com_tudo():
    r = RegraDistribuicao(disciplina_id=None, tipo_documental_id=None)
    assert service.casa(r, set(), set())
    assert service.casa(r, {1, 2}, {3})


def test_regra_da_disciplina_pega_a_subdisciplina(db):
    """Quem recebe Elétrica recebe Elétrica / Alta Tensão — não o contrário."""
    eletrica = disciplina(db, "ELE")
    alta = TaxonomyItem(taxonomia_id=eletrica.taxonomia_id, codigo="ELE-AT",
                        nome="Alta Tensão", parent_id=eletrica.id)
    db.add(alta)
    db.commit()

    da_pai = RegraDistribuicao(disciplina_id=eletrica.id)
    da_filha = RegraDistribuicao(disciplina_id=alta.id)

    assert service.casa(da_pai, service.cadeia(alta), set())
    assert not service.casa(da_filha, service.cadeia(eletrica), set())


def test_documento_sem_disciplina_nao_casa_regra_de_disciplina(db):
    r = RegraDistribuicao(disciplina_id=disciplina(db, "MEC").id)
    assert not service.casa(r, service.cadeia(None), set())


# ────────────────────────── configuração ──────────────────────────

def test_configurar_exige_manage_metadata(client, h_comum, comum, hierarquia):
    r = regra(client, h_comum, projeto_id=hierarquia["projeto_id"],
              destinatario_tipo="usuario", destinatario_id=comum.id)
    assert r.status_code == 403


def test_item_de_outra_taxonomia_e_recusado(client, db, h_admin, comum, hierarquia):
    """A FK sozinha não impede gravar uma finalidade no campo disciplina."""
    finalidade = item_por_codigo(db, "finalidade", "APR")
    r = regra(client, h_admin, projeto_id=hierarquia["projeto_id"],
              disciplina_id=finalidade.id,
              destinatario_tipo="usuario", destinatario_id=comum.id)
    assert r.status_code == 400


@pytest.mark.parametrize("tipo,alvo", [("usuario", 9999), ("grupo", 9999), ("cargo", 1)])
def test_destinatario_invalido_e_recusado(client, h_admin, hierarquia, tipo, alvo):
    r = regra(client, h_admin, projeto_id=hierarquia["projeto_id"],
              destinatario_tipo=tipo, destinatario_id=alvo)
    assert r.status_code == 400


def test_linha_duplicada_e_recusada(client, h_admin, comum, hierarquia):
    dados = {"projeto_id": hierarquia["projeto_id"],
             "destinatario_tipo": "usuario", "destinatario_id": comum.id}
    assert regra(client, h_admin, **dados).status_code == 201
    assert regra(client, h_admin, **dados).status_code == 409


def test_criacao_e_auditada(client, db, h_admin, comum, hierarquia):
    from indoc.audit.models import AuditLog

    rid = regra(client, h_admin, projeto_id=hierarquia["projeto_id"],
                destinatario_tipo="usuario", destinatario_id=comum.id).json()["id"]
    log = db.query(AuditLog).filter(
        AuditLog.entity_type == "regra_distribuicao", AuditLog.entity_id == rid
    ).first()
    assert log is not None
    assert log.action == "criacao"


def test_saida_mostra_nomes_e_total_resolvido(client, db, h_admin, comum, hierarquia):
    g = grupo_com(db, "Mecânica", comum)
    r = regra(client, h_admin, projeto_id=hierarquia["projeto_id"],
              disciplina_id=disciplina(db, "MEC").id,
              destinatario_tipo="grupo", destinatario_id=g.id).json()
    assert r["destinatario"] == "Mecânica"
    assert r["disciplina"] == "Mecânica"
    assert r["total_usuarios"] == 1


def test_desativar_preserva_a_linha(client, h_admin, comum, hierarquia):
    rid = regra(client, h_admin, projeto_id=hierarquia["projeto_id"],
                destinatario_tipo="usuario", destinatario_id=comum.id).json()["id"]
    r = client.put(f"/distribuicao/regras/{rid}", headers=h_admin, json={"ativo": False})
    assert r.status_code == 200 and r.json()["ativo"] is False

    pid = hierarquia["projeto_id"]
    assert client.get(f"/distribuicao/regras?projeto_id={pid}",
                      headers=h_admin).json()["regras"] == []
    todas = client.get(f"/distribuicao/regras?projeto_id={pid}&incluir_inativas=true",
                       headers=h_admin).json()["regras"]
    assert [x["id"] for x in todas] == [rid]


def test_excluir(client, h_admin, comum, hierarquia):
    rid = regra(client, h_admin, projeto_id=hierarquia["projeto_id"],
                destinatario_tipo="usuario", destinatario_id=comum.id).json()["id"]
    assert client.delete(f"/distribuicao/regras/{rid}", headers=h_admin).status_code == 200
    assert client.delete(f"/distribuicao/regras/{rid}", headers=h_admin).status_code == 404


# ────────────────────────── projeto × global ──────────────────────────

def test_projeto_sem_matriz_herda_a_global(client, db, h_admin, comum, hierarquia):
    regra(client, h_admin, destinatario_tipo="usuario", destinatario_id=comum.id)
    pid = hierarquia["projeto_id"]

    r = client.get(f"/distribuicao/regras?projeto_id={pid}&efetiva=true",
                   headers=h_admin).json()
    assert r["herdada"] is True
    assert len(r["regras"]) == 1
    assert [x.id for x in service.regras_aplicaveis(db, pid)] == [r["regras"][0]["id"]]


def test_matriz_propria_substitui_a_global(client, db, h_admin, comum, hierarquia):
    """Somar as duas tornaria impossível tirar um destinatário global de um projeto."""
    outro = criar_usuario(db, "controle")
    regra(client, h_admin, destinatario_tipo="usuario", destinatario_id=outro.id)
    propria = regra(client, h_admin, projeto_id=hierarquia["projeto_id"],
                    destinatario_tipo="usuario", destinatario_id=comum.id).json()

    aplicaveis = service.regras_aplicaveis(db, hierarquia["projeto_id"])
    assert [r.id for r in aplicaveis] == [propria["id"]]

    r = client.get(f"/distribuicao/regras?projeto_id={hierarquia['projeto_id']}&efetiva=true",
                   headers=h_admin).json()
    assert r["herdada"] is False


def test_linha_propria_inativa_continua_visivel_para_reativar(client, db, h_admin,
                                                            comum, hierarquia):
    """Só com linhas próprias inativas o projeto usa a global — mas as dele
    precisam continuar na tela, senão não haveria como reativá-las."""
    outro = criar_usuario(db, "controle")
    glob = regra(client, h_admin, destinatario_tipo="usuario",
                 destinatario_id=outro.id).json()
    pid = hierarquia["projeto_id"]
    propria = regra(client, h_admin, projeto_id=pid, destinatario_tipo="usuario",
                    destinatario_id=comum.id).json()
    client.put(f"/distribuicao/regras/{propria['id']}", headers=h_admin,
               json={"ativo": False})

    assert [r.id for r in service.regras_aplicaveis(db, pid)] == [glob["id"]]

    r = client.get(f"/distribuicao/regras?projeto_id={pid}&efetiva=true"
                   "&incluir_inativas=true", headers=h_admin).json()
    assert r["herdada"] is True
    assert [x["id"] for x in r["regras"]] == [glob["id"], propria["id"]]


# ────────────────────────── resolução ──────────────────────────

def test_grupo_e_resolvido_na_hora_da_distribuicao(client, db, h_admin, h_comum,
                                                    hierarquia, fluxo_inicial):
    """Quem entrou no grupo depois da regra recebe."""
    doc = enviar_documento(client, h_comum, hierarquia)
    classificar(db, doc["id"], "MEC")
    g = grupo_com(db, "Mecânica")
    regra(client, h_admin, projeto_id=hierarquia["projeto_id"],
          disciplina_id=disciplina(db, "MEC").id,
          destinatario_tipo="grupo", destinatario_id=g.id)

    novato = criar_usuario(db, "novato")
    db.add(UsuarioGrupo(usuario_id=novato.id, grupo_id=g.id))
    db.commit()

    grd = grd_com(client, h_admin, hierarquia["projeto_id"], doc["id"])
    sugestoes = client.get(f"/grds/{grd['id']}/distribuicao", headers=h_admin).json()
    assert [s["usuario"] for s in sugestoes] == ["novato"]


def test_grupo_inativo_nao_entrega_a_ninguem(db, comum):
    g = grupo_com(db, "Suspenso", comum)
    g.ativo = False
    db.commit()
    r = RegraDistribuicao(destinatario_tipo="grupo", destinatario_id=g.id)
    assert service.usuarios_da_regra(db, r) == []


def test_usuario_inativo_nao_e_sugerido(db, comum):
    comum.is_active = False
    db.commit()
    r = RegraDistribuicao(destinatario_tipo="usuario", destinatario_id=comum.id)
    assert service.usuarios_da_regra(db, r) == []


# ────────────────────────── aplicação na GRD ──────────────────────────

@pytest.fixture
def cenario(client, db, h_admin, h_comum, hierarquia, fluxo_inicial):
    """O exemplo do plano: Mecânica → grupo Mecânica + Controle; Elétrica → Elétrica."""
    mec_doc = enviar_documento(client, h_comum, hierarquia, nome="Bomba")
    ele_doc = enviar_documento(client, h_comum, hierarquia, nome="Unifilar")
    classificar(db, mec_doc["id"], "MEC")
    classificar(db, ele_doc["id"], "ELE")

    ana, bia, caio = (criar_usuario(db, n) for n in ("ana", "bia", "caio"))
    mecanica = grupo_com(db, "Eng. Mecânica", ana)
    eletrica = grupo_com(db, "Eng. Elétrica", bia)
    pid = hierarquia["projeto_id"]

    for dados in (
        {"disciplina_id": disciplina(db, "MEC").id,
         "destinatario_tipo": "grupo", "destinatario_id": mecanica.id},
        {"disciplina_id": disciplina(db, "ELE").id,
         "destinatario_tipo": "grupo", "destinatario_id": eletrica.id},
        # Controle documental recebe tudo: critério vazio.
        {"destinatario_tipo": "usuario", "destinatario_id": caio.id},
    ):
        assert regra(client, h_admin, projeto_id=pid, **dados).status_code == 201

    return {"mec": mec_doc["id"], "ele": ele_doc["id"], "pid": pid,
            "ana": ana, "bia": bia, "caio": caio}


def test_sugere_por_disciplina(client, h_admin, cenario):
    grd = grd_com(client, h_admin, cenario["pid"], cenario["mec"])
    nomes = [s["usuario"] for s in
             client.get(f"/grds/{grd['id']}/distribuicao", headers=h_admin).json()]
    assert nomes == ["ana", "caio"]


def test_usuario_em_duas_regras_aparece_uma_vez(client, h_admin, cenario):
    grd = grd_com(client, h_admin, cenario["pid"], cenario["mec"], cenario["ele"])
    sugestoes = client.get(f"/grds/{grd['id']}/distribuicao", headers=h_admin).json()
    assert [s["usuario"] for s in sugestoes] == ["ana", "bia", "caio"]

    caio = next(s for s in sugestoes if s["usuario"] == "caio")
    assert sorted(caio["documentos"]) == sorted([cenario["mec"], cenario["ele"]])
    assert len(caio["motivos"]) == 1


def test_aplicar_inclui_destinatarios(client, h_admin, cenario):
    grd = grd_com(client, h_admin, cenario["pid"], cenario["mec"])
    r = client.post(f"/grds/{grd['id']}/distribuicao", headers=h_admin)
    assert r.status_code == 200
    assert sorted(r.json()["adicionados"]) == ["ana", "caio"]

    detalhe = client.get(f"/grds/{grd['id']}", headers=h_admin).json()
    assert sorted(d["usuario"] for d in detalhe["destinatarios"]) == ["ana", "caio"]


def test_aplicar_duas_vezes_nao_duplica(client, h_admin, cenario):
    grd = grd_com(client, h_admin, cenario["pid"], cenario["mec"])
    client.post(f"/grds/{grd['id']}/distribuicao", headers=h_admin)
    r = client.post(f"/grds/{grd['id']}/distribuicao", headers=h_admin)
    assert r.json()["adicionados"] == []

    detalhe = client.get(f"/grds/{grd['id']}", headers=h_admin).json()
    assert len(detalhe["destinatarios"]) == 2


def test_aplicar_nao_remove_quem_foi_incluido_a_mao(client, db, h_admin, cenario):
    extra = criar_usuario(db, "extra")
    grd = grd_com(client, h_admin, cenario["pid"], cenario["mec"])
    client.post(f"/grds/{grd['id']}/destinatarios", headers=h_admin,
                json={"usuario_id": extra.id})
    client.post(f"/grds/{grd['id']}/distribuicao", headers=h_admin)

    detalhe = client.get(f"/grds/{grd['id']}", headers=h_admin).json()
    assert sorted(d["usuario"] for d in detalhe["destinatarios"]) == ["ana", "caio", "extra"]


def test_quem_nao_le_o_documento_fica_de_fora(client, db, h_admin, cenario):
    """Uma GRD que o destinatário não consegue abrir não serve a ninguém."""
    db.add(ACLEntry(subject_type="usuario", subject_id=cenario["ana"].id,
                    resource_type="documento", resource_id=cenario["mec"],
                    permission="read", allow=False))
    db.commit()

    grd = grd_com(client, h_admin, cenario["pid"], cenario["mec"])
    sugestoes = client.get(f"/grds/{grd['id']}/distribuicao", headers=h_admin).json()
    ana = next(s for s in sugestoes if s["usuario"] == "ana")
    assert ana["tem_acesso"] is False
    assert ana["sem_acesso"] == [cenario["mec"]]

    r = client.post(f"/grds/{grd['id']}/distribuicao", headers=h_admin).json()
    assert r["adicionados"] == ["caio"]
    assert [s["usuario"] for s in r["ignorados"]] == ["ana"]


def test_organizacao_sem_acesso_ao_projeto_fica_de_fora(client, db, h_admin, cenario):
    """Usuário externo sem liberação no portal não lê o projeto."""
    org = OrganizacaoExterna(nome="Cliente X", tipo="cliente")
    db.add(org)
    db.flush()
    externo = criar_usuario(db, "cliente1")
    externo.organizacao_externa_id = org.id
    db.commit()

    regra(client, h_admin, projeto_id=cenario["pid"],
          destinatario_tipo="organizacao", destinatario_id=org.id)

    grd = grd_com(client, h_admin, cenario["pid"], cenario["mec"])
    sugestoes = client.get(f"/grds/{grd['id']}/distribuicao", headers=h_admin).json()
    cliente = next(s for s in sugestoes if s["usuario"] == "cliente1")
    assert cliente["externo"] is True
    assert cliente["tem_acesso"] is False


def test_aplicar_em_grd_emitida_e_recusado(client, h_admin, cenario):
    grd = grd_com(client, h_admin, cenario["pid"], cenario["mec"])
    assert client.post(f"/grds/{grd['id']}/emitir", headers=h_admin).status_code == 200
    r = client.post(f"/grds/{grd['id']}/distribuicao", headers=h_admin)
    assert r.status_code == 400


def test_sugestao_exige_distribute(client, db, cenario, h_admin):
    consulta = criar_usuario(db, "leitor")
    db.add(ACLEntry(subject_type="usuario", subject_id=consulta.id,
                    resource_type="projeto", resource_id=cenario["pid"],
                    permission="distribute", allow=False))
    db.commit()
    h = auth(token_de(client, "leitor"))
    grd = grd_com(client, h_admin, cenario["pid"], cenario["mec"])
    assert client.get(f"/grds/{grd['id']}/distribuicao", headers=h).status_code == 403


def test_sugestao_avulsa_ignora_documento_de_outro_projeto(client, h_admin, cenario):
    r = client.get("/distribuicao/sugestao", headers=h_admin, params={
        "projeto_id": cenario["pid"] + 999, "documento_id": [cenario["mec"]],
    })
    assert r.status_code == 200
    assert r.json() == []

    r = client.get("/distribuicao/sugestao", headers=h_admin, params={
        "projeto_id": cenario["pid"], "documento_id": [cenario["ele"]],
    })
    assert [s["usuario"] for s in r.json()] == ["bia", "caio"]


# ────────────────────────── destinatários avulsos ──────────────────────────

def test_incluir_e_remover_destinatario_no_rascunho(client, db, h_admin, hierarquia):
    u = criar_usuario(db, "avulso")
    grd = client.post("/grds", headers=h_admin, json={
        "projeto_id": hierarquia["projeto_id"], "destino": "X"}).json()

    r = client.post(f"/grds/{grd['id']}/destinatarios", headers=h_admin,
                    json={"usuario_id": u.id})
    assert r.status_code == 201
    dest_id = r.json()["id"]

    dup = client.post(f"/grds/{grd['id']}/destinatarios", headers=h_admin,
                      json={"usuario_id": u.id})
    assert dup.status_code == 409

    r = client.delete(f"/grds/{grd['id']}/destinatarios/{dest_id}", headers=h_admin)
    assert r.status_code == 200
    assert client.get(f"/grds/{grd['id']}", headers=h_admin).json()["destinatarios"] == []


def test_destinatario_nao_muda_depois_de_emitida(client, db, h_admin, h_comum,
                                                 hierarquia, fluxo_inicial):
    doc = enviar_documento(client, h_comum, hierarquia)
    u = criar_usuario(db, "tarde")
    grd = grd_com(client, h_admin, hierarquia["projeto_id"], doc["id"])
    client.post(f"/grds/{grd['id']}/emitir", headers=h_admin)

    r = client.post(f"/grds/{grd['id']}/destinatarios", headers=h_admin,
                    json={"usuario_id": u.id})
    assert r.status_code == 400
