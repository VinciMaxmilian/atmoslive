"""FASE 35 — comparação do conteúdo de revisões."""
from types import SimpleNamespace as NS

from conftest import enviar_documento
from test_busca import pdf_com_texto

from indoc.documents import comparacao


def arq(id_, nome, checksum=None):
    return NS(id=id_, arquivo_nome=nome, checksum_sha256=checksum)


# ────────────────────────── diff puro ──────────────────────────

def test_diff_identico():
    r = comparacao.diff_texto("a\nb", "a\n  b  ")
    assert r["identico"] is True and r["trechos"] == []


def test_diff_adicionado_removido_alterado():
    r = comparacao.diff_texto("linha 1\nvazao 100\nlinha 3\nsai",
                              "linha 1\nvazao 120\nlinha 3\nentra")
    assert r["linhas_adicionadas"] == 2 and r["linhas_removidas"] == 2
    tipos = [t["tipo"] for t in r["trechos"]]
    assert tipos == ["alterado", "alterado"]
    assert r["trechos"][0]["de"] == ["vazao 100"] and r["trechos"][0]["para"] == ["vazao 120"]
    assert r["trechos"][0]["linha_a"] == 2


def test_diff_so_insercao():
    r = comparacao.diff_texto("a", "a\nnova nota")
    assert [(t["tipo"], t["para"]) for t in r["trechos"]] == [("adicionado", ["nova nota"])]


def test_diff_limita_trechos(monkeypatch):
    monkeypatch.setattr(comparacao, "MAX_TRECHOS", 2)
    a = "\n".join(f"x{i}" if i % 2 else "igual" for i in range(20))
    b = "\n".join(f"y{i}" if i % 2 else "igual" for i in range(20))
    r = comparacao.diff_texto(a, b)
    assert len(r["trechos"]) == 2 and r["trechos_omitidos"] == 8


# ────────────────────────── pareamento ──────────────────────────

def test_pareia_por_nome_e_depois_por_extensao():
    a = [arq(1, "memorial.pdf"), arq(2, "lista_revB.xlsx"), arq(3, "foto.png"), arq(4, "foto2.png")]
    b = [arq(5, "memorial.pdf"), arq(6, "lista_revC.xlsx"), arq(7, "foto.jpg")]
    pares, so_a, so_b = comparacao.parear(a, b)
    assert {(x.id, y.id) for x, y in pares} == {(1, 5), (2, 6)}
    # Duas PNG de um lado e nenhuma do outro: não se inventa par.
    assert {x.id for x in so_a} == {3, 4} and {x.id for x in so_b} == {7}


# ────────────────────────── API ──────────────────────────

def _nova_revisao(client, h_admin, doc_id, nome, conteudo):
    client.post(f"/documentos/{doc_id}/transitar", headers=h_admin, json={"acao": "aprovado"})
    client.post(f"/documentos/{doc_id}/transitar", headers=h_admin, json={"acao": "reprovado"})
    r = client.post(f"/documentos/{doc_id}/upload-revisao", headers=h_admin,
                    files={"arquivo": (nome, conteudo, "application/pdf")})
    assert r.status_code == 200, r.text


def test_compara_texto_entre_revisoes(client, h_admin, hierarquia, fluxo_inicial):
    doc = enviar_documento(client, h_admin, hierarquia, nome="Memorial", arquivos=[
        ("arquivos", ("memorial_revA.pdf",
                      pdf_com_texto("Bomba P-101", "Vazao 100 m3/h", "Motor 15 kW"),
                      "application/pdf"))])
    _nova_revisao(client, h_admin, doc["id"], "memorial_revB.pdf",
                  pdf_com_texto("Bomba P-101", "Vazao 120 m3/h", "Motor 15 kW", "Selo duplo"))

    r = client.get(f"/documentos/{doc['id']}/revisoes/comparar/conteudo",
                   params={"a": 0, "b": 1}, headers=h_admin)
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["revisao_a"] != corpo["revisao_b"]
    par = corpo["pares"][0]
    assert (par["arquivo_a"], par["arquivo_b"]) == ("memorial_revA.pdf", "memorial_revB.pdf")
    assert par["situacao"] == "alterado"
    textos_de = [linha for t in par["trechos"] for linha in t["de"]]
    textos_para = [linha for t in par["trechos"] for linha in t["para"]]
    assert "Vazao 100 m3/h" in textos_de
    assert "Vazao 120 m3/h" in textos_para and "Selo duplo" in textos_para


def test_sem_texto_nao_vira_identico(client, h_admin, hierarquia, fluxo_inicial):
    """Arquivo ilegível de um lado: dizer 'idêntico' seria mentir."""
    doc = enviar_documento(client, h_admin, hierarquia, nome="Quebrado", arquivos=[
        ("arquivos", ("a.pdf", b"nao e pdf", "application/pdf"))])
    _nova_revisao(client, h_admin, doc["id"], "a.pdf", pdf_com_texto("texto"))
    par = client.get(f"/documentos/{doc['id']}/revisoes/comparar/conteudo",
                     params={"a": 0, "b": 1}, headers=h_admin).json()["pares"][0]
    assert par["situacao"] == "sem_texto"
    assert par["linhas_adicionadas"] is None


def test_comparacao_de_conteudo_exige_read(client, db, h_admin, hierarquia, fluxo_inicial):
    from conftest import auth, criar_usuario, token_de

    from indoc.permissions.models import ACLEntry

    doc = enviar_documento(client, h_admin, hierarquia, nome="Secreto")
    u = criar_usuario(db, "curioso")
    db.add(ACLEntry(subject_type="usuario", subject_id=u.id, resource_type="documento",
                    resource_id=doc["id"], permission="read", allow=False))
    db.commit()
    r = client.get(f"/documentos/{doc['id']}/revisoes/comparar/conteudo",
                   params={"a": 0, "b": 0}, headers=auth(token_de(client, "curioso")))
    assert r.status_code == 403
