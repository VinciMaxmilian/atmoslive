"""Núcleo da plataforma: módulos, plano, integrações, rótulos, licença, uso."""
import pytest
from atmos_util import usuario_com_perfis

import config
from atmos.plataforma import licenca


def test_estado_inicial_tres_modulos_plano_completo(client, h_admin):
    r = client.get("/plataforma", headers=h_admin)
    assert r.status_code == 200, r.text
    d = r.json()
    assert [m["chave"] for m in d["modulos"] if m["ativo"]] == ["documentos", "pessoas", "atendimento"]
    assert d["plano"]["chave"] == "completo"
    assert all(i["ativa"] for i in d["integracoes"])
    assert d["rotulos"]["pessoa"]["singular"] == "Colaborador"   # segmento empresa
    assert d["usuario"]["admin"] is True
    assert d["modo_livre"] is True


def test_um_login_para_todos_os_modulos(client, h_admin):
    for rota in ("/hierarquia/ambientes", "/pessoas", "/atendimento/resumo", "/painel"):
        assert client.get(rota, headers=h_admin).status_code == 200, rota


def test_desligar_modulo_bloqueia_rotas_com_402(client, h_admin):
    r = client.put("/plataforma/modulos/documentos", json={"ativo": False}, headers=h_admin)
    assert r.status_code == 200, r.text
    assert r.json()["plano"] == "combo"
    r = client.get("/hierarquia/ambientes", headers=h_admin)
    assert r.status_code == 402
    assert r.json()["codigo"] == "modulo_nao_contratado"
    # o núcleo continua respondendo
    assert client.get("/usuarios", headers=h_admin).status_code == 200
    assert client.get("/notificacoes", headers=h_admin).status_code == 200
    # integrações que dependem do Documentos caem; combo não libera as outras
    integ = {i["chave"]: i for i in client.get("/plataforma", headers=h_admin).json()["integracoes"]}
    assert integ["pasta_pessoa"]["modulos_faltando"] == ["documentos"]
    assert integ["atendimento_pessoas"]["ativa"] is False
    client.put("/plataforma/modulos/documentos", json={"ativo": True}, headers=h_admin)
    assert client.get("/hierarquia/ambientes", headers=h_admin).status_code == 200


def test_combo_com_integracoes_liberadas_por_override(client, h_admin):
    client.put("/plataforma/modulos/documentos", json={"ativo": False}, headers=h_admin)
    client.put("/plataforma/organizacao", json={"integracoes_liberadas": True}, headers=h_admin)
    integ = {i["chave"]: i for i in client.get("/plataforma", headers=h_admin).json()["integracoes"]}
    assert integ["atendimento_pessoas"]["ativa"] is True
    assert integ["pasta_pessoa"]["ativa"] is False


def test_nao_desliga_o_ultimo_modulo(client, h_admin):
    client.put("/plataforma/modulos/documentos", json={"ativo": False}, headers=h_admin)
    client.put("/plataforma/modulos/pessoas", json={"ativo": False}, headers=h_admin)
    r = client.put("/plataforma/modulos/atendimento", json={"ativo": False}, headers=h_admin)
    assert r.status_code == 400
    r = client.put("/plataforma/modulos/xpto", json={"ativo": True}, headers=h_admin)
    assert r.status_code == 400


def test_webhook_barrado_quando_atendimento_desligado(client, h_admin):
    client.put("/plataforma/modulos/atendimento", json={"ativo": False}, headers=h_admin)
    r = client.post("/webhook/evolution", json={"event": "x"})
    assert r.status_code == 402


def test_administracao_exige_admin(client, h_comum):
    assert client.put("/plataforma/modulos/pessoas", json={"ativo": False}, headers=h_comum).status_code == 403
    assert client.get("/plataforma/fatura", headers=h_comum).status_code == 403
    # leitura do estado é de todos
    r = client.get("/plataforma", headers=h_comum)
    assert r.status_code == 200 and r.json()["usuario"]["admin"] is False


def test_rotulos_por_segmento_e_personalizados(client, h_admin):
    client.put("/plataforma/organizacao", json={"segmento": "igreja", "nome": "Igreja Central"},
               headers=h_admin)
    rot = client.get("/plataforma/rotulos", headers=h_admin).json()
    assert rot["pessoa"] == {"singular": "Membro", "plural": "Membros"}
    assert rot["unidade"]["singular"] == "Congregação"
    r = client.put("/plataforma/rotulos", headers=h_admin,
                   json={"unidade": {"singular": "Casa de Paz", "plural": "Casas de Paz"}})
    assert r.json()["unidade"]["plural"] == "Casas de Paz"
    assert client.put("/plataforma/rotulos", headers=h_admin,
                      json={"xpto": {"singular": "a", "plural": "b"}}).status_code == 400
    assert client.delete("/plataforma/rotulos", headers=h_admin).json()["unidade"]["singular"] == "Congregação"
    assert client.put("/plataforma/organizacao", json={"segmento": "banco"}, headers=h_admin).status_code == 422


def test_fatura_estimada_com_desconto_do_plano(client, h_admin):
    client.put("/plataforma/precos/pessoas", headers=h_admin,
               json={"valor_base": "100.00", "valor_unidade": "2.00", "franquia": 1})
    for nome in ("Ana Souza", "Bruno Lima", "Carla Dias"):
        client.post("/pessoas", json={"nome": nome}, headers=h_admin)
    f = client.get("/plataforma/fatura", headers=h_admin).json()
    item = next(i for i in f["itens"] if i["modulo"] == "pessoas")
    assert item["quantidade"] == 3 and item["excedente"] == 2 and item["valor"] == "104.00"
    assert f["plano"] == "completo" and f["desconto_percentual"] == "20.00"
    assert f["total"] == "83.20"
    client.put("/plataforma/descontos/completo", json={"percentual": "50"}, headers=h_admin)
    assert client.get("/plataforma/fatura", headers=h_admin).json()["total"] == "52.00"


def test_uso_medido(client, h_admin):
    client.post("/pessoas", json={"nome": "Ana Souza"}, headers=h_admin)
    uso = {u["metrica"]: u for u in client.get("/plataforma/uso", headers=h_admin).json()}
    assert uso["pessoas"]["valor"] == 1
    assert uso["usuarios"]["valor"] >= 1
    assert uso["pessoas"]["limite"] is None


def test_perfil_aceita_codigos_de_modulo(client, h_admin):
    r = client.post("/permissoes/perfis", headers=h_admin,
                    json={"nome": "rh", "permissoes": ["read", "pessoas:ler", "atendimento:*"]})
    assert r.status_code in (200, 201), r.text
    r = client.post("/permissoes/perfis", headers=h_admin,
                    json={"nome": "ruim", "permissoes": ["pessoas:voar"]})
    assert r.status_code == 422
    cods = {p["codigo"] for p in client.get("/plataforma/permissoes", headers=h_admin).json()}
    assert "pessoas:editar" in cods


def test_perfil_administrador_do_documentos_nao_vira_rh(client, db):
    """O '*' do perfil administrador é das permissões de documento."""
    _, h = usuario_com_perfis(client, db, "docadmin", "administrador")
    assert client.get("/pessoas", headers=h).status_code == 403
    _, h2 = usuario_com_perfis(client, db, "rh1", "consulta_pessoas")
    assert client.get("/pessoas", headers=h2).status_code == 200
    assert client.post("/pessoas", json={"nome": "Fulano"}, headers=h2).status_code == 403


# ── licença ─────────────────────────────────────────────────────────────

@pytest.fixture
def chaves(monkeypatch):
    priv, pub = licenca.gerar_par_de_chaves()
    monkeypatch.setattr(config, "ATMOS_LICENCA_CHAVE_PUBLICA", pub)
    return priv


def test_licenciada_sem_licenca_nao_liga_modulo(client, h_admin, chaves):
    assert client.get("/pessoas", headers=h_admin).status_code == 402
    assert client.get("/plataforma", headers=h_admin).json()["modo_livre"] is False
    r = client.put("/plataforma/modulos/pessoas", json={"ativo": True}, headers=h_admin)
    assert r.status_code == 400


def test_licenca_define_modulos_e_limites(client, h_admin, chaves):
    token = licenca.emitir(chaves, organizacao="Metalúrgica X", modulos=["pessoas"],
                           limites={"pessoas": 1})
    r = client.put("/plataforma/licenca", json={"token": token}, headers=h_admin)
    assert r.status_code == 200, r.text
    assert client.get("/hierarquia/ambientes", headers=h_admin).status_code == 402
    assert client.post("/pessoas", json={"nome": "Ana Souza"}, headers=h_admin).status_code == 201
    r = client.post("/pessoas", json={"nome": "Bruno Lima"}, headers=h_admin)
    assert r.status_code == 402 and "Limite" in r.json()["detail"]
    d = client.get("/plataforma", headers=h_admin).json()
    assert d["organizacao"]["nome"] == "Metalúrgica X" and d["plano"]["chave"] == "essencial"


def test_licenca_adulterada_ou_expirada_recusada(client, h_admin, chaves):
    outra_priv, _ = licenca.gerar_par_de_chaves()
    falsa = licenca.emitir(outra_priv, organizacao="X", modulos=["pessoas"])
    assert client.put("/plataforma/licenca", json={"token": falsa}, headers=h_admin).status_code == 400
    vencida = licenca.emitir(chaves, organizacao="X", modulos=["pessoas"], validade_dias=-1)
    r = client.put("/plataforma/licenca", json={"token": vencida}, headers=h_admin)
    assert r.status_code == 400 and "expirada" in r.json()["detail"]


def test_licenca_em_modo_livre_recusada(client, h_admin):
    priv, _ = licenca.gerar_par_de_chaves()
    token = licenca.emitir(priv, organizacao="X", modulos=["pessoas"])
    assert client.put("/plataforma/licenca", json={"token": token}, headers=h_admin).status_code == 400


def test_limite_de_usuarios_da_licenca(client, h_admin, chaves):
    token = licenca.emitir(chaves, organizacao="X", modulos=["documentos"], limites={"usuarios": 1})
    client.put("/plataforma/licenca", json={"token": token}, headers=h_admin)
    r = client.post("/usuarios", headers=h_admin, json={
        "username": "novo", "email": "novo@x.com", "password": "senha-forte-123", "role": "user"})
    assert r.status_code == 402
