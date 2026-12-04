"""FASE 37 — controle de cópia e marca d'água."""
import io
import json

import pytest
from conftest import auth, criar_usuario, enviar_documento, token_de
from test_busca import imagem_com_texto, pdf_com_texto

import config
import models
from indoc.copies import marca


def texto_do_pdf(conteudo: bytes) -> str:
    from pypdf import PdfReader

    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(conteudo)).pages)


@pytest.fixture
def doc(client, h_comum, hierarquia, fluxo_inicial):
    return enviar_documento(client, h_comum, hierarquia, nome="Memorial", arquivos=[
        ("arquivos", ("memorial.pdf", pdf_com_texto("Conteudo original P-101"), "application/pdf"))])


def arquivo_de(doc):
    return doc["arquivos"][0]["id"]


# ────────────────────────── marca ──────────────────────────

def test_pdf_carimbado_preserva_o_texto_original(tmp_path):
    p = tmp_path / "a.pdf"
    p.write_bytes(pdf_com_texto("Texto original"))
    saida = marca.carimbar(p, "a.pdf", "CÓPIA NÃO CONTROLADA", "rodape ana")
    texto = texto_do_pdf(saida)
    assert "Texto original" in texto and "rodape ana" in texto


def test_imagem_carimbada_continua_imagem(tmp_path):
    from PIL import Image

    p = tmp_path / "a.png"
    p.write_bytes(imagem_com_texto("X"))
    saida = marca.carimbar(p, "a.png", "CÓPIA", "rodape")
    with Image.open(io.BytesIO(saida)) as img:
        assert img.format == "PNG"


def test_formato_sem_marca(tmp_path):
    p = tmp_path / "a.dwg"
    p.write_bytes(b"x")
    with pytest.raises(marca.FormatoSemMarca):
        marca.carimbar(p, "a.dwg", "t", "r")


# ────────────────────────── não controlada ──────────────────────────

def test_download_nao_controlado_carimba_e_audita(client, db, h_comum, doc):
    from indoc.audit.models import AuditLog

    r = client.get(f"/copias/arquivos/{arquivo_de(doc)}/nao-controlada", headers=h_comum)
    assert r.status_code == 200
    texto = texto_do_pdf(r.content)
    assert "comum1" in texto and "CÓPIA NÃO CONTROLADA" in texto
    assert "Conteudo original P-101" in texto
    log = db.query(AuditLog).filter(AuditLog.action == "download").order_by(AuditLog.id.desc()).first()
    assert json.loads(log.metadata_json)["copia"] == "nao_controlada"


def test_nao_controlada_exige_download(client, db, doc):
    from indoc.permissions.models import ACLEntry

    u = criar_usuario(db, "so_le")
    db.add(ACLEntry(subject_type="usuario", subject_id=u.id, resource_type="documento",
                    resource_id=doc["id"], permission="download", allow=False))
    db.commit()
    r = client.get(f"/copias/arquivos/{arquivo_de(doc)}/nao-controlada",
                   headers=auth(token_de(client, "so_le")))
    assert r.status_code == 403


def test_formato_sem_marca_recusa_em_vez_de_entregar_sem(client, h_comum, hierarquia, fluxo_inicial):
    d = enviar_documento(client, h_comum, hierarquia, nome="Planta", arquivos=[
        ("arquivos", ("planta.dwg", b"AC1027", "application/octet-stream"))])
    r = client.get(f"/copias/arquivos/{arquivo_de(d)}/nao-controlada", headers=h_comum)
    assert r.status_code == 415


def test_marca_obrigatoria_vale_para_o_download_comum(client, h_comum, doc, monkeypatch):
    monkeypatch.setattr(config, "MARCA_DAGUA_PADRAO", True)
    r = client.get(f"/documentos/arquivos/{arquivo_de(doc)}/download", headers=h_comum)
    assert r.status_code == 200 and "CÓPIA NÃO CONTROLADA" in texto_do_pdf(r.content)


def test_sem_marca_obrigatoria_download_comum_e_original(client, h_comum, doc):
    r = client.get(f"/documentos/arquivos/{arquivo_de(doc)}/download", headers=h_comum)
    assert "CÓPIA" not in texto_do_pdf(r.content)


# ────────────────────────── controladas ──────────────────────────

def emitir(client, h, doc_id, detentor="Sala técnica do canteiro"):
    return client.post(f"/documentos/{doc_id}/copias-controladas", headers=h,
                       json={"detentor": detentor})


def test_emitir_numera_por_documento(client, h_admin, doc):
    a = emitir(client, h_admin, doc["id"]).json()
    b = emitir(client, h_admin, doc["id"], "Cliente X").json()
    assert (a["numero"], b["numero"]) == (1, 2)
    assert a["desatualizada"] is False and a["status"] == "ativa"


def test_emitir_exige_distribute(client, h_comum, doc):
    assert emitir(client, h_comum, doc["id"]).status_code == 403


def test_copia_fica_desatualizada_com_nova_revisao(client, db, h_admin, doc):
    from indoc.documents import revisao_service

    copia = emitir(client, h_admin, doc["id"]).json()
    d = db.get(models.Documento, doc["id"])
    revisao_service.avancar(db, d, criada_por_id=None, motivo="teste")
    db.commit()

    lista = client.get(f"/documentos/{doc['id']}/copias-controladas", headers=h_admin).json()
    assert lista[0]["desatualizada"] is True
    pendentes = client.get("/copias-controladas/desatualizadas", headers=h_admin).json()
    assert [p["id"] for p in pendentes] == [copia["id"]]

    r = client.post(f"/copias-controladas/{copia['id']}/atualizar", headers=h_admin)
    assert r.json()["desatualizada"] is False and r.json()["atualizada_em"]
    assert client.get("/copias-controladas/desatualizadas", headers=h_admin).json() == []


def test_copia_recolhida_nao_fica_pendente(client, db, h_admin, doc):
    from indoc.documents import revisao_service

    copia = emitir(client, h_admin, doc["id"]).json()
    client.post(f"/copias-controladas/{copia['id']}/recolher", headers=h_admin)
    revisao_service.avancar(db, db.get(models.Documento, doc["id"]), criada_por_id=None, motivo="t")
    db.commit()
    assert client.get("/copias-controladas/desatualizadas", headers=h_admin).json() == []
    assert client.post(f"/copias-controladas/{copia['id']}/recolher", headers=h_admin).status_code == 400


def test_arquivo_da_copia_controlada_sai_numerado(client, h_admin, doc):
    copia = emitir(client, h_admin, doc["id"]).json()
    r = client.get(f"/copias-controladas/{copia['id']}/arquivos/{arquivo_de(doc)}", headers=h_admin)
    assert r.status_code == 200
    texto = texto_do_pdf(r.content)
    assert "CÓPIA CONTROLADA Nº 001" in texto and "Sala técnica do canteiro" in texto


def test_copia_controlada_so_serve_arquivo_da_sua_revisao(client, h_admin, h_comum, doc,
                                                           hierarquia):
    copia = emitir(client, h_admin, doc["id"]).json()
    outro = enviar_documento(client, h_comum, hierarquia, nome="Outro")
    r = client.get(f"/copias-controladas/{copia['id']}/arquivos/{arquivo_de(outro)}",
                   headers=h_admin)
    assert r.status_code == 404
