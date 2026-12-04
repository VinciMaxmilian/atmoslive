"""FASE 60 — antivírus: protocolo do clamd, quarentena, bloqueio de leitura e
reverificação.

A assinatura EICAR de verdade não aparece em arquivo nenhum da suíte: o
antivírus da máquina de desenvolvimento apagaria o arquivo de teste. Os
testes usam um marcador inofensivo no lugar dela.
"""
import socket
import threading

import pytest
from conftest import enviar_documento

import config
from indoc import antivirus
from indoc.antivirus import ClamAVProvedor, EicarProvedor, StatusAntivirus, interpretar

MARCADOR = b"MARCADOR-DE-TESTE-DO-ANTIVIRUS-INDOC"


class Detector(EicarProvedor):
    nome = "teste"
    assinatura, rotulo = MARCADOR, "Indoc-Teste"


class Quebrado(antivirus.Provedor):
    nome = "quebrado"

    def verificar(self, caminho):
        return antivirus.Resultado(StatusAntivirus.ERRO, detalhe="clamd indisponível")


@pytest.fixture
def detector(monkeypatch):
    monkeypatch.setattr(antivirus, "provedor", lambda: Detector())


# ────────────────────────── unidades ──────────────────────────

@pytest.mark.parametrize("resposta,status,assinatura", [
    ("stream: OK", StatusAntivirus.LIMPO, None),
    ("stream: Win.Test.EICAR_HDB-1 FOUND", StatusAntivirus.INFECTADO, "Win.Test.EICAR_HDB-1"),
    ("INSTREAM size limit exceeded. ERROR", StatusAntivirus.ERRO, None),
    ("", StatusAntivirus.ERRO, None),
])
def test_interpretar_resposta_do_clamd(resposta, status, assinatura):
    r = interpretar(resposta)
    assert r.status == status and r.assinatura == assinatura


def test_detector_acha_assinatura_na_emenda_dos_blocos(tmp_path):
    arq = tmp_path / "x.bin"
    corte = antivirus.BLOCO - len(MARCADOR) // 2
    arq.write_bytes(b"a" * corte + MARCADOR + b"b" * 100)
    assert Detector().verificar(arq).status == StatusAntivirus.INFECTADO
    arq.write_bytes(b"a" * (antivirus.BLOCO * 2))
    assert Detector().verificar(arq).status == StatusAntivirus.LIMPO


def test_bloqueio_por_status(monkeypatch):
    assert not antivirus.bloqueado(None) and not antivirus.bloqueado("limpo")
    assert antivirus.bloqueado("infectado") and antivirus.bloqueado("pendente")
    monkeypatch.setattr(config, "ANTIVIRUS_FALHA_BLOQUEIA", True)
    assert antivirus.bloqueado("erro")
    monkeypatch.setattr(config, "ANTIVIRUS_FALHA_BLOQUEIA", False)
    assert not antivirus.bloqueado("erro")


def test_antivirus_desligado_nao_verifica(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "ANTIVIRUS_PROVIDER", "nenhum")
    (tmp_path / "a").write_bytes(MARCADOR)
    assert antivirus.verificar(tmp_path / "a") is None


# ────────────────────────── clamd falso ──────────────────────────

@pytest.fixture
def clamd():
    """Servidor TCP que fala o protocolo INSTREAM/PING do clamd."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    recebido = []

    def atender(conn):
        with conn:
            comando = b""
            while not comando.endswith(b"\0"):
                comando += conn.recv(1)
            if comando == b"zPING\0":
                conn.sendall(b"PONG\0")
                return
            dados = b""
            while True:
                tam = b""
                while len(tam) < 4:
                    tam += conn.recv(4 - len(tam))
                n = int.from_bytes(tam, "big")
                if n == 0:
                    break
                bloco = b""
                while len(bloco) < n:
                    bloco += conn.recv(n - len(bloco))
                dados += bloco
            recebido.append(dados)
            conn.sendall(b"stream: Indoc-Teste FOUND\0" if MARCADOR in dados
                         else b"stream: OK\0")

    def laco():
        while True:
            try:
                conn, _ = srv.accept()
            except OSError:
                return
            threading.Thread(target=atender, args=(conn,), daemon=True).start()

    threading.Thread(target=laco, daemon=True).start()
    yield srv.getsockname()[1], recebido
    srv.close()


def test_clamav_por_instream(clamd, tmp_path):
    porta, recebido = clamd
    p = ClamAVProvedor("127.0.0.1", porta, timeout=5)
    assert p.ping()

    limpo = tmp_path / "limpo.pdf"
    limpo.write_bytes(b"x" * (antivirus.BLOCO + 10))  # mais de um bloco
    assert p.verificar(limpo).status == StatusAntivirus.LIMPO
    assert recebido[-1] == limpo.read_bytes()

    sujo = tmp_path / "sujo.pdf"
    sujo.write_bytes(b"inicio " + MARCADOR)
    r = p.verificar(sujo)
    assert r.status == StatusAntivirus.INFECTADO and r.assinatura == "Indoc-Teste"


def test_clamav_fora_do_ar_vira_erro(tmp_path):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    porta = s.getsockname()[1]
    s.close()  # porta livre, ninguém escutando
    (tmp_path / "a").write_bytes(b"a")
    p = ClamAVProvedor("127.0.0.1", porta, timeout=2)
    assert not p.ping()
    r = p.verificar(tmp_path / "a")
    assert r.status == StatusAntivirus.ERRO and "indisponível" in r.detalhe


# ────────────────────────── aplicação ──────────────────────────

def test_upload_infectado_vai_para_quarentena_e_nao_e_servido(
    detector, client, h_comum, h_admin, hierarquia, fluxo_inicial
):
    doc = enviar_documento(client, h_comum, hierarquia, arquivos=[
        ("arquivos", ("limpo.pdf", b"%PDF-1.4 ok", "application/pdf")),
        ("arquivos", ("sujo.pdf", b"%PDF-1.4 " + MARCADOR, "application/pdf")),
    ])
    arqs = {a["arquivo_nome"]: a for a in doc["arquivos"]}
    assert arqs["limpo.pdf"]["antivirus_status"] == "limpo"
    assert arqs["sujo.pdf"]["antivirus_status"] == "infectado"

    from database import SessionLocal
    from indoc.documents.models import DocumentoArquivo
    with SessionLocal() as s:
        sujo = s.get(DocumentoArquivo, arqs["sujo.pdf"]["id"])
        assert sujo.arquivo_path.startswith("quarentena/")
        assert sujo.antivirus_assinatura == "Indoc-Teste"

    sid, lid = arqs["sujo.pdf"]["id"], arqs["limpo.pdf"]["id"]
    assert client.get(f"/documentos/arquivos/{lid}/download", headers=h_comum).status_code == 200
    for url in (f"/documentos/arquivos/{sid}/download",
                f"/visualizador/arquivos/{sid}/conteudo",
                f"/copias/arquivos/{sid}/nao-controlada"):
        r = client.get(url, headers=h_comum)
        assert r.status_code == 423, url
        assert "ameaça" in r.json()["detail"]

    # A detecção é auditada.
    log = client.get("/auditoria", headers=h_admin, params={"action": "antivirus"}).json()
    assert any(i["entity_id"] == sid for i in log["itens"])

    # Painel do admin enxerga o arquivo.
    lista = client.get("/antivirus/arquivos", headers=h_admin,
                       params={"status": "infectado"}).json()
    assert [a["id"] for a in lista] == [sid] and lista[0]["bloqueado"]
    estado = client.get("/antivirus/estado", headers=h_admin).json()
    assert estado["contagem"] == {"limpo": 1, "infectado": 1}
    assert client.get("/antivirus/estado", headers=h_comum).status_code == 403


def test_falha_do_scanner_bloqueia_ate_reverificar(
    monkeypatch, client, h_comum, h_admin, hierarquia, fluxo_inicial
):
    monkeypatch.setattr(antivirus, "provedor", lambda: Quebrado())
    doc = enviar_documento(client, h_comum, hierarquia)
    arq = doc["arquivos"][0]
    assert arq["antivirus_status"] == "erro"
    url = f"/documentos/arquivos/{arq['id']}/download"
    assert client.get(url, headers=h_comum).status_code == 423

    # Modo permissivo: a mesma falha deixa passar.
    monkeypatch.setattr(config, "ANTIVIRUS_FALHA_BLOQUEIA", False)
    assert client.get(url, headers=h_comum).status_code == 200
    monkeypatch.setattr(config, "ANTIVIRUS_FALHA_BLOQUEIA", True)

    # Scanner de volta: o admin reverifica e o arquivo é liberado.
    monkeypatch.setattr(antivirus, "provedor", lambda: Detector())
    r = client.post(f"/antivirus/arquivos/{arq['id']}/verificar", headers=h_admin)
    assert r.status_code == 200 and r.json()["status"] == "limpo"
    assert client.get(url, headers=h_comum).status_code == 200


def test_reverificacao_em_lote_do_acervo_antigo(
    monkeypatch, client, h_comum, h_admin, hierarquia, fluxo_inicial
):
    monkeypatch.setattr(config, "ANTIVIRUS_PROVIDER", "nenhum")
    a = enviar_documento(client, h_comum, hierarquia, nome="Antigo A")["arquivos"][0]
    b = enviar_documento(client, h_comum, hierarquia, nome="Antigo B", arquivos=[
        ("arquivos", ("b.pdf", MARCADOR, "application/pdf"))])["arquivos"][0]
    assert a["antivirus_status"] is None and b["antivirus_status"] is None
    # Não verificado não bloqueia: ligar o antivírus não some com o acervo.
    assert client.get(f"/documentos/arquivos/{b['id']}/download",
                      headers=h_comum).status_code == 200
    assert client.post("/antivirus/reverificar", headers=h_admin).status_code == 409

    monkeypatch.setattr(antivirus, "provedor", lambda: Detector())
    r = client.post("/antivirus/reverificar", headers=h_admin, params={"limite": 1}).json()
    assert r["verificados"] == 1 and r["restantes"] == 1
    r = client.post("/antivirus/reverificar", headers=h_admin).json()
    assert r == {"verificados": 1, "resultado": {"infectado": 1}, "restantes": 0}
    assert client.get(f"/documentos/arquivos/{b['id']}/download",
                      headers=h_comum).status_code == 423


def test_revisao_infectada_e_recusada_na_hora(detector, client, h_comum, documento):
    r = client.post(f"/documentos/{documento['id']}/upload-revisao", headers=h_comum,
                    files={"arquivo": ("rev.pdf", b"%PDF " + MARCADOR, "application/pdf")})
    assert r.status_code == 422 and "Indoc-Teste" in r.json()["detail"]
    r = client.post(f"/documentos/{documento['id']}/upload-revisao", headers=h_comum,
                    files={"arquivo": ("rev.pdf", b"%PDF limpo", "application/pdf")})
    assert r.status_code == 200
