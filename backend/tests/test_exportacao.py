"""FASE 58 — exportação em massa: seleção, projeto, LD, GRD; ZIP assíncrono,
ACL, antivírus, auditoria, expiração — e o ZIP exportado reimporta."""
import csv
import hashlib
import io
import json
import zipfile
from datetime import timedelta

import pytest
from conftest import auth, criar_usuario, enviar_documento, token_de
from test_antivirus import MARCADOR, Detector

import models
from indoc import antivirus
from indoc.audit.models import AuditLog
from indoc.core.time import utcnow
from indoc.permissions.models import ACLEntry
from indoc.transfer import exportacao


def negar(db, user, doc_id, permission):
    db.add(ACLEntry(subject_type="usuario", subject_id=user.id, resource_type="documento",
                    resource_id=doc_id, permission=permission, allow=False))
    db.commit()


@pytest.fixture
def acervo(client, h_admin, hierarquia, fluxo_inicial, monkeypatch):
    monkeypatch.setattr(antivirus, "provedor", lambda: Detector())
    docs = {
        "A": enviar_documento(client, h_admin, hierarquia, nome="Alfa", arquivos=[
            ("arquivos", ("alfa.pdf", b"%PDF alfa", "application/pdf"))]),
        "B": enviar_documento(client, h_admin, hierarquia, nome="Beta", arquivos=[
            ("arquivos", ("beta.pdf", b"%PDF beta", "application/pdf"))]),
        "C": enviar_documento(client, h_admin, hierarquia, nome="Gama", arquivos=[
            ("arquivos", ("gama.pdf", b"%PDF " + MARCADOR, "application/pdf"))]),
        "D": enviar_documento(client, h_admin, hierarquia, nome="Delta"),
    }
    return {"docs": docs, **hierarquia}


def baixar(client, h, lote_id) -> zipfile.ZipFile:
    r = client.get(f"/exportacoes/{lote_id}/download", headers=h)
    assert r.status_code == 200, r.text
    assert r.headers["x-checksum-sha256"] == hashlib.sha256(r.content).hexdigest()
    return zipfile.ZipFile(io.BytesIO(r.content))


def linhas_csv(zf) -> list[dict]:
    texto = zf.read("metadados.csv").decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(texto), delimiter=";"))


def test_exportacao_de_projeto_com_acl_e_antivirus(client, db, h_comum, comum, acervo):
    a, b, c, d = (acervo["docs"][k] for k in "ABCD")
    negar(db, comum, b["id"], "download")    # lê, mas não baixa
    negar(db, comum, d["id"], "read")        # nem lê

    r = client.post("/exportacoes", headers=h_comum,
                    json={"origem": "projeto", "projeto_id": acervo["projeto_id"]})
    assert r.status_code == 202, r.text
    lote = client.get(f"/exportacoes/{r.json()['id']}", headers=h_comum).json()
    assert lote["status"] == "concluido", lote
    assert lote["total_documentos"] == 3 and lote["total_arquivos"] == 1

    zf = baixar(client, h_comum, lote["id"])
    nomes = zf.namelist()
    assert "metadados.csv" in nomes and "manifesto.json" in nomes
    linhas = linhas_csv(zf)
    assert {li["codigo"] for li in linhas} == {a["codigo"], b["codigo"], c["codigo"]}
    linha_a = next(li for li in linhas if li["codigo"] == a["codigo"])
    assert linha_a["nome"] == "Alfa" and linha_a["projeto"] == "Ponte"
    assert zf.read(linha_a["arquivo"]) == b"%PDF alfa"
    # O documento sem leitura não aparece nem no manifesto.
    manifesto = json.loads(zf.read("manifesto.json"))
    texto = json.dumps(manifesto)
    assert d["codigo"] not in texto
    motivos = {o["codigo"]: o["motivo"] for o in manifesto["omitidos"]}
    assert motivos[b["codigo"]] == "sem permissão de download"
    assert "antivírus" in motivos[c["codigo"]]
    assert manifesto["arquivos"][0]["sha256"] == hashlib.sha256(b"%PDF alfa").hexdigest()

    acoes = db.query(AuditLog).filter(AuditLog.action == "exportacao").all()
    assert len(acoes) == 2      # solicitação + download

    # Só quem pediu baixa; e se a permissão mudar depois, o ZIP não sai.
    criar_usuario(db, "outro1")
    h_outro = auth(token_de(client, "outro1"))
    assert client.get(f"/exportacoes/{lote['id']}/download", headers=h_outro).status_code == 404
    negar(db, comum, a["id"], "download")
    assert client.get(f"/exportacoes/{lote['id']}/download", headers=h_comum).status_code == 403


def test_selecao_por_codigo_e_todas_as_revisoes(client, db, h_admin, acervo):
    a = acervo["docs"]["A"]
    # Nova revisão de A (a regra de quando o workflow gera revisão não importa aqui).
    from indoc.documents import revisao_service

    doc = db.get(models.Documento, a["id"])
    revisao_service.avancar(db, doc, criada_por_id=doc.responsavel_id)
    db.commit()
    r = client.post("/exportacoes", headers=h_admin, json={
        "origem": "selecao", "codigos": [a["codigo"], "NAO-EXISTE"], "revisoes": "todas"})
    lote = r.json()
    assert lote["status"] == "concluido" and lote["total_documentos"] == 1
    linhas = linhas_csv(baixar(client, h_admin, lote["id"]))
    assert len(linhas) == 2 and len({li["revisao"] for li in linhas}) == 2

    r = client.post("/exportacoes", headers=h_admin, json={"origem": "selecao", "codigos": ["X"]})
    assert r.status_code == 422
    r = client.post("/exportacoes", headers=h_admin, json={"origem": "projeto", "projeto_id": 999})
    assert r.status_code == 404
    r = client.post("/exportacoes", headers=h_admin, json={"origem": "planeta"})
    assert r.status_code == 422


def test_exportacao_de_ld_congelada(client, db, h_admin, acervo):
    r = client.post("/ld/listas", headers=h_admin, json={
        "nome": "LD-01", "projeto_id": acervo["projeto_id"],
        "filtros_json": {"projeto_id": acervo["projeto_id"]}})
    assert r.status_code == 201, r.text
    lista = r.json()
    assert client.post(f"/ld/listas/{lista['id']}/congelar", headers=h_admin).status_code == 200
    lote = client.post("/exportacoes", headers=h_admin,
                       json={"origem": "ld", "lista_id": lista["id"], "arquivos": False}).json()
    assert lote["status"] == "concluido", lote
    assert lote["total_documentos"] == 4 and lote["total_arquivos"] == 0


def test_expiracao(client, db, h_admin, acervo):
    lote = client.post("/exportacoes", headers=h_admin,
                       json={"origem": "projeto", "projeto_id": acervo["projeto_id"]}).json()
    registro = db.get(models.LoteExportacao, lote["id"])
    registro.expira_em = utcnow() - timedelta(minutes=1)
    db.commit()
    assert exportacao.expirar(db) == 1
    assert client.get(f"/exportacoes/{lote['id']}/download", headers=h_admin).status_code == 410
    assert client.delete(f"/exportacoes/{lote['id']}", headers=h_admin).status_code == 200


def test_zip_exportado_reimporta(client, db, h_admin, acervo):
    """O formato de troca é um só: o ZIP da exportação entra na importação
    sem mapear nada à mão (aqui com os códigos trocados, para não colidir)."""
    lote = client.post("/exportacoes", headers=h_admin,
                       json={"origem": "projeto", "projeto_id": acervo["projeto_id"]}).json()
    zf = baixar(client, h_admin, lote["id"])
    linhas = linhas_csv(zf)
    for li in linhas:
        li["codigo"] = "NOVO-" + li["codigo"]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(linhas[0]), delimiter=";")
    w.writeheader()
    w.writerows(linhas)
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w") as novo:
        novo.writestr("metadados.csv", ("﻿" + buf.getvalue()).encode("utf-8"))
        for nome in zf.namelist():
            if nome.startswith("arquivos/"):
                novo.writestr(nome, zf.read(nome))

    r = client.post("/importacoes", headers=h_admin, data={"tipo": "importacao"},
                    files={"arquivo": ("reimporta.zip", saida.getvalue(), "application/zip")})
    imp = r.json()["lote"]
    for coluna in ("codigo", "nome", "projeto", "tipo_documento", "arquivo", "revisao"):
        assert imp["mapeamento"].get(coluna) == coluna, imp["mapeamento"]
    previa = client.post(f"/importacoes/{imp['id']}/validar", headers=h_admin).json()
    assert previa["totais"]["validas"] == 4, previa["linhas"]
    client.post(f"/importacoes/{imp['id']}/executar", headers=h_admin)
    novo_a = db.query(models.Documento).filter(
        models.Documento.codigo == "NOVO-" + acervo["docs"]["A"]["codigo"]).one()
    # Mesmo título no mesmo projeto = mesma pasta no storage: o nome ganha sufixo.
    assert novo_a.arquivos[0].arquivo_nome.startswith("alfa")
    assert novo_a.arquivos[0].checksum_sha256 == hashlib.sha256(b"%PDF alfa").hexdigest()


def test_listagens_com_custo_fixo(client, db, h_admin, admin, hierarquia):
    """FASE 63: /importacoes, /exportacoes e as linhas do lote custam o mesmo
    número de consultas com 1 ou com 6 registros (sem N+1)."""
    from test_performance import contar_consultas

    from indoc.transfer.models import LinhaImportacao, LoteExportacao, LoteImportacao

    def semear(n):
        for i in range(n):
            lote = LoteImportacao(tipo="importacao", status="validado", nome_arquivo=f"l{i}.csv",
                                  formato="csv", criado_por_id=admin.id)
            db.add(lote)
            db.flush()
            db.add(LinhaImportacao(lote_id=lote.id, numero=2, dados_json={"nome": "x"},
                                   status="valida"))
            db.add(LoteExportacao(origem="projeto", parametros_json={}, solicitado_por_id=admin.id,
                                  status="concluido"))
        db.commit()

    def custo():
        lote_id = db.query(LoteImportacao.id).first()[0]
        custos = []
        for url in ("/importacoes", "/exportacoes", f"/importacoes/{lote_id}/linhas"):
            with contar_consultas() as c:
                assert client.get(url, headers=h_admin).status_code == 200
            custos.append(c["n"])
        return custos

    semear(1)
    antes = custo()
    semear(5)
    assert custo() == antes
