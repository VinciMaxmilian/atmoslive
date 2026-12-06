"""Módulo Atendimento (Automa na stack do núcleo)."""
import hashlib
import hmac
import json
from datetime import timedelta

import pytest
from atmos_util import usuario_com_perfis

import config
from atmos.atendimento import canais
from atmos.atendimento.models import Conversa, Mensagem
from indoc.ai import provedores
from indoc.core.time import utcnow


class IAFalsa(provedores.ProvedorLLM):
    nome = "falsa"
    modelo = "teste"

    def __init__(self, respostas=None):
        self.respostas = list(respostas or [])
        self.chamadas = []

    def gerar(self, sistema, mensagens, max_tokens=None):
        self.chamadas.append({"sistema": sistema, "mensagens": mensagens})
        texto = self.respostas.pop(0) if self.respostas else "Resposta padrão."
        return provedores.Resposta(texto=texto, provedor=self.nome, modelo=self.modelo)


@pytest.fixture
def enviados():
    lista = []
    canais.definir_envio(lambda contato, texto, canal: lista.append((contato, texto, canal)))
    yield lista
    canais.definir_envio(None)


@pytest.fixture
def ia():
    falsa = IAFalsa()
    provedores.definir_provedor(falsa)
    yield falsa
    provedores.definir_provedor(None)


def evo(texto, contato="5511988887777", nome="Cliente", msg_id=None, extra=None):
    message = {"conversation": texto} if texto is not None else extra
    return {"event": "messages.upsert", "data": {
        "key": {"remoteJid": f"{contato}@s.whatsapp.net", "fromMe": False, "id": msg_id or texto},
        "pushName": nome, "message": message}}


def _ultima_conversa(db):
    db.expire_all()
    return db.query(Conversa).order_by(Conversa.id.desc()).first()


def test_mensagem_respondida_pela_ia(client, db, enviados, ia):
    ia.respostas = ["Olá! Funcionamos das 8h às 18h."]
    r = client.post("/webhook/evolution", json=evo("Qual o horário?"))
    assert r.json() == {"status": "enfileirado"}
    assert enviados == [("5511988887777", "Olá! Funcionamos das 8h às 18h.", "whatsapp")]
    c = _ultima_conversa(db)
    assert c.status == "aberta" and c.nome_contato == "Cliente"
    assert [m.papel for m in c.mensagens] == ["cliente", "assistente"]
    # o histórico vai para a IA
    assert ia.chamadas[0]["mensagens"][-1] == {"role": "user", "content": "Qual o horário?"}


def test_webhook_duplicado_e_ignorados(client, db, enviados, ia):
    client.post("/webhook/evolution", json=evo("Oi", msg_id="abc"))
    client.post("/webhook/evolution", json=evo("Oi", msg_id="abc"))
    assert len(enviados) == 1
    assert client.post("/webhook/evolution", json={"event": "connection.update"}).json()["status"] == "ignorado"
    grupo = evo("oi")
    grupo["data"]["key"]["remoteJid"] = "123@g.us"
    assert client.post("/webhook/evolution", json=grupo).json()["status"] == "ignorado"


def test_pedido_de_humano_escala_e_ia_silencia(client, db, h_admin, enviados, ia):
    client.post("/webhook/evolution", json=evo("quero falar com um atendente"))
    c = _ultima_conversa(db)
    assert c.status == "escalada" and c.motivo_escalada == "pedido_humano"
    assert "transferindo" in enviados[-1][1]
    n = client.get("/notificacoes", headers=h_admin).json()
    assert any(i["tipo"] == "atendimento_escalado" for i in n["itens"])
    client.post("/webhook/evolution", json=evo("alô?", msg_id="m2"))
    assert len(enviados) == 1 and ia.chamadas == []


def test_encerrar_pede_avaliacao_e_grava_nota(client, db, enviados, ia):
    ia.respostas = ["Que bom que resolveu! [[ENCERRAR]]"]
    client.post("/webhook/evolution", json=evo("Resolvido, obrigado"))
    c = _ultima_conversa(db)
    assert c.status == "resolvida" and c.aguardando_avaliacao
    assert [t for _, t, _ in enviados] == ["Que bom que resolveu!",
                                           "De 1 a 5, como você avalia o atendimento? (responda só o número)"]
    client.post("/webhook/evolution", json=evo("5", msg_id="nota"))
    c = _ultima_conversa(db)
    assert c.avaliacao == 5 and not c.aguardando_avaliacao
    assert enviados[-1][1] == "Obrigado pela sua avaliação!"
    # depois disso, mensagem nova = conversa nova
    ia.respostas = ["Claro!"]
    client.post("/webhook/evolution", json=evo("Outra dúvida", msg_id="n2"))
    assert _ultima_conversa(db).id != c.id


def test_transferir_para_equipe(client, db, h_admin, enviados, ia):
    eq = client.post("/atendimento/equipes", headers=h_admin,
                     json={"nome": "Financeiro", "descricao_para_ia": "boletos e pagamentos"}).json()
    ia.respostas = [f"Vou te passar para o financeiro. [[TRANSFERIR:{eq['id']}]]"]
    client.post("/webhook/evolution", json=evo("Preciso da segunda via do boleto"))
    c = _ultima_conversa(db)
    assert c.status == "escalada" and c.equipe_id == eq["id"]
    assert enviados[-1][1] == "Vou te passar para o financeiro."
    assert f"{eq['id']} = Financeiro: boletos e pagamentos" in ia.chamadas[0]["sistema"]


def test_pedido_registrado_pela_ia(client, db, h_admin, enviados, ia):
    ia.respostas = ["Anotei seu pedido!\n[[PEDIDO:agendamento]] Visita técnica na terça às 10h"]
    client.post("/webhook/evolution", json=evo("Quero agendar visita terça 10h"))
    assert enviados[-1][1] == "Anotei seu pedido!"
    pedidos = client.get("/atendimento/pedidos", headers=h_admin).json()
    assert pedidos[0]["tipo"] == "agendamento" and "terça" in pedidos[0]["descricao"]


def test_reembolso_detectado(client, db, h_admin, enviados, ia):
    client.post("/webhook/evolution", json=evo("Meu PIX é 52998224725 no Nubank, quero reembolso"))
    pedidos = client.get("/atendimento/pedidos", headers=h_admin).json()
    assert pedidos[0]["tipo"] == "reembolso" and pedidos[0]["dados"]["banco"] == "nubank"


def test_ia_indisponivel_escala(client, db, enviados):
    provedores.definir_provedor(provedores.Nenhum())
    try:
        client.post("/webhook/evolution", json=evo("Oi"))
    finally:
        provedores.definir_provedor(None)
    c = _ultima_conversa(db)
    assert c.status == "escalada" and c.motivo_escalada == "ia_indisponivel"
    assert enviados[-1][1].startswith("Recebemos sua mensagem")


def test_atendente_responde_e_assume(client, db, h_admin, enviados, ia):
    client.post("/webhook/evolution", json=evo("Oi"))
    c = _ultima_conversa(db)
    r = client.post(f"/atendimento/conversas/{c.id}/responder", json={"texto": "Aqui é a Ana"}, headers=h_admin)
    assert r.status_code == 201
    assert enviados[-1] == ("5511988887777", "Aqui é a Ana", "whatsapp")
    chamadas = len(ia.chamadas)
    client.post("/webhook/evolution", json=evo("Oi Ana", msg_id="m2"))
    assert len(ia.chamadas) == chamadas          # IA calada
    det = client.get(f"/atendimento/conversas/{c.id}", headers=h_admin).json()
    assert [m["papel"] for m in det["mensagens"]][-2:] == ["atendente", "cliente"]
    r = client.post(f"/atendimento/conversas/{c.id}/devolver-ia", headers=h_admin)
    assert r.json()["status"] == "aberta" and r.json()["atendente_id"] is None
    client.post(f"/atendimento/conversas/{c.id}/resolver", headers=h_admin)
    assert client.post(f"/atendimento/conversas/{c.id}/responder", json={"texto": "x"},
                       headers=h_admin).status_code == 409


def test_base_de_conhecimento_entra_no_prompt(client, db, h_admin, enviados, ia):
    r = client.post("/atendimento/conhecimento", headers=h_admin, json={
        "titulo": "Política de trocas", "texto": "Trocas em até 30 dias com nota fiscal."})
    assert r.status_code == 201 and r.json()["status"] == "pronto" and r.json()["trechos"] == 1
    client.post("/webhook/evolution", json=evo("Como funciona a troca de produto?"))
    assert "Trocas em até 30 dias" in ia.chamadas[0]["sistema"]
    msg = db.query(Mensagem).filter_by(papel="assistente").one()
    assert msg.fontes[0]["origem"] == "conhecimento"


def test_upload_conhecimento_txt(client, h_admin):
    r = client.post("/atendimento/conhecimento/upload", headers=h_admin,
                    files={"arquivo": ("faq.txt", b"Entregamos em todo o Brasil.", "text/plain")})
    assert r.status_code == 201 and r.json()["status"] == "pronto"
    r = client.post("/atendimento/conhecimento/upload", headers=h_admin,
                    files={"arquivo": ("x.exe", b"MZ", "application/octet-stream")})
    assert r.status_code == 415


def test_testar_pelo_painel(client, h_admin, ia):
    ia.respostas = ["Teste ok"]
    r = client.post("/atendimento/testar", json={"texto": "oi"}, headers=h_admin)
    assert r.json()["respostas"] == ["Teste ok"]


def test_chat_publico_do_site(client, monkeypatch, ia):
    assert client.post("/atendimento/publico/chat", json={"mensagem": "oi"}).status_code == 503
    monkeypatch.setattr(config, "ATENDIMENTO_CHAVE_PUBLICA", "chave-site")
    assert client.post("/atendimento/publico/chat", json={"mensagem": "oi"},
                       headers={"X-Api-Key": "errada"}).status_code == 401
    ia.respostas = ["Olá, visitante!"]
    r = client.post("/atendimento/publico/chat", json={"mensagem": "oi", "nome": "Visitante"},
                    headers={"X-Api-Key": "chave-site"})
    assert r.status_code == 200 and r.json()["respostas"] == ["Olá, visitante!"]
    cid = r.json()["conversa_id"]
    hist = client.get(f"/atendimento/publico/chat/{cid}/mensagens", headers={"X-Api-Key": "chave-site"}).json()
    assert [m["papel"] for m in hist] == ["cliente", "assistente"]


def test_webhook_meta_verificacao_e_assinatura(client, monkeypatch, enviados, ia):
    monkeypatch.setattr(config, "META_VERIFY_TOKEN", "tok")
    r = client.get("/webhook/meta", params={"hub.mode": "subscribe", "hub.verify_token": "tok",
                                            "hub.challenge": "123"})
    assert r.text == "123"
    assert client.get("/webhook/meta", params={"hub.mode": "subscribe", "hub.verify_token": "x"}).status_code == 403
    monkeypatch.setattr(config, "META_APP_SECRET", "segredo")
    corpo = json.dumps({"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {
        "messages": [{"from": "5511977776666", "type": "text", "text": {"body": "Oi"}, "id": "wamid.1"}],
        "contacts": [{"profile": {"name": "Zé"}}]}}]}]}).encode()
    assert client.post("/webhook/meta", content=corpo,
                       headers={"X-Hub-Signature-256": "sha256=errado"}).status_code == 401
    assin = hmac.new(b"segredo", corpo, hashlib.sha256).hexdigest()
    r = client.post("/webhook/meta", content=corpo, headers={"X-Hub-Signature-256": f"sha256={assin}"})
    assert r.json()["status"] == "enfileirado"
    assert enviados[-1][0] == "5511977776666"


def test_varredura_inatividade(client, db, enviados):
    provedores.definir_provedor(IAFalsa(["ok"]))
    try:
        client.post("/webhook/evolution", json=evo("Oi"))
    finally:
        provedores.definir_provedor(None)
    c = _ultima_conversa(db)
    # cliente mandou outra e ninguém respondeu há 1h
    velho = utcnow() - timedelta(hours=1)
    db.add(Mensagem(conversa_id=c.id, papel="cliente", conteudo="??", criado_em=velho))
    c.atualizado_em = velho
    db.commit()
    from atmos.atendimento import motor
    assert motor.varrer(db)["escaladas"] == 1
    assert _ultima_conversa(db).motivo_escalada == "inatividade"


def test_identifica_pessoa_pelo_telefone(client, db, h_admin, enviados, ia):
    p = client.post("/pessoas", headers=h_admin, json={"nome": "João Cliente", "telefone": "(11) 98888-7777",
                                                       "cargo": "Comprador"}).json()
    ia.respostas = ["Olá João!"]
    client.post("/webhook/evolution", json=evo("Oi"))
    c = _ultima_conversa(db)
    assert c.pessoa_id == p["id"]
    assert "Nome: João Cliente" in ia.chamadas[0]["sistema"]
    assert "CPF" not in ia.chamadas[0]["sistema"]
    r = client.get(f"/pessoas/{p['id']}/atendimento", headers=h_admin).json()
    assert r["conversas"][0]["id"] == c.id


def test_plano_completo_atendimento_humano(client, db, h_admin, enviados, ia):
    """Sem IA no plano: a conversa vai direto para a fila dos atendentes."""
    client.put("/plataforma/plano", json={"plano": "completo"}, headers=h_admin)
    p = client.post("/pessoas", headers=h_admin, json={"nome": "João Cliente", "telefone": "11988887777"}).json()
    client.post("/webhook/evolution", json=evo("Oi, preciso de ajuda"))
    c = _ultima_conversa(db)
    assert c.status == "escalada" and c.motivo_escalada == "atendimento_humano"
    assert c.pessoa_id == p["id"]               # o cadastro continua integrado
    assert enviados[-1][1].startswith("Sua mensagem foi encaminhada")
    client.post("/webhook/evolution", json=evo("alô?", msg_id="m2"))
    assert len(enviados) == 1 and ia.chamadas == []     # sem IA e sem repetir o aviso
    r = client.post(f"/atendimento/conversas/{c.id}/responder", json={"texto": "Olá João"}, headers=h_admin)
    assert r.status_code == 201 and enviados[-1][1] == "Olá João"
    assert client.post("/atendimento/testar", json={"texto": "oi"}, headers=h_admin).status_code == 402


def test_permissoes_do_atendimento(client, db, ia):
    _, h_at = usuario_com_perfis(client, db, "atend1", "atendente")
    assert client.get("/atendimento/conversas", headers=h_at).status_code == 200
    assert client.get("/atendimento/config", headers=h_at).status_code == 403
    _, h_nada = usuario_com_perfis(client, db, "nada1")
    assert client.get("/atendimento/conversas", headers=h_nada).status_code == 403


def test_config_e_resumo(client, h_admin, enviados, ia):
    r = client.put("/atendimento/config", headers=h_admin, json={"prompt_sistema": "Você é da Loja {org}.",
                                                                  "pedir_avaliacao": False})
    assert r.status_code == 200
    ia.respostas = ["Até mais! [[ENCERRAR]]"]
    client.post("/webhook/evolution", json=evo("tchau"))
    assert "Você é da Loja Minha organização." in ia.chamadas[0]["sistema"]
    assert [t for _, t, _ in enviados] == ["Até mais!"]
    res = client.get("/atendimento/resumo", headers=h_admin).json()
    assert res["resolvidas"] == 1 and res["resolvidas_pela_ia_30d"] == 1
