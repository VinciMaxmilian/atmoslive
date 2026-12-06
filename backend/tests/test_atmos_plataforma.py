"""Núcleo da plataforma: planos cumulativos, IA, integrações, rótulos, licença, uso."""
import pytest
from atmos_util import usuario_com_perfis

import config
from atmos.plataforma import licenca


def _plano(client, h, chave):
    r = client.put("/plataforma/plano", json={"plano": chave}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_estado_inicial_premium_com_tudo(client, h_admin):
    r = client.get("/plataforma", headers=h_admin)
    assert r.status_code == 200, r.text
    d = r.json()
    assert [m["chave"] for m in d["modulos"] if m["ativo"]] == ["documentos", "pessoas", "atendimento", "comercial"]
    assert d["plano"]["chave"] == "premium" and d["recursos"] == {"ia": True}
    assert all(i["ativa"] for i in d["integracoes"])
    assert d["rotulos"]["pessoa"]["singular"] == "Colaborador"   # segmento empresa
    assert d["usuario"]["admin"] is True and d["modo_livre"] is True


def test_planos_sao_cumulativos(client, h_admin):
    planos = client.get("/plataforma/planos", headers=h_admin).json()
    assert [(p["chave"], p["modulos"], p["ia"]) for p in planos] == [
        ("essencial", ["pessoas"], False),
        ("profissional", ["pessoas", "documentos"], False),
        ("completo", ["pessoas", "documentos", "atendimento"], False),
        ("comercial", ["comercial"], False),
        ("premium", ["pessoas", "documentos", "atendimento", "comercial"], True),
    ]
    assert [p["atual"] for p in planos] == [False, False, False, False, True]


def test_essencial_so_pessoas(client, h_admin):
    assert _plano(client, h_admin, "essencial")["modulos_ativos"] == ["pessoas"]
    assert client.get("/pessoas", headers=h_admin).status_code == 200
    r = client.get("/hierarquia/ambientes", headers=h_admin)
    assert r.status_code == 402 and r.json()["codigo"] == "modulo_nao_contratado"
    assert client.get("/atendimento/resumo", headers=h_admin).status_code == 402
    assert client.post("/webhook/evolution", json={"event": "x"}).status_code == 402
    # o núcleo continua respondendo
    for rota in ("/usuarios", "/notificacoes", "/painel", "/plataforma"):
        assert client.get(rota, headers=h_admin).status_code == 200, rota
    assert not any(i["ativa"] for i in client.get("/plataforma", headers=h_admin).json()["integracoes"])


def test_profissional_libera_documentos_e_pasta(client, h_admin):
    _plano(client, h_admin, "profissional")
    assert client.get("/hierarquia/ambientes", headers=h_admin).status_code == 200
    assert client.get("/atendimento/resumo", headers=h_admin).status_code == 402
    integ = {i["chave"]: i for i in client.get("/plataforma", headers=h_admin).json()["integracoes"]}
    assert integ["pasta_pessoa"]["ativa"] and integ["busca_unica"]["ativa"]
    assert integ["atendimento_pessoas"]["modulos_faltando"] == ["atendimento"]


def test_completo_libera_atendimento_sem_ia(client, h_admin):
    _plano(client, h_admin, "completo")
    assert client.get("/atendimento/resumo", headers=h_admin).json()["ia"] is False
    integ = {i["chave"]: i for i in client.get("/plataforma", headers=h_admin).json()["integracoes"]}
    assert integ["atendimento_pessoas"]["ativa"]
    assert not integ["atendimento_documentos"]["ativa"]
    assert integ["atendimento_documentos"]["motivo"] == "exige o plano com IA"
    # a IA está fora em todos os módulos
    for rota in ("/ia/status", "/ia/ferramentas"):
        assert client.get(rota, headers=h_admin).status_code == 402, rota
    assert client.post("/ia/chat", json={"pergunta": "oi"}, headers=h_admin).status_code == 402
    assert client.get("/atendimento/conhecimento", headers=h_admin).status_code == 402
    assert client.post("/pessoas/ia/perguntar", json={"pergunta": "quantos?"}, headers=h_admin).status_code == 402
    assert client.get("/plataforma", headers=h_admin).json()["recursos"]["ia"] is False


def test_plano_invalido_e_admin(client, h_admin, h_comum):
    assert client.put("/plataforma/plano", json={"plano": "ouro"}, headers=h_admin).status_code == 400
    assert client.put("/plataforma/plano", json={"plano": "essencial"}, headers=h_comum).status_code == 403
    assert client.get("/plataforma/fatura", headers=h_comum).status_code == 403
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


def test_fatura_mensalidade_mais_excedente(client, h_admin):
    _plano(client, h_admin, "essencial")
    client.put("/plataforma/precos/planos/essencial", json={"valor_mensal": "99.90"}, headers=h_admin)
    client.put("/plataforma/precos/modulos/pessoas", headers=h_admin,
               json={"valor_unidade": "2.00", "franquia": 1})
    for nome in ("Ana Souza", "Bruno Lima", "Carla Dias"):
        client.post("/pessoas", json={"nome": nome}, headers=h_admin)
    f = client.get("/plataforma/fatura", headers=h_admin).json()
    assert f["plano"] == "essencial" and f["mensalidade"] == "99.90"
    assert [i["modulo"] for i in f["itens"]] == ["pessoas"]
    assert f["itens"][0]["excedente"] == 2 and f["excedentes"] == "4.00" and f["total"] == "103.90"
    assert client.get("/plataforma/precos", headers=h_admin).json()["planos"]["essencial"] == "99.90"


def test_uso_medido(client, h_admin):
    client.post("/pessoas", json={"nome": "Ana Souza"}, headers=h_admin)
    uso = {u["metrica"]: u for u in client.get("/plataforma/uso", headers=h_admin).json()}
    assert uso["pessoas"]["valor"] == 1 and uso["usuarios"]["valor"] >= 1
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


def test_licenciada_sem_licenca_nao_libera_modulo(client, h_admin, chaves):
    assert client.get("/pessoas", headers=h_admin).status_code == 402
    d = client.get("/plataforma", headers=h_admin).json()
    assert d["modo_livre"] is False and d["plano"] is None
    assert client.put("/plataforma/plano", json={"plano": "premium"}, headers=h_admin).status_code == 400


def test_licenca_define_plano_e_limites(client, h_admin, chaves):
    token = licenca.emitir(chaves, organizacao="Metalúrgica X", plano="essencial", limites={"pessoas": 1})
    r = client.put("/plataforma/licenca", json={"token": token}, headers=h_admin)
    assert r.status_code == 200, r.text
    assert r.json()["modulos"] == ["pessoas"] and r.json()["ia"] is False
    assert client.get("/hierarquia/ambientes", headers=h_admin).status_code == 402
    assert client.post("/pessoas", json={"nome": "Ana Souza"}, headers=h_admin).status_code == 201
    r = client.post("/pessoas", json={"nome": "Bruno Lima"}, headers=h_admin)
    assert r.status_code == 402 and "Limite" in r.json()["detail"]
    d = client.get("/plataforma", headers=h_admin).json()
    assert d["organizacao"]["nome"] == "Metalúrgica X" and d["plano"]["chave"] == "essencial"
    # troca de licença troca o plano (cache invalidado no commit)
    token2 = licenca.emitir(chaves, organizacao="Metalúrgica X", plano="premium")
    client.put("/plataforma/licenca", json={"token": token2}, headers=h_admin)
    assert client.get("/hierarquia/ambientes", headers=h_admin).status_code == 200


def test_licenca_adulterada_ou_expirada_recusada(client, h_admin, chaves):
    outra_priv, _ = licenca.gerar_par_de_chaves()
    falsa = licenca.emitir(outra_priv, organizacao="X", plano="premium")
    assert client.put("/plataforma/licenca", json={"token": falsa}, headers=h_admin).status_code == 400
    vencida = licenca.emitir(chaves, organizacao="X", plano="premium", validade_dias=-1)
    r = client.put("/plataforma/licenca", json={"token": vencida}, headers=h_admin)
    assert r.status_code == 400 and "expirada" in r.json()["detail"]


def test_licenca_em_modo_livre_recusada(client, h_admin):
    priv, _ = licenca.gerar_par_de_chaves()
    token = licenca.emitir(priv, organizacao="X", plano="premium")
    assert client.put("/plataforma/licenca", json={"token": token}, headers=h_admin).status_code == 400


def test_limite_de_usuarios_da_licenca(client, h_admin, chaves):
    token = licenca.emitir(chaves, organizacao="X", plano="profissional", limites={"usuarios": 1})
    client.put("/plataforma/licenca", json={"token": token}, headers=h_admin)
    r = client.post("/usuarios", headers=h_admin, json={
        "username": "novo", "email": "novo@x.com", "password": "senha-forte-123", "role": "user"})
    assert r.status_code == 402
