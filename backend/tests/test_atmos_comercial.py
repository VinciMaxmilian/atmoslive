"""Módulo Comercial: base da Receita, prospecção, carteira, rotas, vendas, comissões, despesas."""
import io
import zipfile
from datetime import date

import pytest

from atmos.comercial import geo, receita
from atmos.comercial.models import Estabelecimento, Municipio
from atmos_util import usuario_com_perfis
from indoc.ai import provedores


def _zip(pasta, nome, linhas):
    buf = io.StringIO()
    for lin in linhas:
        buf.write(";".join(f'"{c}"' for c in lin) + "\n")
    with zipfile.ZipFile(pasta / nome, "w") as z:
        z.writestr(nome.replace(".zip", ".CSV"), buf.getvalue().encode("latin-1"))


def _estab(basico, ordem, fantasia, situacao, cnae, logradouro, numero, bairro, cep, uf, municipio, tel="", email=""):
    return [basico, ordem, "01", "1", fantasia, situacao, "20200101", "00", "", "", "20150310", cnae, "",
            "RUA", logradouro, numero, "", bairro, cep, uf, municipio, tel[:2], tel[2:], "", "", "", "", email, "", ""]


@pytest.fixture
def pasta_receita(tmp_path):
    _zip(tmp_path, "Cnaes.zip", [["4711302", "Comércio varejista de mercadorias em geral - supermercados"],
                                 ["4771701", "Comércio varejista de produtos farmacêuticos"],
                                 ["5611201", "Restaurantes e similares"]])
    _zip(tmp_path, "Municipios.zip", [["6291", "CAMPINAS"], ["7107", "SAO PAULO"], ["5869", "RIO DE JANEIRO"]])
    _zip(tmp_path, "Estabelecimentos1.zip", [
        _estab("11111111", "0001", "MERCADO BOM PRECO", "02", "4711302", "DAS FLORES", "10", "CENTRO", "13010001", "SP", "6291", "1932221111", "contato@bompreco.com"),
        _estab("22222222", "0001", "SUPER BARATO", "02", "4711302", "ANDRADE NEVES", "200", "CAMBUI", "13025001", "SP", "6291"),
        _estab("33333333", "0001", "FARMACIA SAUDE", "02", "4771701", "BARAO", "5", "CENTRO", "13010002", "SP", "6291", "1933334444"),
        _estab("44444444", "0001", "MERCADO FECHADO", "08", "4711302", "VELHA", "1", "CENTRO", "13010003", "SP", "6291"),
        _estab("55555555", "0001", "MERCADO PAULISTA", "02", "4711302", "PAULISTA", "1000", "BELA VISTA", "01310100", "SP", "7107"),
        _estab("66666666", "0001", "MERCADO CARIOCA", "02", "4711302", "ATLANTICA", "1", "COPACABANA", "22021001", "RJ", "5869"),
    ])
    _zip(tmp_path, "Empresas1.zip", [["11111111", "BOM PRECO COMERCIO DE ALIMENTOS LTDA", "2062", "49", "1000,00", "03", ""],
                                     ["22222222", "SUPER BARATO SUPERMERCADOS LTDA", "2062", "49", "500,00", "01", ""]])
    return tmp_path


COORDS = {"DAS FLORES": (-22.905, -47.060), "ANDRADE NEVES": (-22.895, -47.055), "BARAO": (-22.910, -47.062),
          "PAULISTA": (-23.561, -46.656), "BASE": (-22.900, -47.070)}


@pytest.fixture(autouse=True)
def geocodificador_falso():
    def achar(e):
        texto = (e.get("logradouro") or "").upper()
        for chave, coord in COORDS.items():
            if chave in texto:
                return coord
        return None
    geo.definir_geocodificador(achar)
    yield
    geo.definir_geocodificador(None)


@pytest.fixture
def base(db, pasta_receita):
    imp = receita.importar_pasta(db, pasta_receita, ufs={"SP"}, competencia="2026-11")
    assert imp.status == "concluida", imp.erro
    return imp


@pytest.fixture
def rep(client, db, h_admin):
    u, h = usuario_com_perfis(client, db, "vendedor1", "representante")
    r = client.post("/comercial/representantes", headers=h_admin, json={
        "usuario_id": u.id, "nome": "Vendedor Um", "percentual_comissao": "5", "custo_km": "0.80",
        "base_endereco": "Rua BASE, 1"}).json()
    return r, h


def test_importa_so_a_regiao_e_ativas(db, base):
    assert {e.cnpj[:8] for e in db.query(Estabelecimento).all()} == {"11111111", "22222222", "33333333", "55555555"}
    e = db.get(Estabelecimento, "11111111000101")
    assert e.razao_social == "BOM PRECO COMERCIO DE ALIMENTOS LTDA" and e.telefone1 == "1932221111"
    assert e.email == "contato@bompreco.com" and e.data_inicio == date(2015, 3, 10)
    assert db.get(Municipio, "6291").uf == "SP"
    assert base.gravados == 4 and base.lidos == 6


def test_reimportar_atualiza_sem_duplicar(db, base, pasta_receita):
    receita.importar_pasta(db, pasta_receita, ufs={"SP"})
    assert db.query(Estabelecimento).count() == 4


def test_prospeccao_por_cidade_e_cnae(client, h_admin, base, rep):
    _, h = rep
    r = client.get("/comercial/prospeccao", headers=h, params={"uf": "SP", "municipio": "6291", "cnaes": "4711-3/02"})
    assert r.status_code == 200, r.text
    nomes = [i["nome"] for i in r.json()["itens"]]
    assert sorted(nomes) == ["MERCADO BOM PRECO", "SUPER BARATO"]
    assert r.json()["itens"][0]["municipio"] == "CAMPINAS"
    assert "supermercados" in r.json()["itens"][0]["cnae_descricao"]
    com_tel = client.get("/comercial/prospeccao", headers=h, params={"uf": "SP", "cnaes": "4711302", "com_telefone": True}).json()
    assert [i["nome"] for i in com_tel["itens"]] == ["MERCADO BOM PRECO"]
    cnaes = client.get("/comercial/cnaes", headers=h, params={"busca": "farmac"}).json()
    assert cnaes[0]["codigo"] == "4771701"
    assert client.get("/comercial/municipios", headers=h, params={"uf": "SP", "busca": "camp"}).json()[0]["nome"] == "CAMPINAS"


def test_carteira_e_lgpd(client, h_admin, base, rep):
    r_rep, h = rep
    r = client.post("/comercial/prospeccao/adicionar", headers=h, json={"cnpjs": ["11111111000101", "22222222000101"]})
    assert r.json() == {"adicionados": 2, "ja_na_carteira": 0}
    assert client.post("/comercial/prospeccao/adicionar", headers=h, json={"cnpjs": ["11111111000101"]}).json()["ja_na_carteira"] == 1
    clientes = client.get("/comercial/clientes", headers=h).json()["itens"]
    bom = next(c for c in clientes if c["cnpj"] == "11111111000101")
    assert bom["cidade"] == "CAMPINAS" and bom["telefone"] == "1932221111" and bom["origem"] == "receita"
    lista = client.get("/comercial/prospeccao", headers=h, params={"uf": "SP", "cnaes": "4711302"}).json()["itens"]
    assert next(i for i in lista if i["cnpj"] == "11111111000101")["na_carteira"] is True
    # pediu para não ser contatado: sai da prospecção de todo mundo e não entra em rota
    client.put(f"/comercial/clientes/{bom['id']}", headers=h, json={**{k: bom[k] for k in (
        "nome", "cnpj", "status", "logradouro", "numero", "bairro", "cidade", "uf", "cep", "telefone")}, "nao_contatar": True})
    lista = client.get("/comercial/prospeccao", headers=h_admin, params={"uf": "SP", "cnaes": "4711302"}).json()["itens"]
    assert "11111111000101" not in [i["cnpj"] for i in lista]
    r = client.post("/comercial/rotas", headers=h, json={"nome": "X", "data": "2026-12-10", "cliente_ids": [bom["id"]]})
    assert r.status_code == 400


def test_representante_so_ve_o_proprio(client, db, h_admin, base, rep):
    _, h1 = rep
    u2, h2 = usuario_com_perfis(client, db, "vendedor2", "representante")
    client.post("/comercial/representantes", headers=h_admin, json={"usuario_id": u2.id, "nome": "Vendedor Dois"})
    client.post("/comercial/clientes", headers=h1, json={"nome": "Cliente do Um", "logradouro": "Rua DAS FLORES", "cidade": "Campinas", "uf": "SP"})
    assert client.get("/comercial/clientes", headers=h2).json()["total"] == 0
    assert client.get("/comercial/clientes", headers=h_admin).json()["total"] == 1   # gestor vê todos
    _, h_nada = usuario_com_perfis(client, db, "semacesso")
    assert client.get("/comercial/clientes", headers=h_nada).status_code == 403
    assert client.post("/comercial/representantes", headers=h1, json={"usuario_id": u2.id, "nome": "x y"}).status_code == 403


def test_rota_otimizada_visitas_e_navegacao(client, base, rep):
    _, h = rep
    client.post("/comercial/prospeccao/adicionar", headers=h, json={"cnpjs": ["11111111000101", "22222222000101", "33333333000101"]})
    ids = [c["id"] for c in client.get("/comercial/clientes", headers=h).json()["itens"]]
    r = client.post("/comercial/rotas", headers=h, json={"nome": "Centro de Campinas", "data": date.today().isoformat(), "cliente_ids": ids})
    assert r.status_code == 201, r.text
    rota = r.json()
    assert rota["origem_lat"] == COORDS["BASE"][0]          # saiu da base do representante
    assert rota["distancia_km"] > 0 and rota["metodo_distancia"] == "linha_reta"
    assert rota["sem_localizacao"] == []
    assert len(rota["paradas"]) == 3 and [p["ordem"] for p in rota["paradas"]] == [1, 2, 3]
    assert rota["link_navegacao"].startswith("https://www.google.com/maps/dir/?api=1")
    p1 = rota["paradas"][0]
    r = client.put(f"/comercial/rotas/{rota['id']}/paradas/{p1['id']}", headers=h, json={"status": "visitado", "observacao": "Falar com o comprador"})
    assert r.json()["status"] == "em_andamento"
    assert r.json()["paradas"][0]["cliente"]["status"] == "contatado"
    for p in rota["paradas"][1:]:
        r = client.put(f"/comercial/rotas/{rota['id']}/paradas/{p['id']}", headers=h, json={"status": "nao_atendido"})
    assert r.json()["status"] == "concluida"
    assert client.delete(f"/comercial/rotas/{rota['id']}", headers=h).status_code == 409


def test_otimizacao_resolve_ordem_obvia():
    pontos = [(0, 0), (0, 3), (0, 1), (0, 2)]
    d, _ = geo.matriz_distancias(pontos)
    assert geo.otimizar(d, volta=False) == [0, 2, 3, 1]


def test_vendas_comissao_despesas_e_relatorio(client, h_admin, base, rep):
    r_rep, h = rep
    cli = client.post("/comercial/clientes", headers=h, json={"nome": "Mercado Novo", "logradouro": "Rua DAS FLORES", "cidade": "Campinas", "uf": "SP"}).json()
    hoje = date.today().isoformat()
    v = client.post("/comercial/vendas", headers=h, json={"data": hoje, "valor": "1000.00", "cliente_id": cli["id"],
                                                         "comissao_percentual": "50"}).json()
    assert v["comissao_percentual"] == "5.00" and v["comissao_valor"] == "50.00"   # representante não altera o %
    assert client.get("/comercial/clientes", headers=h).json()["itens"][0]["status"] == "cliente"
    v2 = client.post("/comercial/vendas", headers=h_admin, json={"data": hoje, "valor": "200", "representante_id": r_rep["id"],
                                                                 "comissao_percentual": "10"}).json()
    assert v2["comissao_valor"] == "20.00"
    client.post("/comercial/despesas", headers=h, json={"data": hoje, "tipo": "combustivel", "valor": "30.00", "km": 40})
    client.post("/comercial/despesas", headers=h, json={"data": hoje, "tipo": "alimentacao", "valor": "25.50"})
    assert client.put(f"/comercial/vendas/{v['id']}/comissao", headers=h, json={"paga": True}).status_code == 403
    assert client.put(f"/comercial/vendas/{v['id']}/comissao", headers=h_admin, json={"paga": True}).json()["comissao_status"] == "paga"
    assert client.delete(f"/comercial/vendas/{v['id']}", headers=h).status_code == 409
    rel = client.get("/comercial/relatorio", headers=h, params={"de": hoje, "ate": hoje}).json()
    linha = rel["representantes"][0]
    assert linha["vendas_qtd"] == 2 and linha["vendas_valor"] == "1200.00" and linha["comissao"] == "70.00"
    assert linha["comissao_paga"] == "50.00" and linha["comissao_pendente"] == "20.00"
    assert linha["despesas"] == "55.50" and linha["resultado"] == "14.50"
    assert linha["despesas_por_tipo"] == {"alimentacao": "25.50", "combustivel": "30.00"}
    assert client.get("/comercial/resumo", headers=h).json()["vendas_mes"] == "1200.00"


def test_plano_comercial_isolado_e_premium(client, h_admin, base):
    client.put("/plataforma/plano", json={"plano": "comercial"}, headers=h_admin)
    assert client.get("/comercial/clientes", headers=h_admin).status_code == 200
    assert client.get("/pessoas", headers=h_admin).status_code == 402
    assert client.get("/hierarquia/ambientes", headers=h_admin).status_code == 402
    assert client.post("/comercial/ia/sugerir-cnaes", json={"descricao": "produtos de limpeza"}, headers=h_admin).status_code == 402
    assert "comercial" in client.get("/painel", headers=h_admin).json()["cartoes"]
    client.put("/plataforma/plano", json={"plano": "completo"}, headers=h_admin)
    assert client.get("/comercial/clientes", headers=h_admin).status_code == 402


class IAFalsa(provedores.ProvedorLLM):
    nome, modelo = "falsa", "teste"

    def __init__(self, texto):
        self.texto, self.chamadas = texto, []

    def gerar(self, sistema, mensagens, max_tokens=None):
        self.chamadas.append(mensagens[0]["content"])
        return provedores.Resposta(texto=self.texto, provedor=self.nome, modelo=self.modelo)


def test_ia_sugere_so_cnaes_reais(client, h_admin, base):
    ia = IAFalsa('Aqui: {"cnaes": [{"codigo": "4711-3/02", "motivo": "supermercados compram limpeza"}, '
                 '{"codigo": "9999999", "motivo": "inventado"}]}')
    provedores.definir_provedor(ia)
    try:
        r = client.post("/comercial/ia/sugerir-cnaes", json={"descricao": "produtos de limpeza para supermercados"}, headers=h_admin)
        assert r.status_code == 200, r.text
        assert [c["codigo"] for c in r.json()["cnaes"]] == ["4711302"]
        assert "4711302" in ia.chamadas[0]          # a lista de códigos reais foi ao prompt
        ia.texto = "Bom resultado; reduzir custo com combustível."
        hoje = date.today().isoformat()
        assert client.post("/comercial/ia/analise", json={"de": hoje, "ate": hoje}, headers=h_admin).json()["resposta"].startswith("Bom")
    finally:
        provedores.definir_provedor(None)
