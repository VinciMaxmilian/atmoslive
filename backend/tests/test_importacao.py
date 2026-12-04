"""FASE 57 — importação em massa: CSV, XLSX e ZIP, mapeamento, pré-visualização,
validação linha a linha, execução em background, ACL e antivírus."""
import io
import zipfile
from datetime import date

import pytest
from conftest import auth, criar_usuario, token_de
from openpyxl import Workbook
from test_antivirus import MARCADOR, Detector

import config
import models
from indoc import antivirus
from indoc.audit.models import AuditLog


def csv_bytes(linhas: list[list[str]], sep=";") -> bytes:
    return ("﻿" + "\r\n".join(sep.join(c for c in linha) for linha in linhas)).encode("utf-8")


def enviar(client, h, conteudo: bytes, nome="lote.csv", tipo="importacao", **extra):
    r = client.post("/importacoes", headers=h, data={"tipo": tipo, **extra},
                    files={"arquivo": (nome, conteudo, "application/octet-stream")})
    return r


def mapear(client, h, lote_id, mapeamento, padroes=None, mapa_valores=None, opcoes=None):
    return client.put(f"/importacoes/{lote_id}/mapeamento", headers=h, json={
        "mapeamento": mapeamento, "padroes": padroes or {}, "mapa_valores": mapa_valores or {},
        "opcoes": opcoes or {}})


@pytest.fixture
def base(client, h_admin, hierarquia, fluxo_inicial):
    return hierarquia


def test_csv_fluxo_completo(client, db, h_admin, admin, base):
    conteudo = csv_bytes([
        ["Código", "Título", "Disciplina", "Data de emissão", "Páginas", "Responsável"],
        ["IMP-001", "Memorial de cálculo", "MEC", "05/03/2026", "12", "admin1"],
        ["", "Planta baixa", "Elétrica", "2026-03-10", "", ""],
        ["IMP-003", "", "MEC", "", "", ""],                       # sem título
        ["IMP-004", "Lista de cabos", "XYZ", "", "", ""],           # disciplina inexistente
        ["IMP-001", "Duplicado", "MEC", "", "", ""],                # código repetido
        ["IMP-006", "Data ruim", "", "31/02/2026", "", ""],         # data inválida
        ["IMP-007", "Quem?", "", "", "", "fulano"],                 # responsável inexistente
    ])
    r = enviar(client, h_admin, conteudo)
    assert r.status_code == 201, r.text
    corpo = r.json()
    lote = corpo["lote"]
    assert lote["status"] == "rascunho" and lote["total_linhas"] == 7 and lote["formato"] == "csv"
    # Sugestão pelo cabeçalho, sem acento nem caixa.
    assert lote["mapeamento"] == {
        "Código": "codigo", "Título": "nome", "Disciplina": "disciplina",
        "Data de emissão": "data_emissao", "Páginas": "paginas", "Responsável": "responsavel"}
    assert corpo["amostra"][0]["numero"] == 2
    assert corpo["amostra"][0]["valores"]["Título"] == "Memorial de cálculo"

    # Executar antes de validar é recusado.
    assert client.post(f"/importacoes/{lote['id']}/executar", headers=h_admin).status_code == 409

    r = mapear(client, h_admin, lote["id"], lote["mapeamento"],
               padroes={"projeto": str(base["projeto_id"]), "tipo_documento": "Memorial"})
    assert r.status_code == 200, r.text

    r = client.post(f"/importacoes/{lote['id']}/validar", headers=h_admin)
    assert r.status_code == 200, r.text
    previa = r.json()
    assert previa["totais"]["validas"] == 2 and previa["totais"]["com_erro"] == 5
    por_linha = {li["numero"]: li for li in previa["linhas"]}
    assert por_linha[2]["status"] == "valida"
    assert any("título" in e for e in por_linha[4]["erros"])
    assert any("XYZ" in e for e in por_linha[5]["erros"])
    assert any("repetido" in e for e in por_linha[6]["erros"])
    assert any("inválida" in e for e in por_linha[7]["erros"])
    assert any("fulano" in e for e in por_linha[8]["erros"])
    # A pré-visualização não grava documento nenhum.
    assert db.query(models.Documento).count() == 0

    erros = client.get(f"/importacoes/{lote['id']}/linhas?status=erro", headers=h_admin).json()
    assert erros["total"] == 5

    r = client.post(f"/importacoes/{lote['id']}/executar", headers=h_admin)
    assert r.status_code == 202, r.text
    final = client.get(f"/importacoes/{lote['id']}", headers=h_admin).json()
    assert final["status"] == "concluido_com_erros"
    assert final["documentos_criados"] == 2 and final["linhas_ok"] == 2

    d1 = db.query(models.Documento).filter(models.Documento.codigo == "IMP-001").one()
    assert d1.nome == "Memorial de cálculo" and d1.paginas == 12
    assert d1.data_emissao == date(2026, 3, 5)
    assert d1.disciplina.codigo == "MEC" and d1.status_documental == "VIG"
    assert d1.atividade_atual_id is not None           # entrou no workflow como o upload
    assert d1.revisao_atual is not None
    d2 = db.query(models.Documento).filter(models.Documento.nome == "Planta baixa").one()
    assert d2.codigo                                    # código gerado (provisório)
    assert d2.responsavel_id == admin.id                # vazio = quem executa

    acoes = db.query(AuditLog).filter(AuditLog.action == "importacao").all()
    assert {a.document_id for a in acoes if a.document_id} == {d1.id, d2.id}

    rel = client.get(f"/importacoes/{lote['id']}/relatorio", headers=h_admin).json()
    assert rel["por_status"] == {"ok": 2, "erro": 5}
    assert any("não existe na taxonomia" in g["mensagem"] for g in rel["erros"])
    csv_rel = client.get(f"/importacoes/{lote['id']}/relatorio?formato=csv", headers=h_admin)
    assert csv_rel.status_code == 200 and "IMP-004" in csv_rel.content.decode("utf-8-sig")

    # Lote executado não é remapeado.
    assert mapear(client, h_admin, lote["id"], lote["mapeamento"]).status_code == 409


def test_xlsx_com_campo_dinamico_e_traducao_de_valores(client, db, h_admin, base):
    r = client.post(f"/hierarquia/tipos-documento/{base['tipo_documento_id']}/campos",
                    headers=h_admin, json={"nome": "Contrato", "tipo": "text"})
    assert r.status_code in (200, 201), r.text

    wb = Workbook()
    ws = wb.active
    ws.append(["Numero", "Titulo", "Projeto", "Disc", "Emitido em", "Contrato"])
    ws.append(["X-1", "Fundação", "Ponte", "Mecânica", date(2026, 1, 15), "CT-99"])
    ws.append(["X-2", "Estrutura", "ponte", "Civil-velho", None, None])
    buf = io.BytesIO()
    wb.save(buf)

    lote = enviar(client, h_admin, buf.getvalue(), nome="lote.xlsx").json()["lote"]
    assert lote["mapeamento"]["Contrato"] == "campo:Contrato"
    mapa = {**lote["mapeamento"], "Disc": "disciplina", "Emitido em": "data_emissao"}
    assert mapear(client, h_admin, lote["id"], mapa, padroes={"tipo_documento": "Memorial"},
                  mapa_valores={"disciplina": {"Civil-velho": "MEC"}}).status_code == 200
    previa = client.post(f"/importacoes/{lote['id']}/validar", headers=h_admin).json()
    assert previa["totais"]["validas"] == 2, previa
    client.post(f"/importacoes/{lote['id']}/executar", headers=h_admin)

    x1 = db.query(models.Documento).filter(models.Documento.codigo == "X-1").one()
    assert x1.data_emissao == date(2026, 1, 15) and x1.projeto_id == base["projeto_id"]
    valores = {v.campo.nome: v.valor for v in x1.valores_campos}
    assert valores == {"Contrato": "CT-99"}
    x2 = db.query(models.Documento).filter(models.Documento.codigo == "X-2").one()
    assert x2.disciplina.codigo == "MEC"


def _zip(arquivos: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for nome, dados in arquivos.items():
            zf.writestr(nome, dados)
    return buf.getvalue()


def test_zip_com_arquivos_e_antivirus(client, db, h_admin, base, monkeypatch):
    monkeypatch.setattr(antivirus, "provedor", lambda: Detector())
    planilha = csv_bytes([
        ["codigo", "nome", "arquivo"],
        ["Z-1", "Com arquivo", "pdfs/z1.pdf"],
        ["Z-2", "Dois arquivos", "pdfs\\z2a.pdf | pdfs/z2b.pdf"],
        ["Z-3", "Infectado", "pdfs/virus.pdf"],
        ["Z-4", "Sem o arquivo", "pdfs/nao-existe.pdf"],
        ["Z-5", "Extensão proibida", "script.exe"],
        ["Z-6", "Fuga", "../../etc/passwd"],
    ])
    conteudo = _zip({"metadados.csv": planilha, "pdfs/z1.pdf": b"%PDF z1",
                     "pdfs/z2a.pdf": b"%PDF z2a", "pdfs/z2b.pdf": b"%PDF z2b",
                     "pdfs/virus.pdf": b"%PDF " + MARCADOR, "script.exe": b"MZ"})
    lote = enviar(client, h_admin, conteudo, nome="acervo.zip").json()["lote"]
    assert lote["formato"] == "zip" and lote["planilha"] == "metadados.csv"
    assert lote["mapeamento"]["arquivo"] == "arquivo"
    mapear(client, h_admin, lote["id"], lote["mapeamento"],
           padroes={"projeto": "Ponte", "tipo_documento": "Memorial"})
    previa = client.post(f"/importacoes/{lote['id']}/validar", headers=h_admin).json()
    assert previa["totais"] == {"total": 6, "validas": 3, "com_erro": 3, "com_aviso": 0,
                                "documentos_previstos": 3}
    client.post(f"/importacoes/{lote['id']}/executar", headers=h_admin)
    final = client.get(f"/importacoes/{lote['id']}", headers=h_admin).json()
    assert final["arquivos_importados"] == 4

    z2 = db.query(models.Documento).filter(models.Documento.codigo == "Z-2").one()
    assert sorted(a.arquivo_nome for a in z2.arquivos) == ["z2a.pdf", "z2b.pdf"]
    assert all(a.checksum_sha256 and a.revisao_id == z2.revisao_atual_id for a in z2.arquivos)
    z3 = db.query(models.Documento).filter(models.Documento.codigo == "Z-3").one()
    infectado = z3.arquivos[0]
    assert infectado.antivirus_status == "infectado"
    assert infectado.arquivo_path.startswith("quarentena/")
    r = client.get(f"/documentos/arquivos/{infectado.id}/download", headers=h_admin)
    assert r.status_code == 423
    z1 = db.query(models.Documento).filter(models.Documento.codigo == "Z-1").one()
    r = client.get(f"/documentos/arquivos/{z1.arquivos[0].id}/download", headers=h_admin)
    assert r.status_code == 200 and r.content == b"%PDF z1"


def test_zip_sem_planilha_e_formato_invalido(client, h_admin, base):
    r = enviar(client, h_admin, _zip({"a.pdf": b"%PDF"}), nome="x.zip")
    assert r.status_code == 422 and "planilha" in r.json()["detail"]
    r = enviar(client, h_admin, b"abc", nome="x.exe")
    assert r.status_code == 415
    r = enviar(client, h_admin, csv_bytes([["Título"]]), nome="vazio.csv")
    assert r.status_code == 201


def test_mapeamento_invalido(client, h_admin, base):
    lote = enviar(client, h_admin, csv_bytes([["Titulo", "Arq"], ["A", "a.pdf"]])).json()["lote"]
    assert mapear(client, h_admin, lote["id"], {"Nada": "nome"}).status_code == 422
    assert mapear(client, h_admin, lote["id"], {"Titulo": "senha"}).status_code == 422
    assert mapear(client, h_admin, lote["id"], {"Titulo": "nome", "Arq": "arquivo"}).status_code == 422
    assert mapear(client, h_admin, lote["id"], {"Arq": "codigo"}).status_code == 422   # sem título
    # Destino exclusivo da migração não vale na importação comum.
    assert mapear(client, h_admin, lote["id"], {"Titulo": "nome", "Arq": "data_criacao"}).status_code == 422


def test_acl_por_linha_e_visibilidade_do_lote(client, db, h_admin, base):
    from indoc.permissions.models import ACLEntry

    leitor = criar_usuario(db, "leitor1")
    db.add(ACLEntry(subject_type="usuario", subject_id=leitor.id, resource_type="projeto",
                    resource_id=base["projeto_id"], permission="create", allow=False))
    db.commit()
    h_leitor = auth(token_de(client, "leitor1"))

    # Migração é do admin.
    r = enviar(client, h_leitor, csv_bytes([["Titulo"], ["A"]]), tipo="migracao")
    assert r.status_code == 403

    lote = enviar(client, h_leitor, csv_bytes([["Titulo"], ["A"]])).json()["lote"]
    mapear(client, h_leitor, lote["id"], {"Titulo": "nome"},
           padroes={"projeto": "Ponte", "tipo_documento": "Memorial"})
    previa = client.post(f"/importacoes/{lote['id']}/validar", headers=h_leitor).json()
    assert previa["totais"]["validas"] == 0
    assert "sem permissão" in previa["linhas"][0]["erros"][0]

    # O lote de um é invisível para outro usuário comum; o admin vê.
    criar_usuario(db, "outro1")
    h_outro = auth(token_de(client, "outro1"))
    assert client.get(f"/importacoes/{lote['id']}", headers=h_outro).status_code == 404
    assert client.get("/importacoes", headers=h_outro).json()["total"] == 0
    assert client.get(f"/importacoes/{lote['id']}", headers=h_admin).status_code == 200


def test_execucao_em_passagens_e_revalidacao(client, db, h_admin, base, monkeypatch):
    """Uma unidade por passagem: o worker reenfileira até acabar. E o código
    criado por outro caminho entre a validação e a execução vira erro."""
    monkeypatch.setattr(config, "IMPORTACAO_UNIDADES_POR_TAREFA", 1)
    linhas = [["codigo", "nome"]] + [[f"P-{i}", f"Doc {i}"] for i in range(4)]
    lote = enviar(client, h_admin, csv_bytes(linhas)).json()["lote"]
    mapear(client, h_admin, lote["id"], lote["mapeamento"],
           padroes={"projeto": "Ponte", "tipo_documento": "Memorial"})
    assert client.post(f"/importacoes/{lote['id']}/validar", headers=h_admin).json()[
        "totais"]["validas"] == 4

    # Alguém cria P-2 por fora depois da pré-visualização.
    doc = db.query(models.Documento).first()
    assert doc is None
    from indoc.transfer import importacao

    outro = enviar(client, h_admin, csv_bytes([["codigo", "nome"], ["P-2", "Concorrente"]])).json()["lote"]
    mapear(client, h_admin, outro["id"], outro["mapeamento"],
           padroes={"projeto": "Ponte", "tipo_documento": "Memorial"})
    client.post(f"/importacoes/{outro['id']}/validar", headers=h_admin)
    client.post(f"/importacoes/{outro['id']}/executar", headers=h_admin)

    client.post(f"/importacoes/{lote['id']}/executar", headers=h_admin)
    final = client.get(f"/importacoes/{lote['id']}", headers=h_admin).json()
    assert final["status"] == "concluido_com_erros" and final["documentos_criados"] == 3
    linha = client.get(f"/importacoes/{lote['id']}/linhas?status=erro", headers=h_admin).json()
    assert "já existe" in linha["itens"][0]["erros"][-1]
    # Processar de novo um lote concluído não faz nada (idempotência).
    assert importacao.processar(db, lote["id"]) is False
    assert db.query(models.Documento).count() == 4


def test_perfil_de_mapeamento_reaplicado(client, h_admin, base):
    r = client.post("/importacoes/mapeamentos", headers=h_admin, json={
        "nome": "GED antigo", "mapeamento": {"DOC_NUM": "codigo", "DOC_TIT": "nome"},
        "padroes": {"projeto": "Ponte", "tipo_documento": "Memorial"}})
    assert r.status_code == 201, r.text
    perfil = r.json()
    lote = enviar(client, h_admin, csv_bytes([["DOC_NUM", "DOC_TIT"], ["G-1", "Antigo"]]),
                  perfil_id=str(perfil["id"])).json()["lote"]
    assert lote["mapeamento"] == {"DOC_NUM": "codigo", "DOC_TIT": "nome"}
    assert lote["padroes"]["projeto"] == "Ponte"
    assert client.post("/importacoes/mapeamentos", headers=h_admin,
                       json={"nome": "GED antigo", "mapeamento": {}}).status_code == 409


def test_modelo_e_destinos(client, h_comum):
    r = client.get("/importacoes/modelo.csv", headers=h_comum)
    assert r.status_code == 200
    cabecalho = r.content.decode("utf-8-sig").strip().split(";")
    assert "codigo" in cabecalho and "data_criacao" not in cabecalho
    d = client.get("/importacoes/destinos?tipo=migracao", headers=h_comum).json()
    assert any(x["destino"] == "data_criacao" for x in d["destinos"])
