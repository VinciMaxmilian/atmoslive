"""Framework de relatórios (FASE 44).

Três coisas importam aqui e são o que os testes guardam:

1. um relatório é **dado** — o catálogo se monta sozinho a partir das
   definições, e acrescentar um não exige endpoint novo;
2. os três formatos saem da **mesma** consulta, então não podem discordar;
3. a ACL vale no relatório como em qualquer leitura — senão ele seria o
   caminho mais curto para tirar da base o que a tela não mostra.
"""
import csv
import io

import pytest

import models
from indoc.reports.base import Coluna, Tabela
from indoc.reports.definicoes import RELATORIOS


def linhas_do_csv(conteudo: bytes) -> list[list[str]]:
    texto = conteudo.decode("utf-8-sig")
    return list(csv.reader(io.StringIO(texto), delimiter=";"))


@pytest.fixture
def com_dados(client, db, h_comum, h_admin, documento, hierarquia):
    """Um documento com disciplina, previsão vencida e uma revisão."""
    doc = db.query(models.Documento).filter(
        models.Documento.id == documento["id"]
    ).first()
    from datetime import date, timedelta

    disciplina = db.query(models.TaxonomyItem).join(models.Taxonomy).filter(
        models.Taxonomy.slug == "disciplina"
    ).first()
    doc.disciplina_id = disciplina.id if disciplina else None
    doc.data_prevista = date.today() - timedelta(days=5)
    db.commit()
    return {"documento": documento, "disciplina": disciplina}


# ────────────────────────── catálogo ──────────────────────────

def test_catalogo_lista_os_sete_relatorios_do_plano(client, h_comum):
    r = client.get("/relatorios", headers=h_comum)
    assert r.status_code == 200
    chaves = {item["chave"] for item in r.json()["relatorios"]}
    assert chaves == {
        "ld", "atraso", "workflow", "auditoria",
        "transmittals", "revisoes", "documentos_por_disciplina",
    }


def test_catalogo_traz_os_filtros_de_cada_relatorio(client, h_comum):
    """A UI se monta daqui — nenhum filtro é hardcodado na tela."""
    itens = {i["chave"]: i for i in client.get("/relatorios", headers=h_comum).json()["relatorios"]}
    filtros = {f["nome"] for f in itens["transmittals"]["filtros"]}
    assert {"projeto_id", "status", "de", "ate"} <= filtros


def test_relatorio_desconhecido_da_404(client, h_comum):
    r = client.get("/relatorios/inventado", headers=h_comum)
    assert r.status_code == 404


def test_formato_invalido_e_rejeitado(client, h_comum):
    r = client.get("/relatorios/ld", headers=h_comum, params={"formato": "docx"})
    assert r.status_code == 400


# ────────────────────────── os três formatos ──────────────────────────

def test_csv_abre_no_excel_em_portugues(client, h_comum, com_dados):
    r = client.get("/relatorios/ld", headers=h_comum, params={"formato": "csv"})
    assert r.status_code == 200
    assert "text/csv" in r.headers["content-type"]
    # BOM + ';': sem os dois o Excel pt-BR joga tudo numa coluna só.
    assert r.content.startswith(b"\xef\xbb\xbf")
    assert b";" in r.content.splitlines()[0]


def test_xlsx_e_uma_planilha_de_verdade(client, h_comum, com_dados):
    from openpyxl import load_workbook

    r = client.get("/relatorios/ld", headers=h_comum, params={"formato": "xlsx"})
    assert r.status_code == 200
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.active.max_row >= 2


def test_pdf_sai_com_assinatura_de_pdf(client, h_comum, com_dados):
    r = client.get("/relatorios/ld", headers=h_comum, params={"formato": "pdf"})
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")


def test_os_tres_formatos_trazem_o_mesmo_documento(client, h_comum, com_dados):
    """É o ponto do framework: uma consulta, três renderizações.

    Duas consultas independentes divergiriam no dia em que uma mudasse — e é
    o PDF que vai para fora da empresa.
    """
    from openpyxl import load_workbook

    codigo = com_dados["documento"]["codigo"]

    csv_resp = client.get("/relatorios/ld", headers=h_comum, params={"formato": "csv"})
    xlsx_resp = client.get("/relatorios/ld", headers=h_comum, params={"formato": "xlsx"})
    pdf_resp = client.get("/relatorios/ld", headers=h_comum, params={"formato": "pdf"})

    assert any(codigo in celula for linha in linhas_do_csv(csv_resp.content)
               for celula in linha)

    planilha = load_workbook(io.BytesIO(xlsx_resp.content)).active
    valores = {str(c.value) for linha in planilha.iter_rows() for c in linha}
    assert codigo in valores

    # O PDF é binário comprimido; o que dá para afirmar sem parser é que ele
    # foi gerado e tem conteúdo. A igualdade de dados está garantida por
    # construção: os três saem da mesma `Tabela`.
    assert len(pdf_resp.content) > 1000


def test_nome_do_arquivo_vem_no_content_disposition(client, h_comum, com_dados):
    r = client.get("/relatorios/atraso", headers=h_comum, params={"formato": "xlsx"})
    assert 'filename="atraso.xlsx"' in r.headers["content-disposition"]


# ────────────────────────── conteúdo dos relatórios ──────────────────────────

def test_relatorio_de_atraso_traz_o_documento_vencido(client, h_comum, com_dados):
    r = client.get("/relatorios/atraso", headers=h_comum, params={"formato": "csv"})
    linhas = linhas_do_csv(r.content)
    assert linhas[0][0] == "Código"
    assert any(com_dados["documento"]["codigo"] in linha[0] for linha in linhas[1:])


def test_documento_entregue_sai_do_relatorio_de_atraso(client, db, h_comum, com_dados):
    from datetime import date

    doc = db.query(models.Documento).filter(
        models.Documento.id == com_dados["documento"]["id"]
    ).first()
    doc.data_real = date.today()
    db.commit()

    linhas = linhas_do_csv(
        client.get("/relatorios/atraso", headers=h_comum,
                   params={"formato": "csv"}).content
    )
    assert len(linhas) == 1  # só o cabeçalho


def test_relatorio_de_workflow_mostra_onde_o_documento_esta(client, h_comum, com_dados):
    linhas = linhas_do_csv(
        client.get("/relatorios/workflow", headers=h_comum,
                   params={"formato": "csv"}).content
    )
    assert "Atividade" in linhas[0]
    assert len(linhas) >= 2


def test_relatorio_de_revisoes_traz_a_revisao_inicial(client, h_comum, com_dados):
    linhas = linhas_do_csv(
        client.get("/relatorios/revisoes", headers=h_comum,
                   params={"formato": "csv"}).content
    )
    assert any(com_dados["documento"]["codigo"] in linha[0] for linha in linhas[1:])


def test_por_disciplina_fecha_com_uma_linha_de_total(client, h_comum, com_dados):
    linhas = linhas_do_csv(
        client.get("/relatorios/documentos_por_disciplina", headers=h_comum,
                   params={"formato": "csv"}).content
    )
    assert linhas[-1][0] == "TOTAL"


def test_documento_sem_disciplina_nao_some_do_agregado(client, db, h_comum, documento):
    """Um total que não bate com a base é pior que uma linha feia."""
    linhas = linhas_do_csv(
        client.get("/relatorios/documentos_por_disciplina", headers=h_comum,
                   params={"formato": "csv"}).content
    )
    assert any(linha[0] == "(sem disciplina)" for linha in linhas)
    total = next(linha for linha in linhas if linha[0] == "TOTAL")
    assert int(total[1]) == 1


def test_relatorio_vazio_ainda_gera_pdf(client, h_comum):
    """Sem registros o PDF continua saindo, dizendo que não há registros —
    devolver erro faria a tela parecer quebrada."""
    r = client.get("/relatorios/atraso", headers=h_comum, params={"formato": "pdf"})
    assert r.status_code == 200
    assert r.content.startswith(b"%PDF")


# ────────────────────────── ACL ──────────────────────────

def test_relatorio_respeita_a_acl(client, db, h_admin, com_dados):
    """Sem acesso ao projeto, o relatório vem vazio — não é um atalho."""
    from conftest import auth, token_de

    from indoc.permissions.models import Perfil, UsuarioPerfil

    restrito = db.query(models.User).filter(models.User.username == "sem-acesso").first()
    if restrito is None:
        from auth import hash_password

        restrito = models.User(username="sem-acesso", email="sem@indoc.local",
                               hashed_password=hash_password("senha-forte-123"),
                               role="user")
        db.add(restrito)
        db.commit()
        db.refresh(restrito)
        # Perfil `consulta` SEM escopo algum: autenticado, mas sem projeto.
        perfil = db.query(Perfil).filter(Perfil.nome == "consulta").first()
        db.add(UsuarioPerfil(usuario_id=restrito.id, perfil_id=perfil.id,
                             resource_type="projeto", resource_id=999999))
        db.commit()

    h = auth(token_de(client, "sem-acesso"))
    linhas = linhas_do_csv(
        client.get("/relatorios/ld", headers=h, params={"formato": "csv"}).content
    )
    assert len(linhas) == 1  # cabeçalho e nada mais


def test_auditoria_e_restrita_a_administradores(client, h_comum, h_admin):
    """O log tem IP e sessão de todo mundo: não é leitura de projeto, é
    leitura sobre pessoas."""
    assert client.get("/relatorios/auditoria", headers=h_comum,
                      params={"formato": "csv"}).status_code == 403
    assert client.get("/relatorios/auditoria", headers=h_admin,
                      params={"formato": "csv"}).status_code == 200


def test_emissao_de_relatorio_e_auditada(client, db, h_comum, com_dados):
    from indoc.audit.models import AuditLog

    antes = db.query(AuditLog).filter(AuditLog.action == "exportacao").count()
    client.get("/relatorios/ld", headers=h_comum, params={"formato": "pdf"})
    assert db.query(AuditLog).filter(AuditLog.action == "exportacao").count() == antes + 1


# ────────────────────────── filtros ──────────────────────────

def test_filtro_desconhecido_e_ignorado_em_silencio(client, h_comum, com_dados):
    """Link antigo com filtro que deixou de existir deve abrir, não dar 400."""
    r = client.get("/relatorios/ld", headers=h_comum,
                   params={"formato": "csv", "filtro_que_nao_existe": "x"})
    assert r.status_code == 200


def test_valor_invalido_em_filtro_declarado_e_recusado(client, h_admin):
    r = client.get("/relatorios/auditoria", headers=h_admin,
                   params={"formato": "csv", "de": "ontem"})
    assert r.status_code == 400
    assert "De" in r.json()["detail"]


def test_filtro_de_projeto_restringe(client, db, h_comum, h_admin, com_dados, hierarquia):
    outro = client.post("/hierarquia/projetos", headers=h_admin,
                        json={"nome": "Outro", "area_id": hierarquia["area_id"]}).json()

    linhas = linhas_do_csv(
        client.get("/relatorios/ld", headers=h_comum,
                   params={"formato": "csv", "projeto_id": outro["id"]}).content
    )
    assert len(linhas) == 1


# ────────────────────────── renderizadores ──────────────────────────

def test_renderizadores_nao_consultam_o_banco():
    """Recebem a Tabela pronta — é o que garante que os formatos concordem."""
    from indoc.reports import renderers

    tabela = Tabela(
        titulo="Teste",
        colunas=[Coluna("a", "A"), Coluna("n", "N", tipo="numero")],
        linhas=[{"a": "x", "n": 1}, {"a": "y", "n": 2}],
    )
    assert b"A;N" in renderers.para_csv(tabela)
    assert renderers.para_xlsx(tabela)[:2] == b"PK"
    assert renderers.para_pdf(tabela).startswith(b"%PDF")


def test_datas_saem_iguais_em_qualquer_formato():
    """A formatação é centralizada: se cada renderizador fizesse a sua, o CSV
    e o PDF do mesmo relatório mostrariam datas diferentes."""
    from datetime import date

    from indoc.reports.base import texto_de

    assert texto_de(date(2026, 3, 9), "data") == "09/03/2026"
    assert texto_de(None) == ""
    assert texto_de(True) == "Sim"


def test_caractere_de_marcacao_no_titulo_nao_quebra_o_pdf():
    """Um `<` no título viraria tag no reportlab."""
    from indoc.reports import renderers

    tabela = Tabela(
        titulo="Teste", colunas=[Coluna("a", "A")],
        linhas=[{"a": "Viga <W200> & suporte"}],
    )
    assert renderers.para_pdf(tabela).startswith(b"%PDF")


def test_definicoes_declaram_formatos_validos():
    from indoc.reports.base import FORMATOS

    for relatorio in RELATORIOS.values():
        assert set(relatorio.formatos) <= set(FORMATOS)
        assert relatorio.chave and relatorio.nome and relatorio.descricao


# ────────────────────────── os três pendentes que a FASE 44 destrava ─────────

def test_pdf_da_grd(client, db, h_admin, h_comum, documento, hierarquia):
    """FASE 23: o PDF é a GRD impressa, com a revisão que de fato saiu."""
    grd = client.post("/grds", headers=h_admin, json={
        "projeto_id": hierarquia["projeto_id"], "destino": "Construtora X",
    }).json()
    client.post(f"/grds/{grd['id']}/itens", headers=h_admin,
                json={"documento_id": documento["id"]})
    client.post(f"/grds/{grd['id']}/emitir", headers=h_admin)

    r = client.get(f"/grds/{grd['id']}/pdf", headers=h_admin)
    assert r.status_code == 200
    assert r.content.startswith(b"%PDF")
    assert grd["numero"].replace("/", "-") in r.headers["content-disposition"]


def test_pdf_da_grd_exige_leitura_do_projeto(client, db, h_admin, documento, hierarquia):
    from conftest import auth, criar_usuario, token_de

    from indoc.permissions.models import UsuarioPerfil

    grd = client.post("/grds", headers=h_admin, json={
        "projeto_id": hierarquia["projeto_id"], "destino": "X",
    }).json()

    alheio = criar_usuario(db, "alheio1")
    db.query(UsuarioPerfil).filter(UsuarioPerfil.usuario_id == alheio.id).delete()
    db.commit()

    h = auth(token_de(client, "alheio1"))
    assert client.get(f"/grds/{grd['id']}/pdf", headers=h).status_code == 403


def test_xlsx_da_ld(client, h_comum, com_dados):
    """FASE 20: a planilha que faltava."""
    from openpyxl import load_workbook

    r = client.get("/ld/exportar", headers=h_comum, params={"formato": "xlsx"})
    assert r.status_code == 200
    planilha = load_workbook(io.BytesIO(r.content)).active
    valores = {str(c.value) for linha in planilha.iter_rows() for c in linha}
    assert com_dados["documento"]["codigo"] in valores
    # Rótulo legível na planilha; o CSV mantém a chave do campo.
    assert "Código" in valores


def test_csv_da_ld_mantem_o_contrato_anterior(client, h_comum, com_dados):
    """O cabeçalho do CSV continua com a chave do campo — é exportação de
    dados, feita para ser relida por outra ferramenta."""
    r = client.get("/ld/exportar", headers=h_comum)
    assert r.text.lstrip("﻿").splitlines()[0].startswith("codigo;")


def test_pdf_da_ld(client, h_comum, com_dados):
    r = client.get("/ld/exportar", headers=h_comum, params={"formato": "pdf"})
    assert r.content.startswith(b"%PDF")


def test_folha_de_comentarios(client, db, h_admin, documento):
    """FASE 17: o documento que volta ao projetista.

    Comenta como admin porque `usuario_padrao` não tem `comment` — é
    permissão a conceder, não padrão (ver `test_colaboracao.py`).
    """
    r = client.post(f"/documentos/{documento['id']}/comentarios", headers=h_admin, json={
        "texto": "Revisar a cota da viga V3.",
        "codigo": "C-01", "pagina": 4, "item": "3.2",
    })
    assert r.status_code == 201, r.text

    r = client.get(f"/documentos/{documento['id']}/comentarios/folha",
                   headers=h_admin, params={"formato": "csv"})
    assert r.status_code == 200
    linhas = linhas_do_csv(r.content)
    assert linhas[0][0] == "Item"
    assert any("V3" in celula for linha in linhas[1:] for celula in linha)


def test_folha_acha_a_thread_e_liga_a_resposta_ao_pai(client, db, h_admin, documento):
    """Uma folha impressa não indenta: cada resposta vira linha, apontando
    para o item de que trata."""
    pai = client.post(f"/documentos/{documento['id']}/comentarios", headers=h_admin,
                      json={"texto": "Cota errada", "codigo": "C-01"}).json()
    client.post(f"/documentos/{documento['id']}/comentarios", headers=h_admin,
                json={"texto": "Corrigido na rev 2", "parent_id": pai["id"]})

    linhas = linhas_do_csv(
        client.get(f"/documentos/{documento['id']}/comentarios/folha",
                   headers=h_admin, params={"formato": "csv"}).content
    )
    assert len(linhas) == 3  # cabeçalho + 2 comentários
    coluna = linhas[0].index("Responde a")
    assert linhas[1][coluna] == ""
    assert linhas[2][coluna].startswith("item de ")


def test_folha_em_pdf(client, h_admin, documento):
    client.post(f"/documentos/{documento['id']}/comentarios", headers=h_admin,
                json={"texto": "Observação"})
    r = client.get(f"/documentos/{documento['id']}/comentarios/folha", headers=h_admin)
    assert r.content.startswith(b"%PDF")


def test_folha_exige_leitura_do_documento(client, db, documento):
    from conftest import auth, criar_usuario, token_de

    from indoc.permissions.models import UsuarioPerfil

    alheio = criar_usuario(db, "alheio2")
    db.query(UsuarioPerfil).filter(UsuarioPerfil.usuario_id == alheio.id).delete()
    db.commit()

    h = auth(token_de(client, "alheio2"))
    r = client.get(f"/documentos/{documento['id']}/comentarios/folha", headers=h)
    assert r.status_code == 403
