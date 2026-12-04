"""FASES 28–31 — extração de texto, OCR, indexação e busca global com ACL."""
import io
import json
import zipfile

import pytest
from conftest import auth, criar_usuario, enviar_documento, token_de

import models
from indoc.search import backends, extracao, ocr, service
from indoc.search.models import ConteudoArquivo

TESSERACT = ocr.Tesseract()
com_tesseract = pytest.mark.skipif(not TESSERACT.disponivel(),
                                   reason="binário do Tesseract não instalado")


# ────────────────────────── fábricas de arquivo ──────────────────────────

def pdf_com_texto(*linhas: str) -> bytes:
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    y = 800
    for linha in linhas:
        c.drawString(72, y, linha)
        y -= 20
    c.showPage()
    c.save()
    return buf.getvalue()


def pdf_em_branco() -> bytes:
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.showPage()
    c.save()
    return buf.getvalue()


def imagem_com_texto(texto: str, fmt="PNG") -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (900, 200), "white")
    desenho = ImageDraw.Draw(img)
    try:
        fonte = ImageFont.truetype("arial.ttf", 64)
    except OSError:
        fonte = ImageFont.load_default(size=64)
    desenho.text((30, 60), texto, fill="black", font=fonte)
    buf = io.BytesIO()
    img.save(buf, fmt)
    return buf.getvalue()


def pdf_digitalizado(texto: str) -> bytes:
    """PDF sem camada de texto: só a imagem da página, como sai do scanner."""
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawImage(ImageReader(io.BytesIO(imagem_com_texto(texto))), 40, 500, 500, 111)
    c.showPage()
    c.save()
    return buf.getvalue()


def docx(*paragrafos: str) -> bytes:
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    corpo = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragrafos)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml",
                   f'<w:document xmlns:w="{ns}"><w:body>{corpo}</w:body></w:document>')
    return buf.getvalue()


def pptx(*slides: str) -> bytes:
    ns = "http://schemas.openxmlformats.org/drawingml/2006/main"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for i, texto in enumerate(slides, 1):
            z.writestr(f"ppt/slides/slide{i}.xml",
                       f'<p:sld xmlns:p="x" xmlns:a="{ns}"><a:p><a:r><a:t>{texto}</a:t>'
                       f"</a:r></a:p></p:sld>")
    return buf.getvalue()


def xlsx(linhas) -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    for linha in linhas:
        wb.active.append(linha)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def salvar(tmp_path, nome, conteudo: bytes):
    p = tmp_path / nome
    p.write_bytes(conteudo)
    return p


def enviar(client, headers, hierarquia, nome_doc, arquivo, conteudo, mime="application/octet-stream"):
    return enviar_documento(client, headers, hierarquia, nome=nome_doc,
                            arquivos=[("arquivos", (arquivo, conteudo, mime))])


def conteudo_de(db, doc_id) -> ConteudoArquivo:
    db.expire_all()
    return db.query(ConteudoArquivo).filter(ConteudoArquivo.documento_id == doc_id).first()


# ────────────────────────── extratores ──────────────────────────

def test_texto_em_utf8_e_cp1252(tmp_path):
    utf8 = salvar(tmp_path, "a.txt", "Especificação técnica".encode())
    ansi = salvar(tmp_path, "b.txt", "Especificação técnica".encode("cp1252"))
    assert extracao.extrator_para("a.txt").extrair(utf8).texto == "Especificação técnica"
    assert extracao.extrator_para("b.txt").extrair(ansi).texto == "Especificação técnica"


def test_pdf_com_texto(tmp_path):
    p = salvar(tmp_path, "m.pdf", pdf_com_texto("Memorial de calculo da bomba P-101",
                                                "Vazao nominal 120 m3/h"))
    r = extracao.extrator_para("m.pdf").extrair(p)
    assert "P-101" in r.texto and "120 m3/h" in r.texto
    assert r.paginas == 1 and r.precisa_ocr is False


def test_pdf_sem_texto_pede_ocr(tmp_path):
    r = extracao.extrator_para("x.pdf").extrair(salvar(tmp_path, "x.pdf", pdf_em_branco()))
    assert r.precisa_ocr is True and r.texto == ""


def test_docx_pptx_xlsx(tmp_path):
    d = extracao.extrator_para("a.docx").extrair(
        salvar(tmp_path, "a.docx", docx("Procedimento de montagem", "Torque 40 Nm")))
    assert d.texto == "Procedimento de montagem\nTorque 40 Nm"

    s = extracao.extrator_para("a.pptx").extrair(salvar(tmp_path, "a.pptx", pptx("Kickoff", "Cronograma")))
    assert "Kickoff" in s.texto and "Cronograma" in s.texto and s.paginas == 2

    x = extracao.extrator_para("a.xlsx").extrair(
        salvar(tmp_path, "a.xlsx", xlsx([["TAG", "Descrição"], ["P-101", "Bomba centrífuga"]])))
    assert "P-101 Bomba centrífuga" in x.texto


def test_formato_sem_extrator():
    assert extracao.extrator_para("planta.dwg") is None
    assert extracao.extrator_para("pacote.zip") is None
    assert ".pdf" in extracao.extensoes_suportadas()


def test_limite_de_caracteres(tmp_path, monkeypatch):
    monkeypatch.setattr(extracao, "LIMITE_CARACTERES", 10)
    r = extracao.extrator_para("a.txt").extrair(salvar(tmp_path, "a.txt", b"x" * 100))
    assert len(r.texto) == 10


# ────────────────────────── pipeline na chegada ──────────────────────────

def test_upload_extrai_o_texto(client, db, h_comum, hierarquia, fluxo_inicial):
    doc = enviar(client, h_comum, hierarquia, "Memorial", "memorial.pdf",
                 pdf_com_texto("Bomba centrifuga P-101"), "application/pdf")
    c = conteudo_de(db, doc["id"])
    assert c.status == "extraido"
    assert "P-101" in c.texto
    assert c.metodo == "pypdf" and c.caracteres > 0 and c.indexado_em is not None


def test_arquivo_corrompido_nao_derruba_o_upload(client, db, h_comum, hierarquia, fluxo_inicial):
    doc = enviar(client, h_comum, hierarquia, "Quebrado", "quebrado.pdf", b"nao sou pdf")
    c = conteudo_de(db, doc["id"])
    assert c.status == "erro" and c.erro


def test_formato_nao_suportado_fica_marcado(client, db, h_comum, hierarquia, fluxo_inicial):
    doc = enviar(client, h_comum, hierarquia, "Planta", "planta.dwg", b"AC1027...")
    assert conteudo_de(db, doc["id"]).status == "nao_suportado"


def test_imagem_sem_ocr_fica_ocr_indisponivel(client, db, h_comum, hierarquia, fluxo_inicial):
    """Diferente de "sem texto": instalado o OCR, dá para reprocessar só esses."""
    doc = enviar(client, h_comum, hierarquia, "Foto", "placa.png",
                 imagem_com_texto("P101"), "image/png")
    assert conteudo_de(db, doc["id"]).status == "ocr_indisponivel"


def test_extracao_desligada_nao_cria_linha(client, db, h_comum, hierarquia, fluxo_inicial,
                                           monkeypatch):
    import config
    monkeypatch.setattr(config, "EXTRACAO_TEXTO", False)
    doc = enviar(client, h_comum, hierarquia, "Sem", "a.txt", b"texto", "text/plain")
    assert conteudo_de(db, doc["id"]) is None


def test_reprocessar_e_idempotente(client, db, h_admin, h_comum, hierarquia, fluxo_inicial):
    doc = enviar(client, h_comum, hierarquia, "Doc", "a.txt", b"primeira versao", "text/plain")
    arq_id = conteudo_de(db, doc["id"]).arquivo_id
    r = client.post(f"/busca/arquivos/{arq_id}/reprocessar", headers=h_admin)
    assert r.status_code == 200 and r.json()["status"] == "extraido"
    assert db.query(ConteudoArquivo).filter(ConteudoArquivo.arquivo_id == arq_id).count() == 1


def test_caminho_fora_do_storage_nao_e_lido(client, db, h_comum, hierarquia, fluxo_inicial):
    doc = enviar(client, h_comum, hierarquia, "Doc", "a.txt", b"conteudo", "text/plain")
    arq = db.query(models.DocumentoArquivo).filter_by(documento_id=doc["id"]).first()
    arq.arquivo_path = "../../../../Windows/win.ini"
    db.commit()
    c = service.processar_arquivo(db, arq.id)
    assert c.status == "erro" and "ausente" in c.erro


@com_tesseract
def test_ocr_em_imagem(client, db, h_comum, hierarquia, fluxo_inicial):
    doc = enviar(client, h_comum, hierarquia, "Placa", "placa.png",
                 imagem_com_texto("PUMP P101"), "image/png")
    arq_id = conteudo_de(db, doc["id"]).arquivo_id
    c = service.processar_arquivo(db, arq_id, provedor_ocr=TESSERACT)
    assert c.status == "ocr"
    assert "P101" in c.texto.replace(" ", "")
    assert c.metodo == "imagem+tesseract"


@com_tesseract
def test_ocr_em_pdf_digitalizado(client, db, h_comum, hierarquia, fluxo_inicial):
    doc = enviar(client, h_comum, hierarquia, "Scan", "scan.pdf",
                 pdf_digitalizado("VALVE XV200"), "application/pdf")
    arq_id = conteudo_de(db, doc["id"]).arquivo_id
    c = service.processar_arquivo(db, arq_id, provedor_ocr=TESSERACT)
    assert c.status == "ocr"
    assert "XV200" in c.texto.replace(" ", "")


def test_reprocessar_em_massa_pega_arquivos_antigos(client, db, h_admin, h_comum,
                                                    hierarquia, fluxo_inicial):
    """Arquivo anterior à FASE 30 não tem linha; `pendentes` os encontra."""
    doc = enviar(client, h_comum, hierarquia, "Antigo", "a.txt", b"legado", "text/plain")
    db.query(ConteudoArquivo).delete()
    db.commit()

    lista = client.get(f"/busca/documentos/{doc['id']}/conteudo", headers=h_comum).json()
    assert lista[0]["status"] == "pendente"

    r = client.post("/busca/reprocessar?status=pendentes", headers=h_admin)
    assert r.json()["enfileirados"] == 1
    assert conteudo_de(db, doc["id"]).status == "extraido"


def test_reprocessar_em_massa_exige_manage_metadata(client, h_comum):
    assert client.post("/busca/reprocessar", headers=h_comum).status_code == 403


# ────────────────────────── busca global ──────────────────────────

def test_termos():
    assert service.termos_de("  a  P-101 bomba BOMBA x ") == ["P-101", "bomba"]
    assert len(service.termos_de(" ".join(f"t{i}" for i in range(20)))) == service.MAX_TERMOS


@pytest.fixture
def acervo(client, db, h_comum, hierarquia, fluxo_inicial):
    bomba = enviar(client, h_comum, hierarquia, "Datasheet bomba", "ds.pdf",
                   pdf_com_texto("Bomba centrifuga P-101 vazao 120"), "application/pdf")
    valvula = enviar(client, h_comum, hierarquia, "Lista de valvulas", "lv.txt",
                     b"Valvula XV-200 fecha em falha", "text/plain")
    return {"bomba": bomba, "valvula": valvula}


def secao(r, nome):
    return r.json()[nome]


def test_busca_por_titulo_e_codigo(client, h_comum, acervo):
    r = client.get("/busca", params={"q": "datasheet"}, headers=h_comum)
    assert [d["id"] for d in secao(r, "documentos")] == [acervo["bomba"]["id"]]

    codigo = acervo["valvula"]["codigo"]
    r = client.get("/busca", params={"q": codigo}, headers=h_comum)
    assert acervo["valvula"]["id"] in [d["id"] for d in secao(r, "documentos")]


def test_busca_no_conteudo_com_trecho(client, h_comum, acervo):
    r = client.get("/busca", params={"q": "P-101 centrifuga"}, headers=h_comum)
    achados = secao(r, "conteudo")
    assert [a["id"] for a in achados] == [acervo["bomba"]["id"]]
    assert "P-101" in achados[0]["trecho"]
    assert achados[0]["arquivo"].endswith(".pdf")


def test_todos_os_termos_precisam_aparecer(client, h_comum, acervo):
    r = client.get("/busca", params={"q": "P-101 XV-200"}, headers=h_comum)
    assert secao(r, "conteudo") == []


def test_curinga_do_like_e_literal(client, h_comum, acervo):
    r = client.get("/busca", params={"q": "%% __"}, headers=h_comum)
    assert secao(r, "documentos") == [] and secao(r, "conteudo") == []


def test_busca_em_campo_dinamico(client, db, h_comum, acervo, hierarquia):
    campo = models.CampoFormulario(tipo_documento_id=hierarquia["tipo_documento_id"],
                                   nome="Fornecedor")
    db.add(campo)
    db.flush()
    db.add(models.ValorCampo(documento_id=acervo["valvula"]["id"], campo_id=campo.id,
                             valor="Metalurgica Andrade"))
    db.commit()
    r = client.get("/busca", params={"q": "andrade"}, headers=h_comum)
    assert [d["id"] for d in secao(r, "documentos")] == [acervo["valvula"]["id"]]


def test_busca_em_comentario(client, h_admin, h_comum, acervo):
    r = client.post(f"/documentos/{acervo['bomba']['id']}/comentarios", headers=h_admin,
                    json={"texto": "Rever NPSH disponivel da succao"})
    assert r.status_code == 201, r.text
    r = client.get("/busca", params={"q": "npsh"}, headers=h_comum)
    achados = secao(r, "comentarios")
    assert len(achados) == 1 and achados[0]["documento_id"] == acervo["bomba"]["id"]


def test_busca_nunca_devolve_documento_sem_permissao(client, db, h_admin, acervo, hierarquia):
    """Deny no documento esconde em TODAS as seções — título, conteúdo e comentário."""
    from indoc.permissions.models import ACLEntry

    r = client.post(f"/documentos/{acervo['bomba']['id']}/comentarios", headers=h_admin,
                    json={"texto": "Comentario sobre P-101"})
    assert r.status_code == 201
    # O próprio admin acha o comentário — é a ACL do leitor que o esconde.
    assert client.get("/busca", params={"q": "P-101", "secoes": ["comentarios"]},
                      headers=h_admin).json()["comentarios"]
    leitor = criar_usuario(db, "leitor")
    db.add(ACLEntry(subject_type="usuario", subject_id=leitor.id, resource_type="documento",
                    resource_id=acervo["bomba"]["id"], permission="read", allow=False))
    db.commit()
    h = auth(token_de(client, "leitor"))

    corpo = client.get("/busca", params={"q": "P-101"}, headers=h).json()
    ids = {x.get("documento_id", x.get("id")) for s in ("documentos", "conteudo", "comentarios")
           for x in corpo[s]}
    assert acervo["bomba"]["id"] not in ids

    corpo = client.get("/busca", params={"q": "bomba"}, headers=h).json()
    assert all(d["id"] != acervo["bomba"]["id"] for d in corpo["documentos"])


def test_busca_respeita_projeto_legivel(client, db, acervo, hierarquia):
    from indoc.permissions.models import ACLEntry

    u = criar_usuario(db, "fora")
    db.add(ACLEntry(subject_type="usuario", subject_id=u.id, resource_type="projeto",
                    resource_id=hierarquia["projeto_id"], permission="read", allow=False))
    db.commit()
    corpo = client.get("/busca", params={"q": "P-101"}, headers=auth(token_de(client, "fora"))).json()
    assert corpo["documentos"] == [] and corpo["conteudo"] == [] and corpo["projetos"] == []


def test_usuarios_sem_email(client, db, h_comum):
    u = criar_usuario(db, "engenheira")
    u.departamento = "Engenharia Mecânica"
    db.commit()
    achados = client.get("/busca", params={"q": "mecânica", "secoes": ["usuarios"]},
                         headers=h_comum).json()["usuarios"]
    assert [a["username"] for a in achados] == ["engenheira"]
    assert "email" not in achados[0]


def test_secao_invalida(client, h_comum):
    r = client.get("/busca", params={"q": "x", "secoes": ["tudo"]}, headers=h_comum)
    assert r.status_code == 400


def test_consulta_so_com_palavras_curtas_nao_busca(client, h_comum, acervo):
    corpo = client.get("/busca", params={"q": "a e"}, headers=h_comum).json()
    assert corpo["termos"] == [] and corpo["documentos"] == []


def test_texto_do_arquivo_exige_leitura_e_e_auditado(client, db, h_comum, acervo):
    from indoc.audit.models import AuditLog
    from indoc.permissions.models import ACLEntry

    arq_id = conteudo_de(db, acervo["valvula"]["id"]).arquivo_id
    r = client.get(f"/busca/arquivos/{arq_id}/texto", headers=h_comum)
    assert r.status_code == 200 and "XV-200" in r.json()["texto"]
    log = db.query(AuditLog).filter(AuditLog.entity_type == "arquivo",
                                    AuditLog.entity_id == arq_id).first()
    assert log.action == "visualizacao"
    assert json.loads(log.metadata_json)["via"] == "texto_extraido"

    outro = criar_usuario(db, "curioso")
    db.add(ACLEntry(subject_type="usuario", subject_id=outro.id, resource_type="documento",
                    resource_id=acervo["valvula"]["id"], permission="read", allow=False))
    db.commit()
    r = client.get(f"/busca/arquivos/{arq_id}/texto", headers=auth(token_de(client, "curioso")))
    assert r.status_code == 403


def test_estatisticas_para_admin(client, h_admin, h_comum, acervo):
    assert client.get("/busca/estatisticas", headers=h_comum).status_code == 403
    corpo = client.get("/busca/estatisticas", headers=h_admin).json()
    assert corpo["por_status"]["extraido"] == 2
    assert corpo["motor"]["motor"] == "banco"


# ────────────────────────── motor externo ──────────────────────────

def test_opensearch_fora_do_ar_cai_para_o_banco(db, acervo):
    motor = backends.OpenSearchBackend(url="http://127.0.0.1:9")
    acertos = motor.buscar(db, ["XV-200"], None, 5)
    assert [a.documento_id for a in acertos] == [acervo["valvula"]["id"]]


def test_opensearch_fora_do_ar_nao_marca_indexado(db, acervo):
    c = conteudo_de(db, acervo["valvula"]["id"])
    assert backends.OpenSearchBackend(url="http://127.0.0.1:9").indexar(c, 1, "a.txt") is False
    assert backends.OpenSearchBackend(url="http://127.0.0.1:9").saude()["ok"] is False


def test_trecho_centraliza_no_termo():
    texto = "a" * 300 + " P-101 " + "b" * 300
    t = backends.trecho(texto, ["p-101"], raio=20)
    assert "P-101" in t and t.startswith("…") and t.endswith("…")
