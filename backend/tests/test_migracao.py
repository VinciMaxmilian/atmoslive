"""FASE 83 — migração de sistemas antigos sobre o importador da FASE 57:
revisões agrupadas por código, rótulos/datas/autoria/status de origem
preservados e relatório de inconsistências."""
import io
import zipfile
from datetime import date

import pytest
from conftest import auth, criar_usuario, token_de

import models
from indoc.documents.revisao import STATUS_OBSOLETA
from indoc.integrations.models import Webhook, WebhookEntrega


def _csv(linhas):
    return ("﻿" + "\r\n".join(";".join(c) for c in linhas)).encode("utf-8")


def _zip(arquivos):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for nome, dados in arquivos.items():
            zf.writestr(nome, dados)
    return buf.getvalue()


CABECALHO = ["DOC_NUM", "TITULO", "REV", "DT_REV", "SITUACAO", "AUTOR", "ETAPA", "CADASTRO", "ARQ"]


@pytest.fixture
def base(client, h_admin, hierarquia, fluxo_inicial):
    return {**hierarquia, **fluxo_inicial}


def migrar(client, h, conteudo, nome="legado.zip", mapa_valores=None, opcoes=None):
    r = client.post("/importacoes", headers=h, data={"tipo": "migracao"},
                    files={"arquivo": (nome, conteudo, "application/zip")})
    assert r.status_code == 201, r.text
    lote = r.json()["lote"]
    mapeamento = {"DOC_NUM": "codigo", "TITULO": "nome", "REV": "revisao",
                  "DT_REV": "data_revisao", "SITUACAO": "status_documental",
                  "AUTOR": "autor_revisao", "ETAPA": "atividade", "CADASTRO": "data_criacao",
                  "ARQ": "arquivo"}
    r = client.put(f"/importacoes/{lote['id']}/mapeamento", headers=h, json={
        "mapeamento": mapeamento,
        "padroes": {"projeto": "Ponte", "tipo_documento": "Memorial"},
        "mapa_valores": mapa_valores or {"status_documental": {
            "Aprovado": "VIG", "Em vigor": "VIG", "Cancelado": "CAN", "Superado": "OBS"}},
        "opcoes": opcoes or {}})
    assert r.status_code == 200, r.text
    previa = client.post(f"/importacoes/{lote['id']}/validar", headers=h)
    assert previa.status_code == 200, previa.text
    return lote, previa.json()


def test_migracao_com_revisoes_datas_e_status(client, db, h_admin, admin, base):
    criar_usuario(db, "projetista1")
    db.add(Webhook(nome="erp", url="https://exemplo.com/hook", segredo="s",
                   eventos=["documento_criado"], ativo=True))
    db.commit()
    planilha = _csv([
        CABECALHO,
        ["LEG-001", "Memorial antigo", "A", "10/01/2009", "Superado", "projetista1", "", "05/01/2009",
         "legado/LEG-001_A.pdf"],
        ["LEG-001", "Memorial antigo", "B", "02/05/2010", "Superado", "ex-funcionario", "", "",
         "legado/LEG-001_B.pdf"],
        ["LEG-001", "Memorial revisado", "C", "2011-07-20", "Em vigor", "projetista1", "Aprovação", "",
         "legado/LEG-001_C.pdf | legado/LEG-001_C_anexo.pdf"],
        ["LEG-002", "Planta cancelada", "0", "2012-01-01", "Cancelado", "", "", "", "legado/sumiu.pdf"],
        ["LEG-003", "Revisão repetida", "A", "2013-01-01", "", "", "", "", ""],
        ["LEG-003", "Revisão repetida", "A", "2013-02-01", "", "", "", "", ""],
        ["", "Sem código", "0", "", "", "", "", "", ""],
        ["LEG-005", "Status estranho", "0", "", "Arquivado morto", "", "", "", ""],
    ])
    conteudo = _zip({"metadados.csv": planilha,
                     "legado/LEG-001_A.pdf": b"%PDF A", "legado/LEG-001_B.pdf": b"%PDF B",
                     "legado/LEG-001_C.pdf": b"%PDF C", "legado/LEG-001_C_anexo.pdf": b"%PDF C2"})
    lote, previa = migrar(client, h_admin, conteudo)
    t = previa["totais"]
    assert t["total"] == 8 and t["validas"] == 4 and t["documentos_previstos"] == 2, previa

    linhas = {li["numero"]: li for li in previa["linhas"]}
    assert linhas[3]["status"] == "valida"
    assert any("ex-funcionario" in a for a in linhas[3]["avisos"])        # autoria: aviso
    assert any("sumiu.pdf" in a for a in linhas[5]["avisos"])             # arquivo ausente: aviso
    assert any("repetida" in e for e in linhas[6]["erros"])
    assert any("repetida" in e for e in linhas[7]["erros"])
    assert any("código de origem" in e for e in linhas[8]["erros"])
    assert any("desconhecido" in e for e in linhas[9]["erros"])

    r = client.post(f"/importacoes/{lote['id']}/executar", headers=h_admin)
    assert r.status_code == 202
    final = client.get(f"/importacoes/{lote['id']}", headers=h_admin).json()
    assert final["status"] == "concluido_com_erros"
    assert final["documentos_criados"] == 2 and final["revisoes_criadas"] == 4
    assert final["arquivos_importados"] == 4

    doc = db.query(models.Documento).filter(models.Documento.codigo == "LEG-001").one()
    # Metadados do documento = estado atual na origem (última revisão).
    assert doc.nome == "Memorial revisado" and doc.status_documental == "VIG"
    assert doc.created_at.date() == date(2009, 1, 5)
    assert doc.atividade_atual_id == base["aprovacao_id"]
    revs = doc.revisoes
    assert [r.rotulo for r in revs] == ["A", "B", "C"]
    assert [r.indice for r in revs] == [0, 1, 2]
    assert revs[0].status == STATUS_OBSOLETA and revs[1].status == STATUS_OBSOLETA
    assert revs[2].status == "emitida" and doc.revisao_atual_id == revs[2].id
    assert revs[0].emitida_em == date(2009, 1, 10) and revs[0].criada_em.date() == date(2009, 1, 10)
    projetista = db.query(models.User).filter(models.User.username == "projetista1").one()
    assert revs[0].criada_por_id == projetista.id
    assert revs[1].criada_por_id == admin.id                 # autor desconhecido → quem executa
    assert sorted(a.arquivo_nome for a in revs[2].arquivos) == ["LEG-001_C.pdf", "LEG-001_C_anexo.pdf"]
    assert revs[0].arquivos[0].created_at.date() == date(2009, 1, 10)

    cancelado = db.query(models.Documento).filter(models.Documento.codigo == "LEG-002").one()
    assert cancelado.status_documental == "CAN" and cancelado.atividade_atual_id is None
    assert cancelado.revisao_atual.rotulo == "0" and cancelado.arquivos == []
    # Migração não dispara webhook por documento antigo.
    assert db.query(WebhookEntrega).count() == 0

    rel = client.get(f"/importacoes/{lote['id']}/relatorio", headers=h_admin).json()
    assert rel["por_status"] == {"ok": 4, "erro": 4}
    assert any("revisão '…' repetida" in g["mensagem"] for g in rel["erros"])
    assert any("não está no ZIP" in g["mensagem"] for g in rel["avisos"])


def test_grupo_com_erro_nao_entra_pela_metade(client, db, h_admin, base):
    """Uma revisão ruim derruba o documento inteiro: migrar só as revisões boas
    reescreveria a história com buracos."""
    planilha = _csv([CABECALHO,
                     ["LEG-9", "Doc", "A", "2010-01-01", "", "", "", "", ""],
                     ["LEG-9", "Doc", "B", "data ruim", "", "", "", "", ""]])
    lote, previa = migrar(client, h_admin, _zip({"metadados.csv": planilha}))
    assert previa["totais"]["validas"] == 0
    assert any("outra revisão" in e for e in previa["linhas"][0]["erros"])


def test_codigo_existente_e_projetos_divergentes(client, db, h_admin, base):
    from conftest import enviar_documento

    existente = enviar_documento(client, h_admin, {k: base[k] for k in (
        "ambiente_id", "area_id", "projeto_id", "tipo_documento_id")}, nome="Já no Indoc")
    r = client.post("/hierarquia/projetos", headers=h_admin,
                    json={"nome": "Viaduto", "area_id": base["area_id"]})
    assert r.status_code == 201
    planilha = _csv([["DOC_NUM", "TITULO", "PROJ"],
                     [existente["codigo"], "Colisão", "Ponte"],
                     ["LEG-X", "Dividido", "Ponte"],
                     ["LEG-X", "Dividido", "Viaduto"]])
    r = client.post("/importacoes", headers=h_admin, data={"tipo": "migracao"},
                    files={"arquivo": ("l.csv", planilha, "text/csv")})
    lote = r.json()["lote"]
    client.put(f"/importacoes/{lote['id']}/mapeamento", headers=h_admin, json={
        "mapeamento": {"DOC_NUM": "codigo", "TITULO": "nome", "PROJ": "projeto"},
        "padroes": {"tipo_documento": "Memorial"}})
    previa = client.post(f"/importacoes/{lote['id']}/validar", headers=h_admin).json()
    erros = {li["numero"]: " ".join(li["erros"]) for li in previa["linhas"]}
    assert "já existe" in erros[2]
    assert "projetos diferentes" in erros[3] and "projetos diferentes" in erros[4]


def test_migracao_e_restrita_ao_admin(client, db, h_admin, h_comum, base):
    lote, _ = migrar(client, h_admin, _zip({"metadados.csv": _csv([CABECALHO])}))
    assert client.get(f"/importacoes/{lote['id']}", headers=h_comum).status_code == 404
    r = client.post("/importacoes", headers=h_comum, data={"tipo": "migracao"},
                    files={"arquivo": ("l.csv", _csv([["a"], ["b"]]), "text/csv")})
    assert r.status_code == 403
    # Perfil de mapeamento de migração também é do admin.
    r = client.post("/importacoes/mapeamentos", headers=h_comum, json={
        "nome": "Legado", "tipo": "migracao", "mapeamento": {"X": "data_criacao"}})
    assert r.status_code == 403
    criar_usuario(db, "fulano")
    assert client.get("/importacoes/mapeamentos", headers=auth(token_de(client, "fulano"))).json() == []
