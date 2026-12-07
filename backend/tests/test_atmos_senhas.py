"""Senhas por link: convite, esqueci, definir, trocar, redefinir pelo admin e lote."""
import re
from urllib.parse import parse_qs, urlparse

import pytest
from conftest import auth, criar_usuario, sem_sessao, token_de

import config


def _token(link: str) -> str:
    return parse_qs(urlparse(link).query)["token"][0]


def _pessoa(client, h, **extra):
    dados = {"nome": "Ana Souza", **extra}
    r = client.post("/pessoas", headers=h, json=dados)
    assert r.status_code == 201, r.text
    return r.json()


def _login_ok(client, username, senha):
    return client.post("/auth/login", data={"username": username, "password": senha}).status_code == 200


@pytest.fixture
def emails(monkeypatch):
    """SMTP de mentira: guarda o que seria enviado."""
    from indoc.integrations import providers

    caixa = []
    monkeypatch.setattr(config, "APP_URL", "https://atmos.exemplo.com.br")
    monkeypatch.setattr(providers.EmailProvider, "configurado", lambda self: True)
    monkeypatch.setattr(providers.EmailProvider, "enviar",
                        lambda self, para, assunto, texto: caixa.append((para, assunto, texto)) or True)
    return caixa


def test_convite_sem_senha_cria_login_que_so_entra_depois_do_link(client, h_admin):
    p = _pessoa(client, h_admin, email="bia@empresa.com")
    r = client.post(f"/pessoas/{p['id']}/acesso", headers=h_admin, json={"username": "bia"})
    assert r.status_code == 201, r.text
    convite = r.json()["convite"]
    assert convite["link"].startswith("/definir-senha?token=") and convite["enviado"] is False
    sem_sessao(client)

    # ninguém conhece a senha: a conta existe, mas não entra
    assert not _login_ok(client, "bia", "qualquer-coisa-123")
    token = _token(convite["link"])
    info = client.get("/auth/senha/token", params={"token": token}).json()
    assert info["tipo"] == "convite" and info["username"] == "bia"

    assert client.post("/auth/senha/definir", json={"token": token, "senha": "curta"}).status_code == 400
    assert client.post("/auth/senha/definir", json={"token": token, "senha": "bia"}).status_code == 400
    r = client.post("/auth/senha/definir", json={"token": token, "senha": "minha-senha-nova"})
    assert r.status_code == 200 and r.json()["username"] == "bia"
    assert _login_ok(client, "bia", "minha-senha-nova")
    # uso único
    assert client.post("/auth/senha/definir", json={"token": token, "senha": "outra-senha-123"}).status_code == 400
    assert client.get("/auth/senha/token", params={"token": token}).status_code == 400


def test_convite_vai_por_email_quando_ha_smtp_e_app_url(client, h_admin, emails):
    p = _pessoa(client, h_admin, email="caio@empresa.com")
    r = client.post(f"/pessoas/{p['id']}/acesso", headers=h_admin, json={"username": "caio"}).json()
    assert r["convite"]["enviado"] is True
    assert r["convite"]["link"].startswith("https://atmos.exemplo.com.br/definir-senha?token=")
    para, assunto, texto = emails[-1]
    assert para == "caio@empresa.com" and "acesso" in assunto.lower() and r["convite"]["link"] in texto


def test_esqueci_nao_revela_conta_e_envia_link(client, db, emails):
    criar_usuario(db, "davi")
    resposta_existe = client.post("/auth/senha/esqueci", json={"login": "davi@indoc.local"})
    resposta_nao = client.post("/auth/senha/esqueci", json={"login": "ninguem"})
    assert resposta_existe.status_code == resposta_nao.status_code == 200
    assert resposta_existe.json() == resposta_nao.json()
    assert len(emails) == 1 and emails[0][0] == "davi@indoc.local"
    token = _token(re.search(r"https://\S+", emails[0][2]).group(0))

    h_antigo = auth(token_de(client, "davi"))
    assert client.post("/auth/senha/definir", json={"token": token, "senha": "redefinida-123"}).status_code == 200
    assert _login_ok(client, "davi", "redefinida-123")
    assert not _login_ok(client, "davi", "senha-forte-123")
    # definir pelo link encerra as sessões antigas
    assert client.get("/auth/me", headers=h_antigo).status_code == 401


def test_esqueci_limita_pedidos_por_hora(client, db, emails, monkeypatch):
    monkeypatch.setattr(config, "SENHA_PEDIDOS_POR_HORA", 2)
    criar_usuario(db, "eva")
    for _ in range(4):
        client.post("/auth/senha/esqueci", json={"login": "eva"})
    assert len(emails) == 2


def test_esqueci_sem_email_configurado_nao_emite_nada(client, db, h_admin):
    from indoc.auth.models import TokenSenha

    criar_usuario(db, "fabio")
    assert client.get("/auth/senha/opcoes").json()["email_disponivel"] is False
    assert client.post("/auth/senha/esqueci", json={"login": "fabio"}).status_code == 200
    assert db.query(TokenSenha).count() == 0


def test_trocar_senha_confere_a_atual_e_mantem_a_sessao(client, db):
    criar_usuario(db, "gil")
    h_outro = auth(token_de(client, "gil"))
    h = auth(token_de(client, "gil"))
    r = client.post("/auth/senha/trocar", headers=h, json={"senha_atual": "errada", "nova_senha": "nova-senha-123"})
    assert r.status_code == 400
    r = client.post("/auth/senha/trocar", headers=h,
                    json={"senha_atual": "senha-forte-123", "nova_senha": "nova-senha-123"})
    assert r.status_code == 200 and r.json()["sessoes_encerradas"] >= 1
    assert client.get("/auth/me", headers=h).status_code == 200
    assert client.get("/auth/me", headers=h_outro).status_code == 401
    assert _login_ok(client, "gil", "nova-senha-123")


def test_admin_redefine_e_link_anterior_deixa_de_valer(client, db, h_admin, h_comum, comum):
    # só admin redefine
    outro = criar_usuario(db, "hugo")
    assert client.post(f"/usuarios/{outro.id}/redefinir-senha", headers=h_comum).status_code == 403
    r1 = client.post(f"/usuarios/{comum.id}/redefinir-senha", headers=h_admin)
    assert r1.status_code == 200, r1.text
    r2 = client.post(f"/usuarios/{comum.id}/redefinir-senha", headers=h_admin).json()
    assert client.get("/auth/senha/token", params={"token": _token(r1.json()["link"])}).status_code == 400
    r = client.post("/auth/senha/definir", json={"token": _token(r2["link"]), "senha": "do-admin-123"})
    assert r.status_code == 200
    assert _login_ok(client, comum.username, "do-admin-123")
    # a sessão aberta com a senha antiga foi encerrada
    assert client.get("/auth/me", headers=h_comum).status_code == 401


def test_link_expirado_nao_vale(client, db, h_admin):
    from indoc.auth.models import TokenSenha
    from indoc.core.time import utcnow

    u = criar_usuario(db, "iris")
    r = client.post(f"/usuarios/{u.id}/redefinir-senha", headers=h_admin).json()
    registro = db.query(TokenSenha).filter_by(usuario_id=u.id).first()
    registro.expira_em = utcnow().replace(year=2000)
    db.commit()
    r = client.post("/auth/senha/definir", json={"token": _token(r["link"]), "senha": "tarde-demais-1"})
    assert r.status_code == 400


def test_acesso_em_lote_por_vinculo(client, h_admin):
    cats = {c["nome"]: c for c in client.get("/pessoas/categorias", headers=h_admin).json()}
    clt = cats["CLT"]["id"]
    _pessoa(client, h_admin, nome="Ana Lote", email="ana.lote@empresa.com", categoria_id=clt)
    _pessoa(client, h_admin, nome="Bruno Sem Email", categoria_id=clt)
    ja = _pessoa(client, h_admin, nome="Carla Já Tem", email="carla@empresa.com", categoria_id=clt)
    client.post(f"/pessoas/{ja['id']}/acesso", headers=h_admin, json={"username": "carla", "senha": "senha-forte-123"})
    _pessoa(client, h_admin, nome="Outro Vínculo", email="estag@empresa.com", categoria_id=cats["Estagiário"]["id"])

    previa = client.post("/pessoas/acesso/lote", headers=h_admin, json={"categoria_id": clt, "simular": True}).json()
    assert previa["criados"] == 0
    assert {i["nome"]: i["situacao"] for i in previa["itens"]} == {
        "Ana Lote": "previsto", "Bruno Sem Email": "sem_email", "Carla Já Tem": "ja_tem"}

    r = client.post("/pessoas/acesso/lote", headers=h_admin,
                    json={"categoria_id": clt, "perfis": ["consulta_pessoas"]})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["criados"] == 1 and d["ignorados"] == 2
    criado = next(i for i in d["itens"] if i["situacao"] == "criado")
    assert criado["username"] == "ana.lote" and criado["link"]
    sem_sessao(client)
    assert client.post("/auth/senha/definir",
                       json={"token": _token(criado["link"]), "senha": "ana-lote-123"}).status_code == 200
    h = auth(token_de(client, "ana.lote", "ana-lote-123"))
    assert client.get("/plataforma", headers=h).json()["usuario"]["permissoes"] == ["pessoas:ler"]


def test_lote_exige_admin_e_um_filtro(client, h_admin, h_comum):
    assert client.post("/pessoas/acesso/lote", headers=h_admin, json={}).status_code == 400
    assert client.post("/pessoas/acesso/lote", headers=h_comum, json={"pessoa_ids": [1]}).status_code == 403
