"""FASE 54 — /api/v1, OpenAPI, erros padronizados e ordenação."""
from conftest import enviar_documento


def test_rotas_respondem_em_api_v1_e_no_caminho_antigo(client, documento, h_comum):
    novo = client.get(f"/api/v1/documentos/{documento['id']}", headers=h_comum)
    antigo = client.get(f"/documentos/{documento['id']}", headers=h_comum)
    assert novo.status_code == antigo.status_code == 200
    assert novo.json() == antigo.json()

    assert novo.headers["x-api-version"] == "1"
    assert "deprecation" not in novo.headers
    # O caminho sem versão segue funcionando, mas avisa o sucessor.
    assert antigo.headers["deprecation"] == "true"
    assert f'</api/v1/documentos/{documento["id"]}>' in antigo.headers["link"]


def test_prefixo_visto_de_tras_do_proxy(client, documento, h_comum):
    """O proxy do navegador corta `/api`: `/api/v1/x` chega como `/v1/x`."""
    r = client.get(f"/v1/documentos/{documento['id']}", headers=h_comum)
    assert r.status_code == 200 and "deprecation" not in r.headers


def test_infraestrutura_nao_recebe_aviso_de_descontinuacao(client):
    r = client.get("/health")
    assert r.status_code == 200 and "deprecation" not in r.headers
    assert client.get("/api/v1/health").json() == {"status": "ok"}


def test_escrita_e_query_string_atravessam_o_prefixo(client, h_admin, h_comum):
    r = client.post("/api/v1/taxonomias", headers=h_admin,
                    json={"slug": "via_v1", "nome": "Criada pela v1"})
    assert r.status_code == 201
    r = client.get("/api/v1/taxonomias?incluir_inativas=true", headers=h_comum)
    assert "via_v1" in [t["slug"] for t in r.json()]


def test_openapi_declara_a_versao_como_servidor(client):
    spec = client.get("/openapi.json").json()
    assert spec["servers"] == [{"url": "/api/v1", "description": "API v1"}]
    assert "/documentos" in spec["paths"]  # caminhos relativos ao servidor


def test_erros_padronizados(client, h_comum, documento):
    r = client.get("/api/v1/documentos/999999", headers=h_comum)
    corpo = r.json()
    assert r.status_code == 404 and corpo["codigo"] == "nao_encontrado"
    assert corpo["detail"] and corpo["request_id"] == r.headers["x-request-id"]

    r = client.get("/api/v1/auditoria", headers=h_comum)
    assert r.status_code == 403 and r.json()["codigo"] == "sem_permissao"

    r = client.get("/api/v1/documentos?limit=0", headers=h_comum)
    corpo = r.json()
    assert r.status_code == 422 and corpo["codigo"] == "validacao"
    assert isinstance(corpo["detail"], list) and corpo["detail"][0]["loc"]

    r = client.get("/api/v1/rota-inexistente")
    assert r.status_code == 404 and r.json()["codigo"] == "nao_encontrado"


def test_nao_autenticado_tem_codigo(client):
    from conftest import sem_sessao

    r = sem_sessao(client).get("/api/v1/documentos")
    assert r.status_code == 401 and r.json()["codigo"] == "nao_autenticado"


def test_ordenacao_da_listagem(client, h_comum, hierarquia, fluxo_inicial):
    for nome in ("Bravo", "Alfa", "Charlie"):
        enviar_documento(client, h_comum, hierarquia, nome=nome)

    def nomes(ordem):
        r = client.get("/api/v1/documentos", headers=h_comum, params={"ordenar": ordem})
        assert r.status_code == 200, r.text
        return [d["nome"] for d in r.json()["itens"]]

    assert nomes("nome") == ["Alfa", "Bravo", "Charlie"]
    assert nomes("-nome") == ["Charlie", "Bravo", "Alfa"]
    assert nomes("-criado_em")[0] == "Charlie"

    r = client.get("/api/v1/documentos", headers=h_comum, params={"ordenar": "senha"})
    assert r.status_code == 400 and r.json()["codigo"] == "requisicao_invalida"
    assert "codigo" in r.json()["detail"]  # lista o que é aceito
