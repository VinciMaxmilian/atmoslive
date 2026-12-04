"""Templates de projeto (FASE 81).

Guarda: o template leva a configuração do projeto-modelo e a reproduz num
projeto novo com os ids certos; aplicar é idempotente e auditado; aplicar em
projeto que já tem configuração não sobrescreve; fluxo e item de taxonomia são
garantidos pelo nome/código, sem duplicar.
"""
import pytest

from indoc.audit.models import AuditLog
from indoc.coding.models import TemplateCodigo
from indoc.configversions.models import ConfigVersao
from indoc.distribution.models import RegraDistribuicao
from indoc.engineering.models import Handover, HandoverRequisito
from indoc.permissions.models import ACLEntry
from indoc.projtemplates.models import TemplateProjeto
from indoc.taxonomy.models import Taxonomy, TaxonomyItem
from indoc.workflow.models import Atividade, ConfigTransicao, Fluxo


@pytest.fixture
def modelo(client, db, h_admin, comum, hierarquia, fluxo_inicial):
    """Projeto 'Ponte' configurado: codificação, matriz com disciplina, ACL
    de grupo, handover com requisito por disciplina e uma LD."""
    pid = hierarquia["projeto_id"]
    item = client.post("/taxonomias/disciplina/itens", headers=h_admin,
                       json={"codigo": "TPL", "nome": "Disciplina do template"}).json()
    r = client.post("/codificacao/templates", headers=h_admin, json={
        "nome": "Ponte", "template": "{empresa}-{projeto}-{seq}", "escopo": "projeto",
        "escopo_id": pid})
    assert r.status_code == 201, r.text
    r = client.post("/distribuicao/regras", headers=h_admin, json={
        "projeto_id": pid, "disciplina_id": item["id"],
        "destinatario_tipo": "usuario", "destinatario_id": comum.id})
    assert r.status_code == 201, r.text
    grupo = client.post("/permissoes/grupos", json={"nome": "Equipe EPC"}, headers=h_admin).json()
    r = client.post("/permissoes/acl", headers=h_admin, json={
        "subject_type": "grupo", "subject_id": grupo["id"], "resource_type": "projeto",
        "resource_id": pid, "permission": "read"})
    assert r.status_code == 201, r.text
    h = client.post("/engenharia/handovers", headers=h_admin,
                    json={"projeto_id": pid, "nome": "Entrega ao cliente"}).json()
    r = client.post(f"/engenharia/handovers/{h['id']}/requisitos", headers=h_admin,
                    json={"descricao": "Desenhos da disciplina", "disciplina_id": item["id"],
                          "quantidade_minima": 2})
    assert r.status_code == 201, r.text

    r = client.post("/templates-projeto", headers=h_admin, json={
        "nome": "Projeto EPC", "descricao": "Modelo", "projeto_id": pid,
        "fluxo_ids": [fluxo_inicial["fluxo_id"]]})
    assert r.status_code == 201, r.text
    return {"template": r.json(), "item": item, "grupo": grupo, **hierarquia, **fluxo_inicial}


def aplicar(client, h, tid, **corpo):
    return client.post(f"/templates-projeto/{tid}/aplicar", headers=h, json=corpo)


def test_salvar_resume_o_conteudo(modelo):
    resumo = modelo["template"]["resumo"]
    assert resumo["escopos"] == {"codificacao": 1, "distribuicao": 1}
    assert resumo["acl"] == 1 and resumo["handover"] == 1
    assert resumo["fluxos"] == ["Padrão"]
    assert resumo["itens_taxonomia"] == 1


def test_aplicar_cria_projeto_com_a_configuracao(client, db, h_admin, modelo):
    r = aplicar(client, h_admin, modelo["template"]["id"], nome="Ponte 2", codigo="P2",
                area_id=modelo["area_id"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ja_aplicado"] is False and body["projeto"] == "Ponte 2"
    novo = body["projeto_id"]
    assert novo != modelo["projeto_id"]

    regra = db.query(RegraDistribuicao).filter(RegraDistribuicao.projeto_id == novo).one()
    assert regra.disciplina_id == modelo["item"]["id"]
    cod = db.query(TemplateCodigo).filter(TemplateCodigo.escopo == "projeto",
                                          TemplateCodigo.escopo_id == novo).one()
    assert cod.template == "{empresa}-{projeto}-{seq}"
    assert db.query(ACLEntry).filter(ACLEntry.resource_type == "projeto",
                                     ACLEntry.resource_id == novo,
                                     ACLEntry.subject_id == modelo["grupo"]["id"]).count() == 1
    ho = db.query(Handover).filter(Handover.projeto_id == novo).one()
    [req] = db.query(HandoverRequisito).filter(HandoverRequisito.handover_id == ho.id).all()
    assert req.disciplina_id == modelo["item"]["id"] and req.quantidade_minima == 2
    # Fluxo de mesmo nome já existe: reaproveitado, não duplicado.
    assert body["resumo"]["fluxos"] == [{"nome": "Padrão", "id": modelo["fluxo_id"],
                                         "situacao": "reaproveitado"}]
    assert db.query(Fluxo).count() == 1

    # A configuração clonada nasce versionada, com origem "template" (FASE 82).
    v = db.query(ConfigVersao).filter(ConfigVersao.escopo == "distribuicao",
                                      ConfigVersao.chave == novo).one()
    assert v.origem == "template"
    log = db.query(AuditLog).filter(AuditLog.entity_type == "template_projeto",
                                    AuditLog.project_id == novo).one()
    assert '"projeto_criado": true' in log.after_json


def test_aplicar_de_novo_e_idempotente(client, db, h_admin, modelo):
    corpo = {"nome": "Ponte 2", "area_id": modelo["area_id"]}
    primeiro = aplicar(client, h_admin, modelo["template"]["id"], **corpo).json()
    segundo = aplicar(client, h_admin, modelo["template"]["id"], **corpo)
    assert segundo.status_code == 200
    assert segundo.json()["ja_aplicado"] is True
    assert segundo.json()["projeto_id"] == primeiro["projeto_id"]
    por_id = aplicar(client, h_admin, modelo["template"]["id"], projeto_id=primeiro["projeto_id"])
    assert por_id.json()["ja_aplicado"] is True
    assert db.query(RegraDistribuicao).filter(
        RegraDistribuicao.projeto_id == primeiro["projeto_id"]).count() == 1


def test_nome_de_projeto_existente_sem_aplicacao_e_conflito(client, h_admin, modelo):
    r = aplicar(client, h_admin, modelo["template"]["id"], nome="Ponte", area_id=modelo["area_id"])
    assert r.status_code == 409


def test_projeto_existente_mantem_o_que_ja_tem(client, db, h_admin, comum, modelo):
    proj = client.post("/hierarquia/projetos", headers=h_admin,
                       json={"nome": "Existente", "area_id": modelo["area_id"]}).json()
    client.post("/distribuicao/regras", headers=h_admin, json={
        "projeto_id": proj["id"], "destinatario_tipo": "usuario", "destinatario_id": comum.id,
        "observacao": "própria"})
    r = aplicar(client, h_admin, modelo["template"]["id"], projeto_id=proj["id"])
    assert r.status_code == 200, r.text
    assert r.json()["resumo"]["escopos"]["distribuicao"] == "mantido"
    assert r.json()["resumo"]["escopos"]["codificacao"] == 1
    [regra] = db.query(RegraDistribuicao).filter(RegraDistribuicao.projeto_id == proj["id"]).all()
    assert regra.observacao == "própria"


def test_fluxo_ausente_e_criado_da_fotografia(client, db, h_admin, modelo):
    db.query(Fluxo).filter(Fluxo.id == modelo["fluxo_id"]).update({Fluxo.nome: "Renomeado"})
    db.commit()
    r = aplicar(client, h_admin, modelo["template"]["id"], nome="Ponte 3", area_id=modelo["area_id"])
    assert r.status_code == 200, r.text
    [f] = r.json()["resumo"]["fluxos"]
    assert f["situacao"] == "criado"
    novo = db.get(Fluxo, f["id"])
    assert novo.nome == "Padrão" and novo.numero == 1
    ativs = db.query(Atividade).filter(Atividade.fluxo_id == novo.id).all()
    assert {a.nome for a in ativs} == {"Elaboração", "Aprovação"}
    ids = {a.id for a in ativs}
    trans = db.query(ConfigTransicao).filter(ConfigTransicao.atividade_origem_id.in_(ids)).all()
    assert len(trans) == 2 and all(t.atividade_destino_id in ids for t in trans)


def test_item_de_taxonomia_ausente_e_criado(client, db, h_admin, modelo):
    t = db.get(TemplateProjeto, modelo["template"]["id"])
    conteudo = dict(t.conteudo_json)
    [(antigo, info)] = conteudo["taxonomia"].items()
    conteudo["taxonomia"] = {antigo: {**info, "codigo": "NOVO", "nome": "Nova"}}
    t.conteudo_json = conteudo
    db.commit()
    r = aplicar(client, h_admin, t.id, nome="Ponte 4", area_id=modelo["area_id"])
    assert r.status_code == 200, r.text
    assert r.json()["resumo"]["taxonomia_criados"] == ["disciplina:NOVO"]
    disc = db.query(Taxonomy).filter(Taxonomy.slug == "disciplina").one()
    item = db.query(TaxonomyItem).filter(TaxonomyItem.taxonomia_id == disc.id,
                                         TaxonomyItem.codigo == "NOVO").one()
    regra = db.query(RegraDistribuicao).filter(
        RegraDistribuicao.projeto_id == r.json()["projeto_id"]).one()
    assert regra.disciplina_id == item.id


def test_template_desativado_e_so_admin(client, h_admin, h_comum, modelo):
    tid = modelo["template"]["id"]
    assert client.get("/templates-projeto", headers=h_comum).status_code == 403
    assert aplicar(client, h_comum, tid, nome="X", area_id=modelo["area_id"]).status_code == 403
    client.put(f"/templates-projeto/{tid}", headers=h_admin, json={"ativo": False})
    assert client.get("/templates-projeto", headers=h_admin).json() == []
    assert aplicar(client, h_admin, tid, nome="X", area_id=modelo["area_id"]).status_code == 409


def test_atualizar_fotografa_de_novo(client, h_admin, comum, modelo):
    tid = modelo["template"]["id"]
    client.post("/distribuicao/regras", headers=h_admin, json={
        "projeto_id": modelo["projeto_id"], "destinatario_tipo": "usuario",
        "destinatario_id": comum.id})
    r = client.post(f"/templates-projeto/{tid}/atualizar", headers=h_admin, json={})
    assert r.status_code == 200, r.text
    assert r.json()["resumo"]["escopos"]["distribuicao"] == 2
    assert r.json()["resumo"]["fluxos"] == ["Padrão"]
