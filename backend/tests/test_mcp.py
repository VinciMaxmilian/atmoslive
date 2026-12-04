"""P6 item 6 — servidor MCP: tokens, protocolo (JSON-RPC 2.0) e ACL do dono."""
import json

import pytest
from conftest import auth, criar_usuario, sem_sessao, token_de
from test_ia_rag import SEGREDO, enviar_txt, negar

import config
from indoc.audit.models import AuditLog
from indoc.mcp import servidor, tokens
from indoc.mcp.models import TokenMCP
from indoc.permissions.service import PermissionService


def criar_token(client, headers, nome="Claude Desktop"):
    r = client.post("/mcp/tokens", headers=headers, json={"nome": nome, "validade_dias": 30})
    assert r.status_code == 201, r.text
    return r.json()


def rpc(client, token, metodo, params=None, id_=1, headers=None):
    corpo = {"jsonrpc": "2.0", "method": metodo}
    if id_ is not None:
        corpo["id"] = id_
    if params is not None:
        corpo["params"] = params
    return sem_sessao(client).post("/mcp", json=corpo, headers={
        "Authorization": f"Bearer {token}", **(headers or {})})


@pytest.fixture
def cenario(client, db, h_comum, hierarquia, fluxo_inicial):
    bomba = enviar_txt(client, h_comum, hierarquia, "Datasheet bomba",
                       "Bomba centrifuga P-101 com vazao 120 m3/h.", "ds.txt")
    secreto = enviar_txt(client, h_comum, hierarquia, "Memorial secreto",
                         f"Bomba P-101 reserva, codigo {SEGREDO}.", "sec.txt")
    leitor = criar_usuario(db, "leitor")
    negar(db, leitor.id, secreto["id"])
    h_leitor = auth(token_de(client, "leitor"))
    token = criar_token(client, h_leitor)["token"]
    return {"bomba": bomba, "secreto": secreto, "leitor": leitor, "h_leitor": h_leitor,
            "token": token}


# ────────────────────────── tokens ──────────────────────────

def test_token_aparece_uma_vez_e_fica_so_o_hash(client, db, cenario):
    t = db.query(TokenMCP).one()
    assert cenario["token"].startswith("indoc_mcp_") and t.hash_sha256 != cenario["token"]
    lista = client.get("/mcp/tokens", headers=cenario["h_leitor"]).json()
    assert len(lista) == 1 and "token" not in lista[0] and lista[0]["prefixo"] == t.prefixo


def test_sem_token_ou_com_outra_credencial_e_401(client, cenario, h_comum):
    r = sem_sessao(client).post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert r.status_code == 401 and "Bearer" in r.headers.get("www-authenticate", "")
    jwt = h_comum["Authorization"].split()[1]
    assert rpc(client, jwt, "ping").status_code == 401            # JWT não vale aqui
    assert rpc(client, "indoc_bi_xxxxxxxxxxxx", "ping").status_code == 401
    assert rpc(client, cenario["token"] + "x", "ping").status_code == 401


def test_token_revogado_para_de_funcionar(client, db, cenario):
    assert rpc(client, cenario["token"], "ping").status_code == 200
    t = db.query(TokenMCP).one()
    r = client.delete(f"/mcp/tokens/{t.id}", headers=cenario["h_leitor"])
    assert r.status_code == 200 and r.json()["revogado_em"]
    assert rpc(client, cenario["token"], "ping").status_code == 401


def test_so_o_dono_ou_admin_revoga(client, db, cenario, h_comum, h_admin):
    t = db.query(TokenMCP).one()
    assert client.delete(f"/mcp/tokens/{t.id}", headers=h_comum).status_code == 404
    todos = client.get("/mcp/tokens", headers=h_admin, params={"todos": True}).json()
    assert [x["id"] for x in todos] == [t.id]
    assert client.delete(f"/mcp/tokens/{t.id}", headers=h_admin).status_code == 200


def test_externo_nao_cria_token(client, db, h_admin, hierarquia):
    org = client.post("/portal/organizacoes", headers=h_admin,
                      json={"nome": "Fornecedora", "tipo": "fornecedor"}).json()
    client.post(f"/portal/organizacoes/{org['id']}/usuarios", headers=h_admin,
                json={"username": "ext1", "email": "e@fora.com", "password": "senha-forte-123"})
    r = client.post("/mcp/tokens", headers=auth(token_de(client, "ext1")), json={"nome": "x1"})
    assert r.status_code == 403


def test_origem_desconhecida_e_recusada(client, cenario):
    r = rpc(client, cenario["token"], "ping", headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    r = rpc(client, cenario["token"], "ping", headers={"Origin": config.CORS_ORIGINS[0]})
    assert r.status_code == 200


def test_mcp_desabilitado(client, cenario, monkeypatch):
    monkeypatch.setattr(config, "MCP_HABILITADO", False)
    assert rpc(client, cenario["token"], "ping").status_code == 404


# ────────────────────────── protocolo ──────────────────────────

def test_initialize_negocia_versao(client, cenario):
    r = rpc(client, cenario["token"], "initialize", {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "teste", "version": "0"}})
    res = r.json()["result"]
    assert res["protocolVersion"] == "2025-06-18" and "tools" in res["capabilities"]
    assert res["serverInfo"]["name"] == "indoc"
    r = rpc(client, cenario["token"], "initialize", {"protocolVersion": "1999-01-01"})
    assert r.json()["result"]["protocolVersion"] == servidor.VERSOES[0]


def test_notificacao_recebe_202_sem_corpo(client, cenario):
    r = rpc(client, cenario["token"], "notifications/initialized", id_=None)
    assert r.status_code == 202 and r.content == b""


def test_versao_de_protocolo_no_cabecalho(client, cenario):
    r = rpc(client, cenario["token"], "ping", headers={"MCP-Protocol-Version": "2025-06-18"})
    assert r.status_code == 200 and r.json() == {"jsonrpc": "2.0", "id": 1, "result": {}}
    r = rpc(client, cenario["token"], "ping", headers={"MCP-Protocol-Version": "1.0"})
    assert r.status_code == 400


def test_tools_list_tem_esquema_e_so_leitura(client, cenario):
    tools = rpc(client, cenario["token"], "tools/list").json()["result"]["tools"]
    nomes = {t["name"] for t in tools}
    assert {"buscar_documentos", "obter_documento", "listar_tarefas", "consultar_kpis",
            "buscar_trechos"} <= nomes
    busca = next(t for t in tools if t["name"] == "buscar_documentos")
    assert busca["inputSchema"]["required"] == ["texto"]
    assert busca["inputSchema"]["additionalProperties"] is False
    assert all(t["annotations"]["readOnlyHint"] for t in tools)


def test_erros_de_protocolo(client, cenario):
    corpo = rpc(client, cenario["token"], "resources/write").json()
    assert corpo["error"]["code"] == -32601
    corpo = rpc(client, cenario["token"], "tools/call", {"name": "apagar_tudo"}).json()
    assert corpo["error"]["code"] == -32602
    r = sem_sessao(client).post("/mcp", content=b"{nao e json",
                                headers={"Authorization": f"Bearer {cenario['token']}",
                                         "Content-Type": "application/json"})
    assert r.status_code == 400 and r.json()["error"]["code"] == -32700
    assert sem_sessao(client).get("/mcp").status_code == 405


def test_lote_de_mensagens(client, cenario):
    r = sem_sessao(client).post("/mcp", headers={"Authorization": f"Bearer {cenario['token']}"},
                                json=[{"jsonrpc": "2.0", "id": 1, "method": "ping"},
                                      {"jsonrpc": "2.0", "method": "notifications/initialized"},
                                      {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}])
    assert [x["id"] for x in r.json()] == [1, 2]


# ────────────────────────── ferramentas com a ACL do dono ──────────────────────────

def test_buscar_trechos_nao_devolve_documento_negado(client, cenario):
    res = rpc(client, cenario["token"], "tools/call", {
        "name": "buscar_trechos", "arguments": {"pergunta": "bomba P-101"}}).json()["result"]
    assert res["isError"] is False
    ids = {t["documento_id"] for t in res["structuredContent"]["trechos"]}
    assert ids == {cenario["bomba"]["id"]}
    assert SEGREDO not in json.dumps(res)


def test_obter_documento_negado_e_nao_encontrado(client, cenario):
    for alvo in (cenario["secreto"]["codigo"], "NAO-EXISTE-123"):
        res = rpc(client, cenario["token"], "tools/call", {
            "name": "obter_documento", "arguments": {"documento": alvo}}).json()["result"]
        assert res["isError"] is True and "não encontrado" in res["content"][0]["text"]
    ok = rpc(client, cenario["token"], "tools/call", {
        "name": "obter_documento", "arguments": {"documento": cenario["bomba"]["codigo"]}}
    ).json()["result"]
    assert ok["structuredContent"]["codigo"] == cenario["bomba"]["codigo"]
    assert json.loads(ok["content"][0]["text"])["id"] == cenario["bomba"]["id"]


def test_buscar_documentos_e_kpis(client, cenario):
    res = rpc(client, cenario["token"], "tools/call", {
        "name": "buscar_documentos", "arguments": {"texto": "bomba"}}).json()["result"]
    assert {x["id"] for x in res["structuredContent"]["linhas"]} == {cenario["bomba"]["id"]}
    kpis = rpc(client, cenario["token"], "tools/call", {
        "name": "consultar_kpis", "arguments": {"chaves": ["documentos"]}}).json()["result"]
    # KPI é agregado e segue a regra dos painéis (escopo por projeto) — ver docs/ia.md.
    assert kpis["structuredContent"]["kpis"][0]["chave"] == "documentos"


def test_argumento_invalido_volta_como_erro_da_ferramenta(client, cenario):
    res = rpc(client, cenario["token"], "tools/call", {
        "name": "listar_documentos", "arguments": {"limite": 0}}).json()["result"]
    assert res["isError"] is True and "mínimo" in res["content"][0]["text"]


def test_chamada_e_auditada_sem_texto_livre(client, db, cenario):
    rpc(client, cenario["token"], "tools/call", {
        "name": "buscar_documentos", "arguments": {"texto": "bomba confidencial"}})
    log = db.query(AuditLog).filter(AuditLog.action == "ia", AuditLog.entity_type == "mcp").one()
    meta = json.loads(log.metadata_json)
    assert meta["ferramenta"] == "buscar_documentos" and meta["canal"] == "mcp-http"
    assert "texto" not in meta["argumentos"] and meta["argumentos"]["texto_tamanho"] == 18
    assert log.user_id == cenario["leitor"].id


def test_cota_por_hora(client, cenario, monkeypatch):
    monkeypatch.setattr(config, "MCP_LIMITE_POR_HORA", 1)
    chamada = {"name": "listar_projetos", "arguments": {}}
    assert rpc(client, cenario["token"], "tools/call", chamada).json()["result"]["isError"] is False
    res = rpc(client, cenario["token"], "tools/call", chamada).json()["result"]
    assert res["isError"] is True and "Limite" in res["content"][0]["text"]


# ────────────────────────── stdio ──────────────────────────

def test_stdio_atende_linha_com_a_mesma_acl(db, cenario):
    import mcp_server

    token = tokens.validar(db, cenario["token"])
    srv = servidor.Servidor(db, PermissionService(db, tokens.dono(db, token)), "mcp-stdio", token.id)
    saida = json.loads(mcp_server.atender_linha(srv, json.dumps({
        "jsonrpc": "2.0", "id": 7, "method": "tools/call",
        "params": {"name": "buscar_trechos", "arguments": {"pergunta": "P-101"}}})))
    assert saida["id"] == 7 and SEGREDO not in json.dumps(saida)
    assert mcp_server.atender_linha(srv, '{"jsonrpc":"2.0","method":"notifications/x"}') is None
    assert json.loads(mcp_server.atender_linha(srv, "{"))["error"]["code"] == -32700


# ────────────────────────── agregações, lixeira e listagem do admin ──────────────────────────

def _chamar(client, token, nome, argumentos=None):
    res = rpc(client, token, "tools/call", {"name": nome, "arguments": argumentos or {}})
    assert res.status_code == 200, res.text
    return res.json()["result"]


def test_contagem_e_lista_nao_incluem_documento_negado(client, cenario):
    """Agregação também é ACL: o documento negado não entra nem na contagem."""
    contagem = _chamar(client, cenario["token"], "contar_documentos",
                       {"agrupar_por": "projeto"})["structuredContent"]
    assert contagem["total"] == 1
    assert sum(g["total"] for g in contagem["grupos"]) == 1
    lista = _chamar(client, cenario["token"], "listar_documentos")["structuredContent"]
    assert [d["id"] for d in lista["linhas"]] == [cenario["bomba"]["id"]]
    assert cenario["secreto"]["codigo"] not in json.dumps(lista)


def test_projeto_sem_leitura_nao_aparece_nem_por_nome(client, db, cenario, hierarquia):
    from indoc.permissions.models import ACLEntry

    db.add(ACLEntry(subject_type="usuario", subject_id=cenario["leitor"].id,
                    resource_type="projeto", resource_id=hierarquia["projeto_id"],
                    permission="read", allow=False))
    db.commit()
    projetos = _chamar(client, cenario["token"], "listar_projetos")["structuredContent"]
    assert hierarquia["projeto_id"] not in {p["id"] for p in projetos["linhas"]}
    res = _chamar(client, cenario["token"], "contar_documentos",
                  {"projeto": "Ponte"})
    assert res["isError"] is True and "não encontrado" in res["content"][0]["text"]
    trechos = _chamar(client, cenario["token"], "buscar_trechos", {"pergunta": "bomba P-101"})
    assert trechos["structuredContent"]["trechos"] == []


def test_documento_na_lixeira_some_das_ferramentas(client, h_admin, cenario):
    r = client.delete(f"/documentos/{cenario['bomba']['id']}", headers=h_admin,
                      params={"motivo": "teste do MCP"})
    assert r.status_code == 200, r.text
    trechos = _chamar(client, cenario["token"], "buscar_trechos", {"pergunta": "bomba P-101"})
    assert trechos["structuredContent"]["trechos"] == []
    doc = _chamar(client, cenario["token"], "obter_documento",
                  {"documento": cenario["bomba"]["codigo"]})
    assert doc["isError"] is True
    assert _chamar(client, cenario["token"], "contar_documentos")["structuredContent"]["total"] == 0


def test_admin_lista_tokens_de_todos_com_o_dono(client, cenario, h_comum, h_admin):
    criar_token(client, h_comum, "Agente ERP")
    todos = client.get("/mcp/tokens", headers=h_admin, params={"todos": True}).json()
    assert {(t["nome"], t["usuario_nome"]) for t in todos} == {
        ("Claude Desktop", "leitor"), ("Agente ERP", "comum1")}
    # Sem ser admin, `todos` não amplia nada.
    meus = client.get("/mcp/tokens", headers=h_comum, params={"todos": True}).json()
    assert [t["nome"] for t in meus] == ["Agente ERP"]
