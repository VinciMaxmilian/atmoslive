"""FASES 49, 55 e 56 — processos genéricos, webhooks e integrações."""
import hashlib
import hmac
import json

import httpx
import pytest
from conftest import auth, criar_usuario, token_de

import config
from indoc.integrations import entrega as entregador
from indoc.integrations.models import WebhookEntrega

# ────────────────────────── fluxo de um processo MOC ──────────────────────────

@pytest.fixture
def fluxo_moc(client, h_admin, db):
    """Solicitação → (decisão por valor) → Aprovação gerencial | Execução → Fim."""
    from indoc.permissions.models import Grupo, UsuarioGrupo

    gerencia = Grupo(nome="Gerência")
    db.add(gerencia)
    db.commit()
    gerente = criar_usuario(db, "gerente")
    db.add(UsuarioGrupo(usuario_id=gerente.id, grupo_id=gerencia.id))
    db.commit()

    fluxo = client.post("/workflow/fluxos", headers=h_admin, json={"nome": "MOC"}).json()

    def no(nome, tipo, ordem, **extra):
        return client.post("/workflow/atividades", headers=h_admin, json={
            "nome": nome, "fluxo_id": fluxo["id"], "tipo": tipo, "ordem": ordem, **extra}).json()

    solic = no("Solicitação", "atividade", 1, modo_responsavel="originador_documento")
    decide = no("Triagem por valor", "decisao", 2)
    gerencial = no("Aprovação gerencial", "aprovacao", 3, modo_responsavel="grupo",
                   grupo_id=gerencia.id)
    execucao = no("Execução", "atividade", 4)
    fim = no("Concluído", "fim", 5)

    def seta(o, d, acao, **extra):
        r = client.post("/workflow/transicoes", headers=h_admin, json={
            "atividade_origem_id": o["id"], "atividade_destino_id": d["id"], "acao": acao, **extra})
        assert r.status_code == 200, r.text

    seta(solic, decide, "enviar")
    seta(decide, gerencial, "automatico", prioridade=10,
         condicao_json={"campo": "campo:valor", "op": ">", "valor": 100000})
    seta(decide, execucao, "automatico", prioridade=20)
    seta(gerencial, execucao, "aprovado")
    seta(gerencial, solic, "reprovado")
    seta(execucao, fim, "concluir")
    return {"fluxo_id": fluxo["id"], "gerente": gerente}


@pytest.fixture
def definicao(client, h_admin, fluxo_moc):
    r = client.post("/processos/definicoes", headers=h_admin, json={
        "codigo": "MOC", "nome": "Gestão de mudança", "fluxo_id": fluxo_moc["fluxo_id"],
        "campos": [
            {"chave": "valor", "nome": "Valor estimado", "tipo": "moeda", "obrigatorio": True},
            {"chave": "area", "nome": "Área", "tipo": "select", "opcoes": ["Utilidades", "Processo"]},
        ],
    })
    assert r.status_code == 201, r.text
    return r.json()


def iniciar(client, h, definicao, valor="5000", titulo="Trocar válvula XV-200"):
    return client.post("/processos", headers=h, json={
        "definicao_id": definicao["id"], "titulo": titulo, "valores": {"valor": valor}})


# ────────────────────────── processos (FASE 49) ──────────────────────────

def test_iniciar_numera_e_para_na_primeira_etapa(client, h_comum, definicao):
    r = iniciar(client, h_comum, definicao)
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["numero"].startswith("MOC-") and p["numero"].endswith("-0001")
    assert p["atividade"] == "Solicitação" and p["minha_vez"] is True
    assert p["valores"]["valor"] == "5000.00"
    assert iniciar(client, h_comum, definicao).json()["numero"].endswith("-0002")


def test_campos_validados_como_no_form_builder(client, h_comum, definicao):
    r = client.post("/processos", headers=h_comum, json={
        "definicao_id": definicao["id"], "titulo": "Sem valor", "valores": {"area": "Marte"}})
    assert r.status_code == 422
    erros = r.json()["detail"]["erros"]
    assert "valor" in erros and "area" in erros


def test_decisao_por_valor_roteia_para_gerencia(client, h_comum, definicao, fluxo_moc):
    """O exemplo do plano: valor acima de X vai para aprovação gerencial."""
    alto = iniciar(client, h_comum, definicao, valor="250000").json()
    r = client.post(f"/processos/{alto['id']}/acoes", headers=h_comum, json={"acao": "enviar"})
    assert r.json()["atividade"] == "Aprovação gerencial"
    assert r.json()["minha_vez"] is False and r.json()["detentores"] == ["gerente"]

    baixo = iniciar(client, h_comum, definicao, valor="500").json()
    r = client.post(f"/processos/{baixo['id']}/acoes", headers=h_comum, json={"acao": "enviar"})
    assert r.json()["atividade"] == "Execução"


def test_so_quem_detem_a_etapa_age(client, db, h_comum, definicao):
    p = iniciar(client, h_comum, definicao, valor="250000").json()
    client.post(f"/processos/{p['id']}/acoes", headers=h_comum, json={"acao": "enviar"})
    r = client.post(f"/processos/{p['id']}/acoes", headers=h_comum, json={"acao": "aprovado"})
    assert r.status_code == 403

    h_gerente = auth(token_de(client, "gerente"))
    tarefas = client.get("/processos", headers=h_gerente, params={"escopo": "tarefas"}).json()
    assert [t["id"] for t in tarefas] == [p["id"]]
    r = client.post(f"/processos/{p['id']}/acoes", headers=h_gerente,
                    json={"acao": "aprovado", "observacao": "ok"})
    assert r.status_code == 200 and r.json()["atividade"] == "Execução"


def test_ciclo_completo_conclui_e_guarda_historico(client, h_comum, definicao):
    p = iniciar(client, h_comum, definicao).json()
    client.post(f"/processos/{p['id']}/acoes", headers=h_comum, json={"acao": "enviar"})
    r = client.post(f"/processos/{p['id']}/acoes", headers=h_comum, json={"acao": "concluir"})
    final = r.json()
    assert final["status"] == "concluido" and final["concluido_em"]
    assert [t["acao"] for t in final["tarefas"]] == ["enviar", "concluir"]
    assert final["acoes"] == []


def test_acao_inexistente(client, h_comum, definicao):
    p = iniciar(client, h_comum, definicao).json()
    r = client.post(f"/processos/{p['id']}/acoes", headers=h_comum, json={"acao": "voar"})
    assert r.status_code == 400


def test_processo_alheio_nao_aparece(client, db, h_comum, definicao):
    p = iniciar(client, h_comum, definicao).json()
    criar_usuario(db, "curioso")
    h = auth(token_de(client, "curioso"))
    assert client.get(f"/processos/{p['id']}", headers=h).status_code == 404
    assert client.get("/processos", headers=h, params={"escopo": "todos"}).json() == []


def test_anexo_e_cancelamento(client, h_comum, definicao):
    p = iniciar(client, h_comum, definicao).json()
    r = client.post(f"/processos/{p['id']}/anexos", headers=h_comum,
                    files={"arquivo": ("croqui.pdf", b"%PDF croqui", "application/pdf")})
    assert r.status_code == 201
    anexo = r.json()["id"]
    baixado = client.get(f"/processos/{p['id']}/anexos/{anexo}", headers=h_comum)
    assert baixado.content == b"%PDF croqui"

    r = client.post(f"/processos/{p['id']}/cancelar", headers=h_comum, json={"motivo": "duplicado"})
    assert r.json()["status"] == "cancelado"
    r = client.post(f"/processos/{p['id']}/anexos", headers=h_comum,
                    files={"arquivo": ("x.pdf", b"x", "application/pdf")})
    assert r.status_code == 400


def test_definicao_exige_manage_workflow_e_campos_validos(client, h_comum, h_admin, fluxo_moc):
    corpo = {"codigo": "RNC", "nome": "Não conformidade", "fluxo_id": fluxo_moc["fluxo_id"]}
    assert client.post("/processos/definicoes", headers=h_comum, json=corpo).status_code == 403
    r = client.post("/processos/definicoes", headers=h_admin,
                    json={**corpo, "campos": [{"chave": "a b", "tipo": "text"}]})
    assert r.status_code == 400
    r = client.post("/processos/definicoes", headers=h_admin,
                    json={**corpo, "campos": [{"chave": "x", "tipo": "select"}]})
    assert r.status_code == 400


def test_detentor_recebe_notificacao(client, db, h_comum, definicao, fluxo_moc):
    from indoc.collab.models import Notification

    p = iniciar(client, h_comum, definicao, valor="250000").json()
    client.post(f"/processos/{p['id']}/acoes", headers=h_comum, json={"acao": "enviar"})
    n = db.query(Notification).filter(Notification.usuario_id == fluxo_moc["gerente"].id).all()
    assert n and n[-1].tipo == "processo"


# ────────────────────────── webhooks (FASE 55) ──────────────────────────

@pytest.fixture
def receptor(monkeypatch):
    """Recebe as entregas no lugar da rede."""
    monkeypatch.setattr(config, "WEBHOOK_PERMITIR_REDE_INTERNA", True)
    recebidos, respostas = [], []

    def handler(request: httpx.Request):
        recebidos.append(request)
        return respostas.pop(0) if respostas else httpx.Response(200)

    monkeypatch.setattr(entregador, "_transporte", httpx.MockTransport(handler))
    return {"recebidos": recebidos, "respostas": respostas}


def webhook(client, h, eventos, url="http://erp.local/indoc"):
    r = client.post("/integracoes/webhooks", headers=h,
                    json={"nome": "ERP", "url": url, "eventos": eventos})
    assert r.status_code == 201, r.text
    return r.json()


def test_segredo_aparece_uma_vez(client, h_admin, receptor):
    w = webhook(client, h_admin, ["aprovado"])
    assert len(w["segredo"]) > 20
    lista = client.get("/integracoes/webhooks", headers=h_admin).json()
    assert "segredo" not in lista[0] and lista[0]["segredo_prefixo"].endswith("…")


def test_entrega_assinada_com_hmac(client, h_admin, receptor, hierarquia, fluxo_inicial):
    from conftest import enviar_documento

    w = webhook(client, h_admin, ["documento_criado"])
    enviar_documento(client, h_admin, hierarquia, nome="Memorial do webhook")
    req = receptor["recebidos"][-1]
    corpo = req.content
    assert json.loads(corpo)["evento"] == "documento_criado"
    assert json.loads(corpo)["dados"]["titulo"] == "Memorial do webhook"
    esperado = hmac.new(w["segredo"].encode(), f"{req.headers['X-Indoc-Timestamp']}.".encode() + corpo,
                        hashlib.sha256).hexdigest()
    assert req.headers["X-Indoc-Assinatura"] == f"sha256={esperado}"


def test_falha_agenda_retry_e_morre_no_fim(client, db, h_admin, receptor):
    w = webhook(client, h_admin, ["grd_emitida"])
    receptor["respostas"].extend([httpx.Response(500)] * 10)
    r = client.post(f"/integracoes/webhooks/{w['id']}/testar", headers=h_admin).json()
    assert r["status"] == "pendente" and r["tentativas"] == 1 and r["proxima_tentativa_em"]
    e = db.get(WebhookEntrega, r["id"])
    for _ in range(entregador.MAX_TENTATIVAS):
        e.status = "pendente"
        entregador.entregar(db, e)
        if e.status == "morta":
            break
    assert e.status == "morta" and e.tentativas == entregador.MAX_TENTATIVAS

    # Dead-letter: reenvio manual volta a tentar.
    receptor["respostas"].clear()
    r = client.post(f"/integracoes/entregas/{e.id}/reenviar", headers=h_admin).json()
    assert r["status"] == "entregue"


def test_aprovacao_publica_evento(client, h_admin, h_comum, receptor, documento):
    webhook(client, h_admin, ["aprovado", "tarefa_criada"])
    client.post(f"/documentos/{documento['id']}/transitar", headers=h_comum, json={"acao": "aprovado"})
    eventos = [json.loads(r.content)["evento"] for r in receptor["recebidos"]]
    assert "aprovado" in eventos and "tarefa_criada" in eventos


def test_url_interna_recusada_por_padrao(client, h_admin, monkeypatch):
    monkeypatch.setattr(config, "WEBHOOK_PERMITIR_REDE_INTERNA", False)
    for url in ("http://127.0.0.1:8000/x", "http://169.254.169.254/latest", "ftp://x.com/a"):
        r = client.post("/integracoes/webhooks", headers=h_admin,
                        json={"nome": "X1", "url": url, "eventos": ["aprovado"]})
        assert r.status_code == 400, url


def test_evento_invalido_e_admin_only(client, h_admin, h_comum, receptor):
    assert client.post("/integracoes/webhooks", headers=h_admin,
                       json={"nome": "X1", "url": "http://a.local", "eventos": ["hackear"]}).status_code == 400
    assert client.get("/integracoes/webhooks", headers=h_comum).status_code == 403


def test_webhook_desativado_nao_recebe(client, h_admin, receptor, hierarquia, fluxo_inicial):
    from conftest import enviar_documento

    w = webhook(client, h_admin, ["documento_criado"])
    client.delete(f"/integracoes/webhooks/{w['id']}", headers=h_admin)
    enviar_documento(client, h_admin, hierarquia, nome="Sem aviso")
    assert receptor["recebidos"] == []


# ────────────────────────── provedores (FASE 56) ──────────────────────────

def test_provedores_listados_com_situacao(client, h_admin):
    provs = {p["nome"]: p for p in client.get("/integracoes/provedores", headers=h_admin).json()}
    assert provs["email"]["configurado"] is False
    assert {"sap", "sap_pm", "sharepoint", "teams", "crm"} <= set(provs)


def test_email_so_para_quem_ligou(client, db, h_admin, monkeypatch, documento, comum):
    """Canal de e-mail das notificações: padrão desligado — sem spam."""
    from indoc.collab import notificacoes
    from indoc.collab.models import PreferenciaNotificacao
    from indoc.integrations import providers

    enviados = []
    monkeypatch.setattr(config, "SMTP_HOST", "smtp.local")
    monkeypatch.setattr(config, "SMTP_REMETENTE", "indoc@local")
    monkeypatch.setattr(providers.EmailProvider, "enviar",
                        lambda self, para, assunto, texto: enviados.append((para, assunto)) or True)

    notificacoes.notificar(db, [comum.id], "comentario", "Primeiro aviso")
    assert enviados == []

    db.add(PreferenciaNotificacao(usuario_id=comum.id, tipo="comentario", interna=True, email=True))
    db.commit()
    notificacoes.notificar(db, [comum.id], "comentario", "Segundo aviso")
    assert enviados == [(comum.email, "[Indoc] Segundo aviso")]
