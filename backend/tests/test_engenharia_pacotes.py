"""FASE 52 — pacote documental / databook: montagem, emissão, ZIP e ACL."""
import csv
import hashlib
import io
import json
import zipfile

import pytest
from conftest import auth, criar_usuario, enviar_documento, token_de
from test_engenharia_relacoes import conceder_projeto, negar

import config
import models


@pytest.fixture
def base(client, h_admin, hierarquia, fluxo_inicial):
    docs = [enviar_documento(client, h_admin, hierarquia, nome=n,
                             arquivos=[("arquivos", (f"{n}.pdf", f"%PDF {n}".encode(),
                                                     "application/pdf"))])
            for n in ("Certificado de teste", "Desenho de conjunto", "Manual")]
    return {"projeto_id": hierarquia["projeto_id"], "docs": docs}


def criar_pacote(client, h, projeto_id, **extra):
    r = client.post("/engenharia/pacotes", headers=h,
                    json={"projeto_id": projeto_id, "nome": "Databook Bomba P-101",
                          "codigo": "DB-P101", **extra})
    assert r.status_code == 201, r.text
    return r.json()


def incluir(client, h, pacote_id, doc, secao=None):
    return client.post(f"/engenharia/pacotes/{pacote_id}/itens", headers=h,
                       json={"documento_id": doc["id"], "secao": secao})


def baixar_zip(client, h, pacote_id, geracao_id) -> zipfile.ZipFile:
    r = client.get(f"/engenharia/pacotes/{pacote_id}/geracoes/{geracao_id}/download", headers=h)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    assert r.headers["x-checksum-sha256"] == hashlib.sha256(r.content).hexdigest()
    return zipfile.ZipFile(io.BytesIO(r.content))


def test_montagem_e_geracao_do_zip(client, db, h_admin, base):
    cert, des, man = base["docs"]
    p = criar_pacote(client, h_admin, base["projeto_id"])
    assert p["status"] == "rascunho" and p["pode_editar"] is True
    assert incluir(client, h_admin, p["id"], cert, "Certificados").status_code == 201
    assert incluir(client, h_admin, p["id"], des, "Desenhos").status_code == 201
    assert incluir(client, h_admin, p["id"], man, "Certificados").status_code == 201
    r = incluir(client, h_admin, p["id"], cert, "Outra")
    assert r.status_code == 400 and "já está" in r.json()["detail"]

    det = client.get(f"/engenharia/pacotes/{p['id']}", headers=h_admin).json()
    assert [i["secao"] for i in det["itens"]] == ["Certificados", "Desenhos", "Certificados"]
    assert det["pode_gerar"] is True

    r = client.post(f"/engenharia/pacotes/{p['id']}/gerar", headers=h_admin)
    assert r.status_code == 202, r.text
    g = r.json()
    # Celery em modo eager: a geração já terminou.
    assert g["status"] == "concluido", g
    assert g["total_arquivos"] == 3 and g["omitidos"] == []
    assert g["nome_arquivo"] == "DB-P101 - Databook Bomba P-101.zip"

    zf = baixar_zip(client, h_admin, p["id"], g["id"])
    nomes = zf.namelist()
    assert "manifesto.json" in nomes and "indice.csv" in nomes
    # Seções numeradas na ordem em que aparecem; itens na ordem de inclusão.
    arquivos = sorted(n for n in nomes if "/" in n)
    # (O código do documento é aleatório no teste: não dá para contar com a
    # ordem alfabética dentro da seção.)
    assert any(n.startswith(f"01 Certificados/{cert['codigo']} Rev ") for n in arquivos)
    assert any(n.startswith(f"01 Certificados/{man['codigo']}") for n in arquivos)
    assert any(n.startswith(f"02 Desenhos/{des['codigo']}") for n in arquivos)
    assert all(n.endswith(".pdf") for n in arquivos)

    manifesto = json.loads(zf.read("manifesto.json"))
    entrada = next(e for e in manifesto["arquivos"] if e["documento_id"] == cert["id"])
    assert entrada["sha256"] == hashlib.sha256(zf.read(entrada["caminho"])).hexdigest()
    assert entrada["checksum_divergente"] is False
    linhas = list(csv.reader(io.StringIO(zf.read("indice.csv").decode("utf-8-sig")),
                             delimiter=";"))
    assert linhas[0][0] == "Seção" and len(linhas) == 4

    # Auditoria: a geração e um download por documento entregue.
    assert db.query(models.AuditLog).filter(models.AuditLog.action == "exportacao",
                                            models.AuditLog.entity_type == "pacote_documental"
                                            ).count() == 1
    downloads = db.query(models.AuditLog).filter(
        models.AuditLog.action == "download",
        models.AuditLog.entity_type == "pacote_documental").all()
    assert {d.document_id for d in downloads} == {cert["id"], des["id"], man["id"]}


def test_arquivo_retido_pelo_antivirus_nao_entra(client, db, h_admin, base):
    cert, des, _ = base["docs"]
    arq = db.query(models.DocumentoArquivo).filter(
        models.DocumentoArquivo.documento_id == des["id"]).first()
    arq.antivirus_status = "infectado"
    db.commit()
    p = criar_pacote(client, h_admin, base["projeto_id"])
    incluir(client, h_admin, p["id"], cert)
    incluir(client, h_admin, p["id"], des)
    g = client.post(f"/engenharia/pacotes/{p['id']}/gerar", headers=h_admin).json()
    assert g["status"] == "concluido" and g["total_arquivos"] == 1
    assert g["omitidos"][0]["documento_id"] == des["id"]
    assert "antivírus" in g["omitidos"][0]["motivo"]
    zf = baixar_zip(client, h_admin, p["id"], g["id"])
    assert not any(des["codigo"] in n for n in zf.namelist() if "/" in n)

    # Quem não lê o documento omitido não vê o código dele na geração nem
    # leva o manifesto que o cita.
    u = criar_usuario(db, "leitor_pacote")
    conceder_projeto(db, u, base["projeto_id"], "read", "download")
    negar(db, u, des["id"], "read")
    h = auth(token_de(client, "leitor_pacote"))
    vista = client.get(f"/engenharia/pacotes/{p['id']}/geracoes/{g['id']}", headers=h).json()
    assert vista["omitidos"] == [{"documento_id": None, "codigo": None,
                                  "motivo": "1 item(ns) sem acesso omitido(s)"}]
    r = client.get(f"/engenharia/pacotes/{p['id']}/geracoes/{g['id']}/download", headers=h)
    assert r.status_code == 403 and "manifesto" in r.json()["detail"]


def test_limite_de_tamanho_vira_erro_legivel(client, h_admin, base, monkeypatch):
    monkeypatch.setattr(config, "PACOTE_LIMITE_MB", 0)
    p = criar_pacote(client, h_admin, base["projeto_id"])
    incluir(client, h_admin, p["id"], base["docs"][0])
    g = client.post(f"/engenharia/pacotes/{p['id']}/gerar", headers=h_admin).json()
    assert g["status"] == "erro" and "PACOTE_LIMITE_MB" in g["erro"]
    r = client.get(f"/engenharia/pacotes/{p['id']}/geracoes/{g['id']}/download", headers=h_admin)
    assert r.status_code == 409


def test_emissao_fixa_revisao_e_congela(client, db, h_admin, base):
    cert = base["docs"][0]
    p = criar_pacote(client, h_admin, base["projeto_id"])
    item = incluir(client, h_admin, p["id"], cert).json()["itens"][0]
    assert item["revisao_fixada"] is False
    assert client.post(f"/engenharia/pacotes/{p['id']}/emitir", headers=h_admin).status_code == 200
    det = client.get(f"/engenharia/pacotes/{p['id']}", headers=h_admin).json()
    assert det["status"] == "emitido" and det["pode_editar"] is False
    assert det["itens"][0]["revisao_fixada"] is True
    rev_fixada = det["itens"][0]["revisao_id"]

    # Nova revisão do documento não muda o pacote emitido.
    from indoc.documents import revisao_service

    doc = db.get(models.Documento, cert["id"])
    revisao_service.avancar(db, doc, motivo="teste")
    db.commit()
    det = client.get(f"/engenharia/pacotes/{p['id']}", headers=h_admin).json()
    assert det["itens"][0]["revisao_id"] == rev_fixada

    assert incluir(client, h_admin, p["id"], base["docs"][1]).status_code == 400
    assert client.delete(f"/engenharia/pacotes/{p['id']}/itens/{item['id']}",
                         headers=h_admin).status_code == 400
    assert client.delete(f"/engenharia/pacotes/{p['id']}", headers=h_admin).status_code == 400

    # Duplicar: novo rascunho seguindo a revisão atual.
    copia = client.post(f"/engenharia/pacotes/{p['id']}/duplicar", headers=h_admin).json()
    assert copia["status"] == "rascunho" and copia["itens"][0]["revisao_fixada"] is False
    assert copia["itens"][0]["revisao_id"] is None
    assert copia["itens"][0]["revisao"] != det["itens"][0]["revisao"]


def test_documento_fora_de_uso_nao_entra(client, h_admin, base):
    cert = base["docs"][0]
    r = client.post(f"/documentos/{cert['id']}/ciclo", headers=h_admin,
                    json={"status": "OBS", "motivo": "obsoleto"})
    assert r.status_code == 200, r.text
    p = criar_pacote(client, h_admin, base["projeto_id"])
    r = incluir(client, h_admin, p["id"], cert)
    assert r.status_code == 400 and "obsoleto" in r.json()["detail"]


def test_incluir_do_ativo_por_papel(client, h_admin, base):
    cert, des, man = base["docs"]
    a = client.post("/engenharia/ativos", headers=h_admin,
                    json={"projeto_id": base["projeto_id"], "tag": "P-101"}).json()
    for doc, papel in ((cert, "certificado"), (des, "desenho"), (man, "manual")):
        client.post(f"/engenharia/documentos/{doc['id']}/ativos", headers=h_admin,
                    json={"ativo_id": a["id"], "papel": papel})
    p = criar_pacote(client, h_admin, base["projeto_id"], ativo_id=a["id"])
    assert p["ativo"] == "P-101"
    incluir(client, h_admin, p["id"], cert, "Já incluído")
    r = client.post(f"/engenharia/pacotes/{p['id']}/itens/do-ativo", headers=h_admin, json={})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert {x["secao"] for x in corpo["adicionados"]} == {"Desenho", "Manual"}
    assert corpo["ignorados"][0]["motivo"] == "já está no pacote"
    assert len(corpo["pacote"]["itens"]) == 3
    # Ativo de outro projeto não pode ser o ativo do pacote.
    r = client.post("/engenharia/pacotes", headers=h_admin,
                    json={"projeto_id": base["projeto_id"], "nome": "x", "ativo_id": 9999})
    assert r.status_code == 400


def test_acl_do_pacote(client, db, h_admin, base):
    cert, des, _ = base["docs"]
    p = criar_pacote(client, h_admin, base["projeto_id"])
    incluir(client, h_admin, p["id"], cert)
    incluir(client, h_admin, p["id"], des)
    g = client.post(f"/engenharia/pacotes/{p['id']}/gerar", headers=h_admin).json()

    u = criar_usuario(db, "controle")
    h = auth(token_de(client, "controle"))
    # Sem distribute: lê, mas não cria nem gera.
    assert client.get(f"/engenharia/pacotes/{p['id']}", headers=h).status_code == 200
    r = client.post("/engenharia/pacotes", headers=h,
                    json={"projeto_id": base["projeto_id"], "nome": "x"})
    assert r.status_code == 403
    assert client.post(f"/engenharia/pacotes/{p['id']}/gerar", headers=h).status_code == 403

    # Com distribute, mas sem download num item: o lote não sai — nem gerar
    # nem baixar a geração pronta (a permissão é conferida na hora).
    conceder_projeto(db, u, base["projeto_id"], "distribute")
    negar(db, u, des["id"], "download")
    r = client.post(f"/engenharia/pacotes/{p['id']}/gerar", headers=h)
    assert r.status_code == 403 and "1 documento" in r.json()["detail"]
    r = client.get(f"/engenharia/pacotes/{p['id']}/geracoes/{g['id']}/download", headers=h)
    assert r.status_code == 403

    # Item ilegível: conta, não nomeia.
    negar(db, u, des["id"], "read")
    det = client.get(f"/engenharia/pacotes/{p['id']}", headers=h).json()
    assert [i["documento_id"] for i in det["itens"]] == [cert["id"]]
    assert det["itens_ocultos"] == 1 and det["pode_gerar"] is False


def test_excluir_rascunho_remove_o_zip(client, db, h_admin, base):
    from indoc import storage

    p = criar_pacote(client, h_admin, base["projeto_id"])
    incluir(client, h_admin, p["id"], base["docs"][0])
    g = client.post(f"/engenharia/pacotes/{p['id']}/gerar", headers=h_admin).json()
    chave = db.get(models.PacoteGeracao, g["id"]).chave
    assert storage.obter().existe(chave)
    assert client.delete(f"/engenharia/pacotes/{p['id']}", headers=h_admin).status_code == 200
    assert not storage.obter().existe(chave)
    assert client.get(f"/engenharia/pacotes/{p['id']}", headers=h_admin).status_code == 404
    assert client.get("/engenharia/pacotes", headers=h_admin).json() == []
