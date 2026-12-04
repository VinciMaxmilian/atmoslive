"""FASE 10 — editor visual: grafo, diagnóstico estrutural, layout e edição de transição."""
import json
from types import SimpleNamespace as NS

from indoc.workflow import grafo


def no(id_, tipo="atividade", ordem=None, nome=None):
    return NS(id=id_, tipo=tipo, ordem=id_ if ordem is None else ordem, nome=nome or f"N{id_}")


def seta(origem, destino, acao="aprovado", condicao=None, id_=None):
    return NS(id=id_, atividade_origem_id=origem, atividade_destino_id=destino,
              acao=acao, condicao_json=condicao)


def codigos(problemas):
    return sorted(p.codigo for p in problemas)


# ────────────────────────── diagnóstico (puro) ──────────────────────────

def test_fluxo_bem_formado_nao_tem_problemas():
    nos = [no(1, "inicio"), no(2), no(3, "fim")]
    setas = [seta(1, 2), seta(2, 3), seta(2, 1, "reprovado")]
    assert grafo.analisar(nos, setas) == []


def test_fluxo_vazio_avisa():
    assert codigos(grafo.analisar([], [])) == ["fluxo_vazio"]


def test_no_sem_saida_e_aviso():
    problemas = grafo.analisar([no(1), no(2)], [seta(1, 2)])
    assert [(p.codigo, p.nivel, p.atividade_id) for p in problemas] == [
        ("sem_saida", "aviso", 2)
    ]


def test_fim_com_saida_e_aviso():
    problemas = grafo.analisar([no(1), no(2, "fim")], [seta(1, 2), seta(2, 1)])
    assert codigos(problemas) == ["fim_com_saida"]


def test_dois_inicios_e_erro():
    problemas = grafo.analisar([no(1, "inicio"), no(2, "inicio"), no(3, "fim")],
                               [seta(1, 3), seta(2, 3)])
    erro = [p for p in problemas if p.codigo == "varios_inicios"]
    assert len(erro) == 1 and erro[0].nivel == "erro" and erro[0].atividade_id == 2


def test_inicio_que_nao_e_o_primeiro_por_ordem_avisa():
    """O motor entra pela menor ordem, não pelo rótulo."""
    problemas = grafo.analisar([no(1, ordem=1), no(2, "inicio", ordem=5), no(3, "fim")],
                               [seta(1, 3), seta(2, 1)])
    assert "inicio_fora_de_ordem" in codigos(problemas)


def test_no_inalcancavel_e_aviso():
    problemas = grafo.analisar([no(1), no(2, "fim"), no(3, "fim")], [seta(1, 2)])
    assert [(p.codigo, p.atividade_id) for p in problemas] == [("inalcancavel", 3)]


def test_entrada_de_outro_fluxo_conta_para_o_alcance():
    externa = seta(99, 3)
    problemas = grafo.analisar([no(1), no(2, "fim"), no(3, "fim")], [seta(1, 2)], [externa])
    assert problemas == []


def test_automatico_sem_saida_automatica_e_erro():
    """O motor só atravessa pela ação 'automatico' — outra ação trava o documento."""
    problemas = grafo.analisar([no(1), no(2, "decisao"), no(3, "fim")],
                               [seta(1, 2), seta(2, 3, "aprovado")])
    erro = [p for p in problemas if p.codigo == "automatico_sem_saida_automatica"]
    assert erro and erro[0].nivel == "erro"


def test_automatico_so_com_condicoes_avisa_falta_de_padrao():
    cond = {"campo": "disciplina", "op": "==", "valor": "MEC"}
    problemas = grafo.analisar(
        [no(1), no(2, "decisao"), no(3, "fim")],
        [seta(1, 2), seta(2, 3, "automatico", cond)],
    )
    assert codigos(problemas) == ["automatico_sem_padrao"]

    com_padrao = grafo.analisar(
        [no(1), no(2, "decisao"), no(3, "fim")],
        [seta(1, 2), seta(2, 3, "automatico", cond), seta(2, 3, "automatico")],
    )
    assert com_padrao == []


def test_ciclo_de_nos_automaticos_e_erro():
    problemas = grafo.analisar(
        [no(1), no(2, "gateway"), no(3, "decisao")],
        [seta(1, 2), seta(2, 3, "automatico"), seta(3, 2, "automatico")],
    )
    ciclo = sorted(p.atividade_id for p in problemas if p.codigo == "ciclo_automatico")
    assert ciclo == [2, 3]


# ────────────────────────── API ──────────────────────────

def test_grafo_devolve_nos_transicoes_e_problemas(client, h_admin, fluxo_inicial):
    r = client.get(f"/workflow/fluxos/{fluxo_inicial['fluxo_id']}/grafo", headers=h_admin)
    assert r.status_code == 200
    corpo = r.json()
    assert [n["nome"] for n in corpo["nos"]] == ["Elaboração", "Aprovação"]
    assert len(corpo["transicoes"]) == 2
    assert corpo["problemas"] == []


def test_grafo_aponta_no_solto(client, h_admin, fluxo_inicial):
    solto = client.post("/workflow/atividades", headers=h_admin, json={
        "nome": "Solto", "fluxo_id": fluxo_inicial["fluxo_id"], "ordem": 9,
    }).json()
    corpo = client.get(f"/workflow/fluxos/{fluxo_inicial['fluxo_id']}/grafo",
                       headers=h_admin).json()
    do_solto = {p["codigo"] for p in corpo["problemas"] if p["atividade_id"] == solto["id"]}
    assert do_solto == {"sem_saida", "inalcancavel"}


def test_grafo_de_fluxo_inexistente(client, h_admin):
    assert client.get("/workflow/fluxos/999/grafo", headers=h_admin).status_code == 404


def test_layout_grava_posicoes(client, h_admin, fluxo_inicial):
    fid = fluxo_inicial["fluxo_id"]
    r = client.put(f"/workflow/fluxos/{fid}/layout", headers=h_admin, json={"posicoes": [
        {"id": fluxo_inicial["elaboracao_id"], "x": 10, "y": 20},
        {"id": fluxo_inicial["aprovacao_id"], "x": 300, "y": 20},
    ]})
    assert r.status_code == 200
    nos = client.get(f"/workflow/fluxos/{fid}/grafo", headers=h_admin).json()["nos"]
    assert [(n["pos_x"], n["pos_y"]) for n in nos] == [(10, 20), (300, 20)]


def test_layout_recusa_no_de_outro_fluxo(client, h_admin, fluxo_inicial):
    outro = client.post("/workflow/fluxos", headers=h_admin, json={"nome": "B"}).json()
    r = client.put(f"/workflow/fluxos/{outro['id']}/layout", headers=h_admin, json={
        "posicoes": [{"id": fluxo_inicial["elaboracao_id"], "x": 1, "y": 1}]})
    assert r.status_code == 400


def test_layout_exige_manage_workflow(client, h_comum, fluxo_inicial):
    r = client.put(f"/workflow/fluxos/{fluxo_inicial['fluxo_id']}/layout", headers=h_comum,
                   json={"posicoes": []})
    assert r.status_code == 403


def test_criar_no_com_posicao(client, h_admin, fluxo_inicial):
    r = client.post("/workflow/atividades", headers=h_admin, json={
        "nome": "Posicionado", "fluxo_id": fluxo_inicial["fluxo_id"], "pos_x": 5, "pos_y": 7,
    })
    assert (r.json()["pos_x"], r.json()["pos_y"]) == (5, 7)


def _transicao(client, h, origem, acao):
    return next(t for t in client.get("/workflow/transicoes", headers=h).json()
                if t["atividade_origem_id"] == origem and t["acao"] == acao)


def test_editar_transicao_no_lugar(client, h_admin, fluxo_inicial):
    """Trocar a ação é editar a seta, não criar uma segunda."""
    t = _transicao(client, h_admin, fluxo_inicial["elaboracao_id"], "aprovado")
    r = client.put(f"/workflow/transicoes/{t['id']}", headers=h_admin,
                   json={"acao": "enviado", "nome": "Enviar para aprovação"})
    assert r.status_code == 200
    assert r.json()["acao"] == "enviado"

    todas = client.get("/workflow/transicoes", headers=h_admin).json()
    assert len(todas) == 2
    assert {x["acao"] for x in todas} == {"enviado", "reprovado"}


def test_editar_transicao_valida_condicao(client, h_admin, fluxo_inicial):
    t = _transicao(client, h_admin, fluxo_inicial["elaboracao_id"], "aprovado")
    r = client.put(f"/workflow/transicoes/{t['id']}", headers=h_admin,
                   json={"condicao_json": {"op": "eval", "valor": "__import__('os')"}})
    assert r.status_code == 400


def test_editar_transicao_recusa_colisao(client, h_admin, fluxo_inicial):
    elab = fluxo_inicial["elaboracao_id"]
    client.post("/workflow/transicoes", headers=h_admin, json={
        "atividade_origem_id": elab, "acao": "reprovado",
        "atividade_destino_id": elab, "prioridade": 100,
    })
    t = _transicao(client, h_admin, elab, "aprovado")
    r = client.put(f"/workflow/transicoes/{t['id']}", headers=h_admin, json={"acao": "reprovado"})
    assert r.status_code == 409


def test_editar_transicao_e_auditado(client, db, h_admin, fluxo_inicial):
    from indoc.audit.models import AuditLog

    t = _transicao(client, h_admin, fluxo_inicial["elaboracao_id"], "aprovado")
    client.put(f"/workflow/transicoes/{t['id']}", headers=h_admin, json={"prioridade": 10})
    log = db.query(AuditLog).filter(AuditLog.entity_type == "transicao",
                                    AuditLog.entity_id == t["id"]).first()
    assert log is not None and log.action == "alteracao_workflow"
    assert json.loads(log.before_json)["prioridade"] == 100
    assert json.loads(log.after_json)["prioridade"] == 10


def test_editar_transicao_exige_manage_workflow(client, h_admin, h_comum, fluxo_inicial):
    t = _transicao(client, h_admin, fluxo_inicial["elaboracao_id"], "aprovado")
    r = client.put(f"/workflow/transicoes/{t['id']}", headers=h_comum, json={"nome": "x"})
    assert r.status_code == 403
