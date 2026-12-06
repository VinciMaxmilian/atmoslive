"""O que só existe com mais de um módulo: pasta da pessoa, alerta de
vencimento, busca única, painel e o atendimento lendo o Documentos."""
from datetime import date, timedelta

import pytest
from atmos_util import usuario_com_perfis
from conftest import enviar_documento
from test_atmos_atendimento import IAFalsa, evo

from atmos.atendimento import canais
from atmos.integracoes import vencimentos
from indoc.ai import provedores
from indoc.collab.models import Notification
from indoc.permissions.models import ACLEntry


@pytest.fixture
def maria(client, h_admin):
    return client.post("/pessoas", headers=h_admin, json={"nome": "Maria Operadora",
                                                          "telefone": "11988887777"}).json()


def test_pasta_da_pessoa_no_documentos(client, db, h_admin, maria, fluxo_inicial):
    r = client.post(f"/pessoas/{maria['id']}/pasta", headers=h_admin)
    assert r.status_code == 200, r.text
    pasta = r.json()
    assert client.post(f"/pessoas/{maria['id']}/pasta", headers=h_admin).json()["projeto_id"] == pasta["projeto_id"]

    destino = {k: pasta[k] for k in ("ambiente_id", "area_id", "projeto_id", "tipo_documento_id")}
    doc = enviar_documento(client, h_admin, destino, nome="ASO admissional")
    lista = client.get(f"/pessoas/{maria['id']}/pasta", headers=h_admin).json()
    assert [d["id"] for d in lista["documentos"]] == [doc["id"]]

    # validade/tipo na ficha apontando para o documento da pasta
    r = client.post(f"/pessoas/{maria['id']}/documentos", headers=h_admin,
                    json={"tipo": "ASO", "valido_ate": "2030-01-01", "documento_id": doc["id"]})
    assert r.status_code == 201 and r.json()["documento_id"] == doc["id"]

    # documento de fora da pasta não pode ser ligado
    outra = client.post("/pessoas", headers=h_admin, json={"nome": "Outra Pessoa"}).json()
    r = client.post(f"/pessoas/{outra['id']}/documentos", headers=h_admin,
                    json={"tipo": "ASO", "documento_id": doc["id"]})
    assert r.status_code == 400


def test_pasta_e_privada_para_o_rh(client, db, h_admin, maria, fluxo_inicial):
    pasta = client.post(f"/pessoas/{maria['id']}/pasta", headers=h_admin).json()
    destino = {k: pasta[k] for k in ("ambiente_id", "area_id", "projeto_id", "tipo_documento_id")}
    doc = enviar_documento(client, h_admin, destino, nome="Contrato")
    # usuário comum (perfil usuario_padrao, read global no Documentos) não vê
    _, h_comum = usuario_com_perfis(client, db, "func1", "usuario_padrao")
    assert client.get(f"/documentos/{doc['id']}", headers=h_comum).status_code in (403, 404)
    # RH (padrão + gestor_pessoas) vê: a regra da pasta é mais específica
    _, h_rh = usuario_com_perfis(client, db, "rh1", "usuario_padrao", "gestor_pessoas")
    assert client.get(f"/documentos/{doc['id']}", headers=h_rh).status_code == 200
    assert client.get(f"/pessoas/{maria['id']}/pasta", headers=h_rh).status_code == 200


def test_pasta_exige_integracao(client, h_admin, maria):
    client.put("/plataforma/plano", json={"plano": "essencial"}, headers=h_admin)  # sem Documentos
    assert client.post(f"/pessoas/{maria['id']}/pasta", headers=h_admin).status_code == 402


def test_alerta_de_vencimento_agrupado_e_sem_repetir(client, db, h_admin, admin, maria):
    hoje = date.today()
    for tipo, dias in (("ASO", 5), ("CNH", -2), ("NR-10", 200)):
        client.post(f"/pessoas/{maria['id']}/documentos", headers=h_admin,
                    json={"tipo": tipo, "valido_ate": (hoje + timedelta(days=dias)).isoformat()})
    r = vencimentos.varrer(db, hoje)
    assert r["avisados"] == 2
    notifs = db.query(Notification).filter_by(usuario_id=admin.id, tipo="documento_vencendo").all()
    assert len(notifs) == 1 and "2 documento(s)" in notifs[0].titulo
    assert "ASO vence em 5 dia(s)" in notifs[0].mensagem and "CNH venceu há 2 dia(s)" in notifs[0].mensagem
    assert vencimentos.varrer(db, hoje)["avisados"] == 0                 # não repete
    assert vencimentos.varrer(db, hoje + timedelta(days=5))["avisados"] == 1  # ASO vence hoje
    assert vencimentos.varrer(db, hoje + timedelta(days=12))["avisados"] == 2  # reaviso semanal


def test_alerta_chega_ao_responsavel_e_a_pessoa(client, db, h_admin):
    from atmos.pessoas.models import Pessoa
    chefe_u, _ = usuario_com_perfis(client, db, "chefe")
    func_u, _ = usuario_com_perfis(client, db, "func")
    chefe = client.post("/pessoas", headers=h_admin, json={"nome": "Chefe"}).json()
    func = client.post("/pessoas", headers=h_admin, json={"nome": "Func", "responsavel_id": chefe["id"]}).json()
    db.query(Pessoa).filter_by(id=chefe["id"]).update({"usuario_id": chefe_u.id})
    db.query(Pessoa).filter_by(id=func["id"]).update({"usuario_id": func_u.id})
    db.commit()
    client.post(f"/pessoas/{func['id']}/documentos", headers=h_admin,
                json={"tipo": "ASO", "valido_ate": date.today().isoformat()})
    vencimentos.varrer(db)
    alvos = {n.usuario_id for n in db.query(Notification).filter_by(tipo="documento_vencendo").all()}
    assert {chefe_u.id, func_u.id} <= alvos


def test_busca_unica(client, db, h_admin, maria, hierarquia, fluxo_inicial):
    pasta = client.post(f"/pessoas/{maria['id']}/pasta", headers=h_admin).json()
    destino = {k: pasta[k] for k in ("ambiente_id", "area_id", "projeto_id", "tipo_documento_id")}
    enviar_documento(client, h_admin, destino, nome="Ficha de EPI")
    enviar_documento(client, h_admin, hierarquia, nome="Manual da Maria Prensa")
    canais.definir_envio(lambda *a: None)
    provedores.definir_provedor(IAFalsa(["oi"]))
    try:
        client.post("/webhook/evolution", json=evo("Oi", nome="Maria Operadora"))
    finally:
        canais.definir_envio(None)
        provedores.definir_provedor(None)
    r = client.get("/busca-unica", params={"q": "maria"}, headers=h_admin).json()
    assert r["pessoas"][0]["nome"] == "Maria Operadora"
    assert [d["nome"] for d in r["pessoas"][0]["documentos_pasta"]] == ["Ficha de EPI"]
    assert any(d["nome"] == "Manual da Maria Prensa" for d in r["documentos"])
    assert r["conversas"][0]["pessoa_id"] == maria["id"]


def test_busca_unica_respeita_permissoes(client, db, h_admin, maria):
    _, h = usuario_com_perfis(client, db, "ninguem")
    r = client.get("/busca-unica", params={"q": "maria"}, headers=h).json()
    assert r["pessoas"] == [] and r["conversas"] == []


def test_painel_unico(client, db, h_admin, maria):
    client.post(f"/pessoas/{maria['id']}/documentos", headers=h_admin,
                json={"tipo": "ASO", "valido_ate": (date.today() - timedelta(days=1)).isoformat()})
    p = client.get("/painel", headers=h_admin).json()
    assert p["plano"] == "premium" and p["ia"] is True
    assert set(p["cartoes"]) == {"documentos", "pessoas", "atendimento", "comercial"}
    assert p["cartoes"]["pessoas"]["documentos_vencidos"] == 1
    assert any(a["tipo"] == "documentos_vencidos" for a in p["alertas"])
    client.put("/plataforma/plano", json={"plano": "profissional"}, headers=h_admin)
    p = client.get("/painel", headers=h_admin).json()
    assert set(p["cartoes"]) == {"documentos", "pessoas"} and p["ia"] is False


def test_atendimento_responde_com_documentos_liberados(client, db, h_admin, hierarquia, fluxo_inicial):
    """O assistente só lê o que o usuário de serviço pode ler (ACL default-deny)."""
    from conftest import enviar_documento as enviar
    enviar(client, h_admin, hierarquia, nome="Política de garantia", arquivos=[
        ("arquivos", ("g.txt", "Garantia de 12 meses para motores elétricos.".encode(), "text/plain"))])
    ia = IAFalsa(["a", "b"])
    canais.definir_envio(lambda *a: None)
    provedores.definir_provedor(ia)
    try:
        client.post("/webhook/evolution", json=evo("Qual a garantia dos motores?"))
        assert "Garantia de 12 meses" not in ia.chamadas[0]["sistema"]
        from atmos.atendimento.motor import configuracao
        bot = configuracao(db).usuario_documentos_id
        db.add(ACLEntry(subject_type="usuario", subject_id=bot, resource_type="projeto",
                        resource_id=hierarquia["projeto_id"], permission="read", allow=True))
        db.commit()
        client.post("/webhook/evolution", json=evo("E a garantia dos motores elétricos?", contato="5511900001111"))
        assert "Garantia de 12 meses" in ia.chamadas[1]["sistema"]
    finally:
        canais.definir_envio(None)
        provedores.definir_provedor(None)
