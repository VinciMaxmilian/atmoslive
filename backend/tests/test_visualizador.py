"""FASES 32–34 — visualização interna: provedores, permissão e cabeçalhos."""
import io
import json

import pytest
from conftest import auth, criar_usuario, enviar_documento, token_de
from test_busca import docx, imagem_com_texto, pdf_com_texto

import config
import models
from indoc.permissions.models import ACLEntry
from indoc.viewer import providers


def dxf_bytes() -> bytes:
    import ezdxf

    d = ezdxf.new()
    m = d.modelspace()
    m.add_line((0, 0), (100, 50))
    m.add_circle((50, 25), 10)
    buf = io.StringIO()
    d.write(buf)
    return buf.getvalue().encode()


def stl_bytes() -> bytes:
    return b"solid t\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\n" \
           b"vertex 0 1 0\nendloop\nendfacet\nendsolid t\n"


def subir(client, h, hierarquia, nome_arquivo, conteudo, mime="application/octet-stream"):
    doc = enviar_documento(client, h, hierarquia, nome=f"Doc {nome_arquivo}",
                           arquivos=[("arquivos", (nome_arquivo, conteudo, mime))])
    return doc, doc["arquivos"][0]["id"]


@pytest.fixture
def base(client, h_comum, hierarquia, fluxo_inicial):
    return hierarquia


def test_registro_de_provedores():
    assert providers.provedor_para("a.PDF").modo == "pdf"
    assert providers.provedor_para("planta.dxf").nome == "ezdxf"
    assert providers.provedor_para("peca.stl").modo == "modelo3d"
    assert providers.provedor_para("pacote.zip") is None


def test_pdf_inline_com_nosniff(client, h_comum, base):
    _, arq = subir(client, h_comum, base, "m.pdf", pdf_com_texto("Memorial"), "application/pdf")
    info = client.get(f"/visualizador/arquivos/{arq}", headers=h_comum).json()
    assert info["modo"] == "pdf" and info["disponivel"] is True

    r = client.get(f"/visualizador/arquivos/{arq}/conteudo", headers=h_comum)
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("inline")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.content.startswith(b"%PDF")


def test_imagem(client, h_comum, base):
    _, arq = subir(client, h_comum, base, "foto.png", imagem_com_texto("X"), "image/png")
    r = client.get(f"/visualizador/arquivos/{arq}/conteudo", headers=h_comum)
    assert r.headers["content-type"] == "image/png"


def test_texto_cp1252_sai_em_utf8(client, h_comum, base):
    _, arq = subir(client, h_comum, base, "lista.csv", "Válvula;Função".encode("cp1252"),
                   "text/csv")
    r = client.get(f"/visualizador/arquivos/{arq}/conteudo", headers=h_comum)
    assert r.text == "Válvula;Função"
    assert "default-src 'none'" in r.headers["content-security-policy"]


def test_office_mostra_texto_e_avisa(client, h_comum, base):
    _, arq = subir(client, h_comum, base, "proc.docx", docx("Torque 40 Nm"))
    info = client.get(f"/visualizador/arquivos/{arq}", headers=h_comum).json()
    assert info["modo"] == "texto" and "sem formatação" in info["aviso"]
    r = client.get(f"/visualizador/arquivos/{arq}/conteudo", headers=h_comum)
    assert r.text == "Torque 40 Nm"


def test_dxf_vira_svg_sem_script(client, h_comum, base):
    _, arq = subir(client, h_comum, base, "planta.dxf", dxf_bytes())
    r = client.get(f"/visualizador/arquivos/{arq}/conteudo", headers=h_comum)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/svg+xml")
    assert b"<svg" in r.content
    assert "default-src 'none'" in r.headers["content-security-policy"]


def test_svg_do_dxf_fica_em_cache(client, db, h_comum, base):
    _, arq = subir(client, h_comum, base, "planta.dxf", dxf_bytes())
    client.get(f"/visualizador/arquivos/{arq}/conteudo", headers=h_comum)
    arquivo = db.get(models.DocumentoArquivo, arq)
    assert providers._cache(arquivo, ".svg").is_file()


def test_dxf_corrompido_da_422_nao_500(client, h_comum, base):
    _, arq = subir(client, h_comum, base, "ruim.dxf", b"isto nao e dxf")
    r = client.get(f"/visualizador/arquivos/{arq}/conteudo", headers=h_comum)
    assert r.status_code == 422


def test_dwg_sem_conversor_explica(client, h_comum, base, monkeypatch):
    monkeypatch.setattr(config, "DWG_CONVERSOR_CMD", "")
    _, arq = subir(client, h_comum, base, "planta.dwg", b"AC1027")
    info = client.get(f"/visualizador/arquivos/{arq}", headers=h_comum).json()
    assert info["disponivel"] is False and "DWG_CONVERSOR_CMD" in info["motivo"]
    assert client.get(f"/visualizador/arquivos/{arq}/conteudo", headers=h_comum).status_code == 415


def test_dwg_com_conversor_externo(client, h_comum, base, monkeypatch, tmp_path):
    """O conversor é um processo externo; aqui, um script que copia um DXF pronto."""
    import sys

    pronto = tmp_path / "pronto.dxf"
    pronto.write_bytes(dxf_bytes())
    script = tmp_path / "conv.py"
    script.write_text(f"import shutil, sys; shutil.copy(r'{pronto}', sys.argv[2])")
    monkeypatch.setattr(config, "DWG_CONVERSOR_CMD",
                        f'"{sys.executable}" "{script}" {{entrada}} {{saida}}')
    _, arq = subir(client, h_comum, base, "planta.dwg", b"AC1027")
    r = client.get(f"/visualizador/arquivos/{arq}/conteudo", headers=h_comum)
    assert r.status_code == 200 and b"<svg" in r.content


def test_modelo_3d(client, h_comum, base):
    _, arq = subir(client, h_comum, base, "peca.stl", stl_bytes())
    info = client.get(f"/visualizador/arquivos/{arq}", headers=h_comum).json()
    assert info["modo"] == "modelo3d" and info["mime"] == "model/stl"
    r = client.get(f"/visualizador/arquivos/{arq}/conteudo", headers=h_comum)
    assert r.content.startswith(b"solid")


def test_ifc_servido_original_para_o_navegador(client, h_comum, base):
    """IFC é desenhado no cliente (web-ifc, ADR 0010): o servidor entrega o original."""
    _, arq = subir(client, h_comum, base, "modelo.ifc", b"ISO-10303-21;\nHEADER;")
    info = client.get(f"/visualizador/arquivos/{arq}", headers=h_comum).json()
    assert info["modo"] == "modelo3d" and info["disponivel"] is True
    assert info["provedor"] == "web-ifc" and info["aviso"]
    r = client.get(f"/visualizador/arquivos/{arq}/conteudo", headers=h_comum)
    assert r.status_code == 200 and r.content.startswith(b"ISO-10303-21")
    assert r.headers["x-content-type-options"] == "nosniff"


def test_step_sem_conversor_indisponivel(client, h_comum, base, monkeypatch):
    monkeypatch.setattr(config, "STEP_CONVERSOR_CMD", "")
    _, arq = subir(client, h_comum, base, "peca.step", b"ISO-10303-21;")
    info = client.get(f"/visualizador/arquivos/{arq}", headers=h_comum).json()
    assert info["modo"] == "modelo3d" and info["disponivel"] is False
    assert "STEP_CONVERSOR_CMD" in info["motivo"]
    r = client.get(f"/visualizador/arquivos/{arq}/conteudo", headers=h_comum)
    assert r.status_code == 415


def test_step_com_conversor_externo_vira_malha(client, h_comum, base, monkeypatch, tmp_path):
    """O conversor configurado grava STL; o visualizador WebGL o desenha."""
    import sys

    script = tmp_path / "step2stl.py"
    script.write_text("import sys; open(sys.argv[2], 'wb').write("
                      f"{stl_bytes()!r})")
    monkeypatch.setattr(config, "STEP_CONVERSOR_CMD",
                        f'"{sys.executable}" "{script}" {{entrada}} {{saida}}')
    monkeypatch.setattr(config, "STEP_CONVERSOR_SAIDA", "stl")
    _, arq = subir(client, h_comum, base, "peca.stp", b"ISO-10303-21;")
    info = client.get(f"/visualizador/arquivos/{arq}", headers=h_comum).json()
    assert info["disponivel"] is True and info["mime"] == "model/stl"
    r = client.get(f"/visualizador/arquivos/{arq}/conteudo", headers=h_comum)
    assert r.status_code == 200 and r.content.startswith(b"solid")
    assert r.headers["content-type"].startswith("model/stl")


def test_formato_sem_previa(client, h_comum, base):
    _, arq = subir(client, h_comum, base, "pacote.zip", b"PK\x03\x04")
    info = client.get(f"/visualizador/arquivos/{arq}", headers=h_comum).json()
    assert info["disponivel"] is False and info["modo"] is None


def test_visualizar_exige_read_mas_nao_download(client, db, base, h_comum):
    """Quem só consulta vê a prévia, mas não leva o arquivo."""
    _, arq = subir(client, h_comum, base, "m.pdf", pdf_com_texto("x"), "application/pdf")
    u = criar_usuario(db, "consulta")
    doc_id = db.get(models.DocumentoArquivo, arq).documento_id
    db.add(ACLEntry(subject_type="usuario", subject_id=u.id, resource_type="documento",
                    resource_id=doc_id, permission="download", allow=False))
    db.commit()
    h = auth(token_de(client, "consulta"))

    info = client.get(f"/visualizador/arquivos/{arq}", headers=h).json()
    assert info["pode_baixar"] is False
    assert client.get(f"/visualizador/arquivos/{arq}/conteudo", headers=h).status_code == 200
    assert client.get(f"/documentos/arquivos/{arq}/download", headers=h).status_code == 403


def test_sem_read_nao_ve(client, db, base, h_comum):
    _, arq = subir(client, h_comum, base, "m.pdf", pdf_com_texto("x"), "application/pdf")
    u = criar_usuario(db, "fora")
    doc_id = db.get(models.DocumentoArquivo, arq).documento_id
    db.add(ACLEntry(subject_type="usuario", subject_id=u.id, resource_type="documento",
                    resource_id=doc_id, permission="read", allow=False))
    db.commit()
    h = auth(token_de(client, "fora"))
    assert client.get(f"/visualizador/arquivos/{arq}", headers=h).status_code == 403
    assert client.get(f"/visualizador/arquivos/{arq}/conteudo", headers=h).status_code == 403


def test_visualizacao_e_auditada(client, db, h_comum, base):
    from indoc.audit.models import AuditLog

    _, arq = subir(client, h_comum, base, "m.pdf", pdf_com_texto("x"), "application/pdf")
    client.get(f"/visualizador/arquivos/{arq}/conteudo", headers=h_comum)
    log = db.query(AuditLog).filter(AuditLog.entity_type == "documento_arquivo",
                                    AuditLog.entity_id == arq,
                                    AuditLog.action == "visualizacao").first()
    assert log is not None
    assert json.loads(log.metadata_json)["provedor"] == "pdf"
