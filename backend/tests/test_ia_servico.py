"""FASES 71 e 75–79 — AIService: disponibilidade, limites, auditoria,
consultas estruturadas, indicadores, comparação, resumo, sugestões e
provedores (sem rede: `httpx.post` é substituído)."""
import json
from datetime import date, timedelta

import httpx
import pytest
from conftest import auth, criar_usuario, enviar_documento, token_de
from test_ia_rag import SEGREDO, enviar_txt, negar

import config
from indoc.ai import ferramentas, provedores
from indoc.ai.models import SugestaoIA
from indoc.audit.models import AuditLog
from indoc.documents.models import Documento


@pytest.fixture(autouse=True)
def _reset_provedor():
    yield
    provedores.definir_provedor(None)
    provedores.definir_embedding(None)


@pytest.fixture
def ia_local():
    provedores.definir_provedor(provedores.Local())


@pytest.fixture
def falso():
    from test_ia_rag import LLMFalso

    f = LLMFalso()
    provedores.definir_provedor(f)
    return f


def _item(db, slug, nome):
    return next(i.id for i in ferramentas.itens_taxonomia(db, slug) if i.nome == nome)


@pytest.fixture
def carteira(client, db, h_comum, hierarquia, fluxo_inicial):
    """Três documentos: um mecânico atrasado, um mecânico em dia, um elétrico atrasado."""
    docs = [enviar_txt(client, h_comum, hierarquia, n, f"Conteudo {n}", f"{i}.txt")
            for i, n in enumerate(("Bomba atrasada", "Bomba em dia", "Painel atrasado"))]
    mec, ele = _item(db, "disciplina", "Mecânica"), _item(db, "disciplina", "Elétrica")
    hoje = date.today()
    for d, disc, prev in zip(docs, (mec, mec, ele),
                             (hoje - timedelta(days=10), hoje + timedelta(days=30),
                              hoje - timedelta(days=5)), strict=True):
        doc = db.get(Documento, d["id"])
        doc.disciplina_id, doc.data_prevista = disc, prev
    db.commit()
    return docs


# ────────────────────────── disponibilidade e limites ──────────────────────────

def test_sem_provedor_responde_503_com_motivo(client, h_comum):
    r = client.post("/ia/chat", headers=h_comum, json={"pergunta": "oi"})
    assert r.status_code == 503 and "IA_PROVIDER" in r.json()["detail"]
    st = client.get("/ia/status", headers=h_comum).json()
    assert st["disponivel"] is False and st["provedor"] == "nenhum"


def test_anthropic_sem_chave_e_indisponivel(client, h_comum, monkeypatch):
    monkeypatch.setattr(config, "IA_PROVIDER", "anthropic")
    monkeypatch.setattr(config, "IA_ANTHROPIC_API_KEY", "")
    r = client.post("/ia/indicadores", headers=h_comum, json={"pergunta": "sla"})
    assert r.status_code == 503 and "IA_ANTHROPIC_API_KEY" in r.json()["detail"]
    st = client.get("/ia/status", headers=h_comum).json()
    assert st["modelo"] == "claude-sonnet-5-5"
    monkeypatch.setattr(config, "IA_ANTHROPIC_API_KEY", "sk-ant-segredo")
    st = client.get("/ia/status", headers=h_comum).json()
    assert st["disponivel"] is True and "sk-ant-segredo" not in json.dumps(st)


def test_pergunta_grande_demais(client, h_comum, ia_local, monkeypatch):
    monkeypatch.setattr(config, "IA_MAX_PERGUNTA_CARACTERES", 10)
    r = client.post("/ia/chat", headers=h_comum, json={"pergunta": "x" * 11})
    assert r.status_code == 413
    assert client.post("/ia/chat", headers=h_comum, json={"pergunta": "  "}).status_code == 400


def test_limite_por_hora(client, h_comum, ia_local, monkeypatch):
    monkeypatch.setattr(config, "IA_LIMITE_POR_HORA", 2)
    for _ in range(2):
        assert client.post("/ia/chat", headers=h_comum, json={"pergunta": "bomba"}).status_code == 200
    r = client.post("/ia/chat", headers=h_comum, json={"pergunta": "bomba"})
    assert r.status_code == 429


def test_auditoria_guarda_hash_e_nao_o_texto(client, db, h_comum, ia_local, monkeypatch):
    client.post("/ia/chat", headers=h_comum, json={"pergunta": "segredo da bomba"})
    log = db.query(AuditLog).filter(AuditLog.action == "ia").one()
    meta = json.loads(log.metadata_json)
    assert meta["operacao"] == "chat" and meta["pergunta_tamanho"] == 16
    assert "pergunta" not in meta and len(meta["pergunta_sha256"]) == 64
    monkeypatch.setattr(config, "IA_AUDITAR_TEXTO", True)
    client.post("/ia/chat", headers=h_comum, json={"pergunta": "segredo da bomba"})
    ultimo = db.query(AuditLog).filter(AuditLog.action == "ia").order_by(AuditLog.id.desc()).first()
    assert json.loads(ultimo.metadata_json)["pergunta"] == "segredo da bomba"


# ────────────────────────── consultas estruturadas (FASE 75) ──────────────────────────

def test_quantos_documentos_mecanicos_atrasados(client, h_comum, carteira, ia_local):
    corpo = client.post("/ia/chat", headers=h_comum, json={
        "pergunta": "Quantos documentos mecânicos estão atrasados?"}).json()
    assert corpo["tipo"] == "estruturada"
    assert corpo["consulta"]["ferramenta"] == "contar_documentos"
    assert corpo["consulta"]["resultado"]["total"] == 1
    assert "Total: 1" in corpo["resposta"]


def test_contagem_nao_inclui_documento_negado(client, db, carteira, ia_local):
    u = criar_usuario(db, "restrito")
    negar(db, u.id, carteira[0]["id"])
    corpo = client.post("/ia/chat", headers=auth(token_de(client, "restrito")), json={
        "pergunta": "Quantos documentos mecânicos estão atrasados?"}).json()
    assert corpo["consulta"]["resultado"]["total"] == 0


def test_lista_de_atrasados_cita_documentos(client, h_comum, carteira, ia_local):
    corpo = client.post("/ia/chat", headers=h_comum,
                        json={"pergunta": "Quais documentos estão atrasados?"}).json()
    assert corpo["consulta"]["ferramenta"] == "listar_documentos"
    ids = {f["documento_id"] for f in corpo["fontes"]}
    assert ids == {carteira[0]["id"], carteira[2]["id"]}
    assert all(f["tipo"] == "registro" for f in corpo["fontes"])


def test_aguardando_aprovacao_ha_mais_de_n_dias(client, db, h_comum, carteira, fluxo_inicial,
                                                ia_local):
    from indoc.workflow.models import Atividade

    db.get(Atividade, fluxo_inicial["aprovacao_id"]).tipo = "aprovacao"
    doc = db.get(Documento, carteira[1]["id"])
    doc.atividade_atual_id = fluxo_inicial["aprovacao_id"]
    doc.created_at = doc.created_at - timedelta(days=12)
    db.commit()
    corpo = client.post("/ia/chat", headers=h_comum, json={
        "pergunta": "Quais documentos aguardam aprovação há mais de 7 dias?"}).json()
    assert corpo["consulta"]["ferramenta"] == "aguardando_aprovacao"
    assert corpo["consulta"]["argumentos"]["dias_minimos"] == 7
    linhas = corpo["consulta"]["resultado"]["linhas"]
    assert [x["id"] for x in linhas] == [carteira[1]["id"]] and linhas[0]["dias_aguardando"] >= 12


def test_fornecedores_com_comentarios_abertos(client, h_comum, carteira, ia_local):
    corpo = client.post("/ia/chat", headers=h_comum, json={
        "pergunta": "Quais fornecedores possuem comentários abertos?"}).json()
    assert corpo["consulta"]["ferramenta"] == "fornecedores_com_comentarios_abertos"
    assert "erro" not in corpo["consulta"]


def test_planejador_do_modelo_escolhe_ferramenta(client, h_comum, carteira, falso):
    falso.respostas = ['{"ferramenta": "contar_documentos", "argumentos": '
                       '{"situacao": "atrasados", "disciplina": "mecanica"}}',
                       "Há 1 documento mecânico atrasado."]
    corpo = client.post("/ia/chat", headers=h_comum,
                        json={"pergunta": "quantos mecanicos atrasados?"}).json()
    assert corpo["consulta"]["resultado"]["total"] == 1
    assert corpo["resposta"] == "Há 1 documento mecânico atrasado."
    assert "<dados>" in falso.chamadas[1]["mensagens"][0]["content"]
    assert "SQL" in falso.chamadas[0]["sistema"]


def test_argumento_inventado_pelo_modelo_e_recusado(client, h_comum, carteira, falso):
    falso.respostas = ['{"ferramenta": "contar_documentos", "argumentos": '
                       '{"sql": "SELECT * FROM usuarios"}}']
    corpo = client.post("/ia/chat", headers=h_comum, json={"pergunta": "quantos?"}).json()
    assert "Argumento desconhecido" in corpo["resposta"] and corpo["consulta"]["erro"]
    assert len(falso.chamadas) == 1


def test_ferramenta_inexistente_cai_no_rag(client, h_comum, carteira, falso):
    falso.respostas = ['{"ferramenta": "executar_sql", "argumentos": {"q": "DROP TABLE x"}}']
    corpo = client.post("/ia/chat", headers=h_comum, json={"pergunta": "orcamento xyzw"}).json()
    assert corpo["tipo"] == "sem_referencia" and corpo["consulta"] is None


def test_ferramentas_so_leem_e_validam_tipos():
    cat = ferramentas.catalogo()
    assert "buscar_trechos" in cat and "obter_documento" in cat and "listar_tarefas" in cat
    with pytest.raises(ferramentas.ErroFerramenta):
        cat["listar_documentos"].validar({"limite": "muitos"})
    with pytest.raises(ferramentas.ErroFerramenta):
        cat["contar_documentos"].validar({"situacao": "deletados"})
    assert cat["listar_documentos"].validar({"limite": "5"})["limite"] == 5


# ────────────────────────── indicadores (FASE 79) ──────────────────────────

def test_atraso_do_projeto_por_disciplina(client, h_comum, carteira, ia_local):
    r = client.post("/ia/indicadores", headers=h_comum, json={
        "pergunta": "Mostre atraso documental do Projeto Ponte por disciplina."})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["consulta"]["ferramenta"] == "kpi_por_grupo"
    res = corpo["consulta"]["resultado"]
    assert res["kpi"] == "atraso_medio" and res["agrupado_por"] == "disciplina"
    assert {x["grupo"] for x in res["linhas"]} == {"Mecânica", "Elétrica"}
    assert "Atraso médio por disciplina" in corpo["resposta"]


def test_indicadores_sem_kpi_citado_traz_todos(client, h_comum, carteira, ia_local):
    corpo = client.post("/ia/indicadores", headers=h_comum,
                        json={"pergunta": "como estamos?"}).json()
    assert corpo["consulta"]["ferramenta"] == "consultar_kpis"
    assert len(corpo["consulta"]["resultado"]["kpis"]) >= 5


def test_indicadores_com_modelo_so_le_numeros_calculados(client, h_comum, carteira, falso):
    falso.respostas = ['{"ferramenta": "consultar_kpis", "argumentos": {"chaves": ["sla"]}}',
                       "O SLA está sem amostra."]
    corpo = client.post("/ia/indicadores", headers=h_comum, json={"pergunta": "sla?"}).json()
    assert corpo["resposta"] == "O SLA está sem amostra."
    assert "não calcule" in falso.chamadas[1]["sistema"]


# ────────────────────────── comparação de revisões (FASE 76) ──────────────────────────

def _nova_revisao(client, h_admin, doc_id, nome, conteudo: str):
    client.post(f"/documentos/{doc_id}/transitar", headers=h_admin, json={"acao": "aprovado"})
    client.post(f"/documentos/{doc_id}/transitar", headers=h_admin, json={"acao": "reprovado"})
    r = client.post(f"/documentos/{doc_id}/upload-revisao", headers=h_admin,
                    files={"arquivo": (nome, conteudo.encode(), "text/plain")})
    assert r.status_code == 200, r.text


@pytest.fixture
def revisado(client, h_admin, hierarquia, fluxo_inicial):
    doc = enviar_txt(client, h_admin, hierarquia, "Memorial bomba",
                     "Bomba P-101\nVazao 100 m3/h\nMotor 15 kW\nSelo simples", "mem.txt")
    _nova_revisao(client, h_admin, doc["id"], "mem.txt",
                  "Bomba P-101\nVazao 120 m3/h\nMotor 15 kW\nInversor de frequencia")
    return doc


def test_comparacao_extrativa_com_referencias(client, h_admin, revisado, ia_local):
    r = client.post(f"/ia/documentos/{revisado['id']}/comparar", headers=h_admin,
                    json={"revisao_a": 0, "revisao_b": 1})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["itens"][0]["ref"] == "M1" and corpo["itens"][0]["arquivo_b"] == "mem.txt"
    assert corpo["totais"]["alterado"] >= 1
    assert "Vazao 120" in corpo["resposta"] and "[M1]" in corpo["resposta"]


def test_comparacao_com_modelo_cita_mudancas(client, h_admin, revisado, falso):
    falso.respostas = ["Alterado: vazão passou de 100 para 120 m3/h [M1]."]
    corpo = client.post(f"/ia/documentos/{revisado['id']}/comparar", headers=h_admin,
                        json={"revisao_a": 0, "revisao_b": 1}).json()
    assert corpo["itens"][0]["citada"] is True
    assert "<mudancas>" in falso.chamadas[0]["mensagens"][0]["content"]


def test_comparacao_exige_leitura_e_revisao_existente(client, db, h_admin, revisado, ia_local):
    u = criar_usuario(db, "curioso")
    negar(db, u.id, revisado["id"])
    r = client.post(f"/ia/documentos/{revisado['id']}/comparar",
                    headers=auth(token_de(client, "curioso")), json={"revisao_a": 0, "revisao_b": 1})
    assert r.status_code == 404
    r = client.post(f"/ia/documentos/{revisado['id']}/comparar", headers=h_admin,
                    json={"revisao_a": 0, "revisao_b": 9})
    assert r.status_code == 404


# ────────────────────────── resumo (FASE 74) ──────────────────────────

def test_resumo_extrativo_com_fontes(client, h_admin, revisado, ia_local):
    corpo = client.post(f"/ia/documentos/{revisado['id']}/resumo", headers=h_admin).json()
    assert corpo["fontes"][0]["tipo"] == "ficha" and "[F1]" in corpo["resposta"]
    # Só a revisão atual entra: o texto antigo ("Selo simples") não.
    assert "Selo simples" not in json.dumps(corpo) and "Inversor" in json.dumps(corpo)


def test_resumo_com_modelo(client, h_admin, revisado, falso):
    falso.respostas = ["Memorial da bomba P-101 [F2]."]
    corpo = client.post(f"/ia/documentos/{revisado['id']}/resumo", headers=h_admin).json()
    assert corpo["resposta"].startswith("Memorial") and corpo["modelo"] == "falso-1"
    assert any(f["citada"] for f in corpo["fontes"])


# ────────────────────────── sugestões (FASES 77 e 78) ──────────────────────────

@pytest.fixture
def memorial(client, h_admin, hierarquia, fluxo_inicial):
    return enviar_txt(client, h_admin, hierarquia, "Doc 001",
                      "Memorial descritivo das bombas centrifugas\n"
                      "Bomba P-101 e bomba P-102 com mancal e rotor; vazao 120 m3/h.\n"
                      "Compressor K-201 da area mecanica.", "m.txt")


def test_sugestoes_locais_nao_gravam_no_documento(client, db, h_admin, memorial, ia_local):
    r = client.post(f"/ia/documentos/{memorial['id']}/sugestoes", headers=h_admin)
    assert r.status_code == 201, r.text
    por_campo = {s["campo"]: s for s in r.json()}
    assert por_campo["disciplina"]["rotulo"] == "Mecânica"
    assert por_campo["tipo_documental"]["rotulo"] == "Memorial"
    assert 0 < por_campo["disciplina"]["confianca"] <= 0.95
    assert {"P-101", "P-102", "K-201"} <= set(por_campo["equipamento"]["valor"])
    assert all(s["status"] == "pendente" for s in r.json())
    db.expire_all()
    assert db.get(Documento, memorial["id"]).disciplina_id is None


def test_aceitar_grava_com_auditoria_e_rejeitar_registra(client, db, h_admin, memorial, ia_local):
    sugs = {s["campo"]: s for s in client.post(
        f"/ia/documentos/{memorial['id']}/sugestoes", headers=h_admin).json()}
    r = client.post(f"/ia/sugestoes/{sugs['disciplina']['id']}/decisao", headers=h_admin,
                    json={"aceitar": True})
    assert r.status_code == 200 and r.json()["aplicada"] is True
    db.expire_all()
    assert db.get(Documento, memorial["id"]).disciplina_id == sugs["disciplina"]["valor"]
    log = db.query(AuditLog).filter(AuditLog.action == "alteracao_metadata").one()
    assert json.loads(log.metadata_json)["via"] == "sugestao_ia"

    r = client.post(f"/ia/sugestoes/{sugs['tags']['id']}/decisao", headers=h_admin,
                    json={"aceitar": False, "observacao": "genérico demais"})
    assert r.json()["status"] == "rejeitada"
    r = client.post(f"/ia/sugestoes/{sugs['tags']['id']}/decisao", headers=h_admin,
                    json={"aceitar": True})
    assert r.status_code == 400
    pendentes = client.get(f"/ia/documentos/{memorial['id']}/sugestoes", headers=h_admin).json()
    assert {s["campo"] for s in pendentes}.isdisjoint({"disciplina", "tags"})


def test_decidir_exige_manage_metadata(client, h_admin, h_comum, memorial, ia_local):
    sug = client.post(f"/ia/documentos/{memorial['id']}/sugestoes", headers=h_admin).json()[0]
    r = client.post(f"/ia/sugestoes/{sug['id']}/decisao", headers=h_comum, json={"aceitar": True})
    assert r.status_code == 403


def test_valor_inventado_pelo_modelo_e_descartado(client, h_admin, memorial, falso):
    falso.respostas = [json.dumps({
        "disciplina": {"valor": "Hidráulica", "confianca": 0.99},
        "tipo_documental": {"valor": "memorial", "confianca": 1.7},
        "fornecedor": {"valor": "Empresa Fantasma", "confianca": 0.9},
        "titulo": {"valor": "Memorial das bombas", "confianca": 0.8}})]
    sugs = {s["campo"]: s for s in client.post(
        f"/ia/documentos/{memorial['id']}/sugestoes", headers=h_admin).json()}
    assert "disciplina" not in sugs and "fornecedor" not in sugs
    assert sugs["tipo_documental"]["rotulo"] == "Memorial" and sugs["tipo_documental"]["confianca"] == 1.0
    assert sugs["titulo"]["aplicavel"] is False


def test_nova_geracao_substitui_pendentes(client, db, h_admin, memorial, ia_local):
    client.post(f"/ia/documentos/{memorial['id']}/sugestoes", headers=h_admin)
    client.post(f"/ia/documentos/{memorial['id']}/sugestoes", headers=h_admin)
    assert db.query(SugestaoIA).filter(SugestaoIA.status == "substituida").count() >= 3


def test_regra_explicita_autoaplica_no_upload(client, db, h_admin, hierarquia, fluxo_inicial,
                                             ia_local, monkeypatch):
    monkeypatch.setattr(config, "IA_SUGERIR_NO_UPLOAD", True)
    monkeypatch.setattr(config, "IA_AUTOAPLICAR_CAMPOS", ["disciplina"])
    monkeypatch.setattr(config, "IA_AUTOAPLICAR_CONFIANCA", 0.3)
    doc = enviar_txt(client, h_admin, hierarquia, "Lista eletrica",
                     "Painel eletrico com disjuntor e transformador; cabo de tensao.", "e.txt")
    db.expire_all()
    assert db.get(Documento, doc["id"]).disciplina_id == _item(db, "disciplina", "Elétrica")
    s = db.query(SugestaoIA).filter(SugestaoIA.campo == "disciplina").one()
    assert s.status == "aplicada_regra" and s.aplicada
    tipo = db.query(SugestaoIA).filter(SugestaoIA.campo == "tipo_documental").one()
    assert tipo.status == "pendente"                  # fora da regra: só sugestão


# ────────────────────────── provedores (sem rede) ──────────────────────────

class _Resp:
    def __init__(self, status, dados):
        self.status_code, self._dados, self.text = status, dados, json.dumps(dados)

    def json(self):
        return self._dados


def test_anthropic_monta_a_requisicao_e_le_so_o_texto(monkeypatch):
    enviado = {}

    def post(url, json=None, headers=None, timeout=None):
        enviado.update(url=url, corpo=json, headers=headers)
        return _Resp(200, {"model": "claude-sonnet-5-5", "stop_reason": "end_turn",
                           "content": [{"type": "thinking", "thinking": ""},
                                       {"type": "text", "text": "Resposta [F1]"}],
                           "usage": {"input_tokens": 50, "output_tokens": 9}})

    monkeypatch.setattr(httpx, "post", post)
    r = provedores.Anthropic(chave="k").gerar("sis", [{"role": "user", "content": "oi"}])
    assert r.texto == "Resposta [F1]" and r.tokens_entrada == 50
    assert enviado["url"].endswith("/v1/messages")
    assert enviado["corpo"]["model"] == "claude-sonnet-5-5" and enviado["corpo"]["system"] == "sis"
    assert enviado["corpo"]["fallbacks"] == "default"
    assert enviado["headers"]["anthropic-beta"] == "server-side-fallback-2026-07-01"
    assert enviado["corpo"]["output_config"] == {"effort": "low"}
    assert "temperature" not in enviado["corpo"]


def test_anthropic_recusa_e_erro_viram_erro_provedor(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: _Resp(
        200, {"stop_reason": "refusal", "stop_details": {"category": "cyber"}, "content": []}))
    with pytest.raises(provedores.ErroProvedor):
        provedores.Anthropic(chave="k").gerar("s", [{"role": "user", "content": "x"}])
    monkeypatch.setattr(httpx, "post", lambda *a, **k: _Resp(401, {"error": "x"}))
    with pytest.raises(provedores.ErroProvedor, match="credencial"):
        provedores.Anthropic(chave="k").gerar("s", [{"role": "user", "content": "x"}])


def test_openai_compativel(monkeypatch):
    enviado = {}

    def post(url, json=None, headers=None, timeout=None):
        enviado.update(url=url, corpo=json, headers=headers)
        return _Resp(200, {"model": "m", "choices": [{"message": {"content": "ok"}}],
                           "usage": {"prompt_tokens": 3, "completion_tokens": 1}})

    monkeypatch.setattr(httpx, "post", post)
    p = provedores.OpenAICompativel(chave="", modelo="llama", url="http://localhost:11434/v1")
    assert p.disponivel()
    assert p.gerar("sis", [{"role": "user", "content": "oi"}]).texto == "ok"
    assert enviado["corpo"]["messages"][0] == {"role": "system", "content": "sis"}
    assert "authorization" not in enviado["headers"]
    assert not provedores.OpenAICompativel(chave="", modelo="").disponivel()


def test_status_nao_vaza_conteudo_negado(client, db, h_comum, hierarquia, fluxo_inicial, ia_local):
    """Sanidade do 'não encontrado': o documento negado responde igual ao inexistente."""
    doc = enviar_documento(client, h_comum, hierarquia, nome="X", arquivos=[
        ("arquivos", ("s.txt", SEGREDO.encode(), "text/plain"))])
    u = criar_usuario(db, "outro")
    negar(db, u.id, doc["id"])
    h = auth(token_de(client, "outro"))
    a = client.post(f"/ia/documentos/{doc['id']}/sugestoes", headers=h)
    b = client.post("/ia/documentos/99999/sugestoes", headers=h)
    assert a.status_code == b.status_code == 404 and a.json()["detail"] == b.json()["detail"]
