"""Módulo Pessoas (Irenio generalizado)."""
from datetime import date, timedelta

from atmos_util import CPF_VALIDO, CPF_VALIDO_2, usuario_com_perfis
from conftest import auth, token_de


def _pessoa(client, h, **dados):
    dados.setdefault("nome", "Maria da Silva")
    r = client.post("/pessoas", json=dados, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def test_cadastro_validacoes_e_busca(client, h_admin):
    p = _pessoa(client, h_admin, cpf=CPF_VALIDO, telefone="(11) 98888-7777", email="maria@x.com")
    assert p["cpf"] == "52998224725" and p["telefone"] == "11988887777"
    r = client.post("/pessoas", json={"nome": "Outra", "cpf": CPF_VALIDO}, headers=h_admin)
    assert r.status_code == 409
    assert client.post("/pessoas", json={"nome": "X Y", "cpf": "123.456.789-00"}, headers=h_admin).status_code == 422
    futuro = (date.today() + timedelta(days=3)).isoformat()
    assert client.post("/pessoas", json={"nome": "X Y", "data_nascimento": futuro}, headers=h_admin).status_code == 422
    _pessoa(client, h_admin, nome="João Pereira")
    lista = client.get("/pessoas", params={"busca": "maria"}, headers=h_admin).json()
    assert lista["total"] == 1 and lista["itens"][0]["id"] == p["id"]
    assert client.get("/pessoas", params={"busca": "98888"}, headers=h_admin).json()["total"] == 1
    assert client.get("/pessoas", params={"busca": "52998"}, headers=h_admin).json()["total"] == 1


def test_atualizar_desligar_e_excluir(client, h_admin):
    p = _pessoa(client, h_admin, cpf=CPF_VALIDO)
    r = client.put(f"/pessoas/{p['id']}", json={"situacao": "desligado"}, headers=h_admin)
    assert r.json()["data_saida"] == date.today().isoformat()
    assert client.delete(f"/pessoas/{p['id']}", headers=h_admin).status_code == 204
    assert client.get(f"/pessoas/{p['id']}", headers=h_admin).status_code == 404
    # CPF liberado para recadastro
    _pessoa(client, h_admin, nome="Maria Recadastrada", cpf=CPF_VALIDO)


def test_responsavel_sem_ciclo(client, h_admin):
    a = _pessoa(client, h_admin, nome="Gestor A")
    b = _pessoa(client, h_admin, nome="Liderado B", responsavel_id=a["id"])
    r = client.put(f"/pessoas/{a['id']}", json={"responsavel_id": b["id"]}, headers=h_admin)
    assert r.status_code == 400
    ficha = client.get(f"/pessoas/{a['id']}", headers=h_admin).json()
    assert ficha["acompanhados"] == [{"id": b["id"], "nome": "Liderado B"}]


def test_vinculo_cria_reverso(client, h_admin):
    pai = _pessoa(client, h_admin, nome="Pai Silva")
    filho = _pessoa(client, h_admin, nome="Filho Silva")
    r = client.post(f"/pessoas/{pai['id']}/vinculos", json={"relacionada_id": filho["id"], "tipo": "pai_mae"},
                    headers=h_admin)
    assert r.status_code == 201
    ficha = client.get(f"/pessoas/{filho['id']}", headers=h_admin).json()
    assert ficha["vinculos"][0]["tipo"] == "filho" and ficha["vinculos"][0]["relacionada_nome"] == "Pai Silva"
    client.delete(f"/pessoas/{pai['id']}/vinculos/{r.json()['id']}", headers=h_admin)
    assert client.get(f"/pessoas/{filho['id']}", headers=h_admin).json()["vinculos"] == []


def test_funcoes_e_marcos(client, h_admin):
    p = _pessoa(client, h_admin)
    client.post(f"/pessoas/{p['id']}/funcoes", json={"funcao": "Brigadista"}, headers=h_admin)
    client.post(f"/pessoas/{p['id']}/marcos", json={"marco": "Admissão", "data": "2024-01-10"}, headers=h_admin)
    ficha = client.get(f"/pessoas/{p['id']}", headers=h_admin).json()
    assert ficha["funcoes"][0]["funcao"] == "Brigadista"
    assert ficha["marcos"][0]["marco"] == "Admissão"


def _tipos(client, h):
    return {t["nome"]: t for t in client.get("/pessoas/tipos-documento", headers=h).json()}


def _categorias(client, h):
    return {c["nome"]: c for c in client.get("/pessoas/categorias", headers=h).json()}


def test_nada_nasce_obrigatorio_e_vinculos_de_empresa(client, h_admin):
    tipos = _tipos(client, h_admin)
    assert not any(t["obrigatorio"] for t in tipos.values())
    assert {"CLT", "Estagiário", "Consultor (PJ)"} <= set(_categorias(client, h_admin))
    p = _pessoa(client, h_admin)
    assert client.get(f"/pessoas/{p['id']}", headers=h_admin).json()["pendencias"] == []


def test_empresa_define_documentos_por_vinculo(client, h_admin):
    tipos, cats = _tipos(client, h_admin), _categorias(client, h_admin)
    clt, est = cats["CLT"]["id"], cats["Estagiário"]["id"]
    r = client.put(f"/pessoas/categorias/{clt}/documentos-exigidos", headers=h_admin,
                   json={"tipo_ids": [tipos["CTPS"]["id"], tipos["ASO"]["id"]]})
    assert r.status_code == 200 and set(r.json()["tipo_ids"]) == {tipos["CTPS"]["id"], tipos["ASO"]["id"]}
    client.put(f"/pessoas/categorias/{est}/documentos-exigidos", headers=h_admin,
               json={"tipo_ids": [tipos["Termo de compromisso de estágio"]["id"], tipos["ASO"]["id"]]})
    # o ASO vale para os dois vínculos; o CTPS só para CLT
    exig = client.get(f"/pessoas/categorias/{clt}/documentos-exigidos", headers=h_admin).json()["tipo_ids"]
    assert set(exig) == {tipos["CTPS"]["id"], tipos["ASO"]["id"]}
    a = _pessoa(client, h_admin, nome="Ana CLT", categoria_id=clt)
    b = _pessoa(client, h_admin, nome="Beto Estagiário", categoria_id=est)
    pa = {x["tipo"] for x in client.get(f"/pessoas/{a['id']}", headers=h_admin).json()["pendencias"]}
    pb = {x["tipo"] for x in client.get(f"/pessoas/{b['id']}", headers=h_admin).json()["pendencias"]}
    assert pa == {"CTPS", "ASO"} and pb == {"Termo de compromisso de estágio", "ASO"}
    # tirar o ASO do estagiário não mexe no CLT
    client.put(f"/pessoas/categorias/{est}/documentos-exigidos", headers=h_admin,
               json={"tipo_ids": [tipos["Termo de compromisso de estágio"]["id"]]})
    assert tipos["ASO"]["id"] in client.get(f"/pessoas/categorias/{clt}/documentos-exigidos",
                                            headers=h_admin).json()["tipo_ids"]


def test_exigencia_por_unidade_e_excecoes_na_ficha(client, h_admin):
    tipos = _tipos(client, h_admin)
    obra = client.post("/pessoas/unidades", json={"nome": "Obra Norte"}, headers=h_admin).json()
    nr35 = tipos["NR-35"]
    client.put(f"/pessoas/tipos-documento/{nr35['id']}", headers=h_admin, json={
        "nome": "NR-35", "validade_meses": 24, "obrigatorio": True, "unidades": [obra["id"]],
        "descricao": "Certificado de trabalho em altura"})
    p = _pessoa(client, h_admin, unidade_id=obra["id"])
    outra = _pessoa(client, h_admin, nome="Fora da Obra")
    assert [x["tipo"] for x in client.get(f"/pessoas/{p['id']}", headers=h_admin).json()["pendencias"]] == ["NR-35"]
    assert client.get(f"/pessoas/{outra['id']}", headers=h_admin).json()["pendencias"] == []
    # dispensa individual
    r = client.put(f"/pessoas/{p['id']}/requisitos/{nr35['id']}", json={"exigido": False, "observacao": "afastado"},
                   headers=h_admin)
    assert r.json()[0]["dispensado"] is True
    assert client.get(f"/pessoas/{p['id']}", headers=h_admin).json()["pendencias"] == []
    # exigência individual a mais
    cnh = tipos["CNH"]
    client.put(f"/pessoas/{outra['id']}/requisitos/{cnh['id']}", json={"exigido": True}, headers=h_admin)
    pend = client.get(f"/pessoas/{outra['id']}", headers=h_admin).json()["pendencias"]
    assert [x["tipo"] for x in pend] == ["CNH"]
    client.put(f"/pessoas/{outra['id']}/requisitos/{cnh['id']}", json={"exigido": None}, headers=h_admin)
    assert client.get(f"/pessoas/{outra['id']}", headers=h_admin).json()["pendencias"] == []


def test_validade_vencimentos_e_renovacao(client, h_admin):
    aso = _tipos(client, h_admin)["ASO"]
    p = _pessoa(client, h_admin)
    emitido = date.today() - timedelta(days=360)
    r = client.post(f"/pessoas/{p['id']}/documentos", headers=h_admin,
                    json={"tipo_id": aso["id"], "emitido_em": emitido.isoformat()})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["valido_ate"] == (emitido.replace(year=emitido.year + 1)).isoformat()
    assert d["situacao"] == "vencendo" and d["status"] == "aprovado"
    venc = client.get("/pessoas/vencimentos", headers=h_admin).json()
    assert [v["id"] for v in venc] == [d["id"]] and venc[0]["pessoa_nome"] == "Maria da Silva"
    novo = client.post(f"/pessoas/{p['id']}/documentos", headers=h_admin,
                       json={"tipo_id": aso["id"], "emitido_em": date.today().isoformat(),
                             "substitui_id": d["id"]}).json()
    assert novo["situacao"] == "valido"
    assert client.get("/pessoas/vencimentos", headers=h_admin).json() == []
    docs = {x["id"]: x for x in client.get(f"/pessoas/{p['id']}/documentos", headers=h_admin).json()}
    assert docs[d["id"]]["situacao"] == "substituido"


def _motivos(client, h):
    return {x["tipo"]: x["motivo"] for x in client.get("/pessoas/eu", headers=h).json()["pendencias"]}


def test_pessoa_envia_e_rh_analisa(client, db, h_admin):
    from atmos.pessoas.models import Pessoa
    from indoc.collab.models import Notification

    tipos, cats = _tipos(client, h_admin), _categorias(client, h_admin)
    client.put(f"/pessoas/categorias/{cats['CLT']['id']}/documentos-exigidos", headers=h_admin,
               json={"tipo_ids": [tipos["ASO"]["id"], tipos["CTPS"]["id"]]})
    p = _pessoa(client, h_admin, nome="Joana CLT", categoria_id=cats["CLT"]["id"], email="joana@x.com")
    client.post(f"/pessoas/{p['id']}/acesso", headers=h_admin,
                json={"username": "joana", "senha": "senha-forte-123"})
    h = auth(token_de(client, "joana"))
    eu = client.get("/pessoas/eu", headers=h).json()
    assert {x["tipo"] for x in eu["pendencias"]} == {"ASO", "CTPS"}
    # sem pessoas:ler ela não vê o cadastro: a lista traz só ela mesma
    assert [x["nome"] for x in client.get("/pessoas", headers=h).json()["itens"]] == ["Joana CLT"]

    r = client.post("/pessoas/eu/documentos", headers=h,
                    data={"tipo_id": tipos["ASO"]["id"], "emitido_em": date.today().isoformat()},
                    files={"arquivo": ("aso.pdf", b"%PDF-1.4 aso", "application/pdf")})
    assert r.status_code == 201, r.text
    enviado = r.json()
    assert enviado["status"] == "pendente" and enviado["situacao"] == "em_analise"
    assert _motivos(client, h)["ASO"] == "em_analise"
    # documento que não é exigido dela é recusado
    r = client.post("/pessoas/eu/documentos", headers=h, data={"tipo_id": tipos["CNH"]["id"]},
                    files={"arquivo": ("cnh.pdf", b"%PDF", "application/pdf")})
    assert r.status_code == 400
    # o RH foi avisado e vê na fila
    assert db.query(Notification).filter_by(tipo="pessoa_documento_enviado").count() >= 1
    fila = client.get("/pessoas/documentos-em-analise", headers=h_admin).json()
    assert [x["id"] for x in fila] == [enviado["id"]]
    assert client.get("/pessoas/resumo", headers=h_admin).json()["documentos_em_analise"] == 1

    # recusa exige motivo
    assert client.post(f"/pessoas/{p['id']}/documentos/{enviado['id']}/analise", headers=h_admin,
                       json={"aprovar": False}).status_code == 400
    r = client.post(f"/pessoas/{p['id']}/documentos/{enviado['id']}/analise", headers=h_admin,
                    json={"aprovar": False, "motivo": "Ilegível"})
    assert r.json()["situacao"] == "recusado"
    uid = db.query(Pessoa.usuario_id).filter_by(id=p["id"]).scalar()
    n = db.query(Notification).filter_by(usuario_id=uid, tipo="pessoa_documento_analisado").one()
    assert "Ilegível" in n.mensagem
    assert _motivos(client, h)["ASO"] == "recusado"

    # reenvio e aprovação: sai das pendências
    r = client.post("/pessoas/eu/documentos", headers=h,
                    data={"tipo_id": tipos["ASO"]["id"], "emitido_em": date.today().isoformat()},
                    files={"arquivo": ("aso2.pdf", b"%PDF-1.4 aso2", "application/pdf")})
    novo = r.json()
    r = client.post(f"/pessoas/{p['id']}/documentos/{novo['id']}/analise", headers=h_admin, json={"aprovar": True})
    assert r.json()["status"] == "aprovado" and r.json()["situacao"] == "valido"
    assert [x["tipo"] for x in client.get("/pessoas/eu", headers=h).json()["pendencias"]] == ["CTPS"]
    assert client.post(f"/pessoas/{p['id']}/documentos/{novo['id']}/analise", headers=h_admin,
                       json={"aprovar": True}).status_code == 409


def test_meus_documentos_sem_ficha(client, h_comum):
    assert client.get("/pessoas/eu", headers=h_comum).status_code == 404


def test_arquivo_e_foto(client, h_admin):
    p = _pessoa(client, h_admin)
    d = client.post(f"/pessoas/{p['id']}/documentos", headers=h_admin, json={"tipo": "CNH"}).json()
    r = client.post(f"/pessoas/{p['id']}/documentos/{d['id']}/arquivo", headers=h_admin,
                    files={"arquivo": ("cnh.pdf", b"%PDF-1.4 teste", "application/pdf")})
    assert r.status_code == 200, r.text
    arq = r.json()["arquivo_id"]
    r = client.get(f"/pessoas/{p['id']}/arquivos/{arq}", headers=h_admin)
    assert r.status_code == 200 and r.content == b"%PDF-1.4 teste"
    r = client.post(f"/pessoas/{p['id']}/documentos/{d['id']}/arquivo", headers=h_admin,
                    files={"arquivo": ("x.exe", b"MZ", "application/octet-stream")})
    assert r.status_code == 415
    r = client.put(f"/pessoas/{p['id']}/foto", headers=h_admin,
                   files={"arquivo": ("f.pdf", b"%PDF", "application/pdf")})
    assert r.status_code == 415
    r = client.put(f"/pessoas/{p['id']}/foto", headers=h_admin,
                   files={"arquivo": ("f.png", b"\x89PNG....", "image/png")})
    assert r.status_code == 200
    assert client.get(f"/pessoas/{p['id']}/foto", headers=h_admin).content == b"\x89PNG...."


def test_unidades_hierarquia_e_grupos(client, h_admin):
    lider = _pessoa(client, h_admin, nome="Líder Um")
    sede = client.post("/pessoas/unidades", json={"nome": "Sede", "responsavel_id": lider["id"]},
                       headers=h_admin).json()
    filial = client.post("/pessoas/unidades", json={"nome": "Filial", "unidade_pai_id": sede["id"]},
                         headers=h_admin).json()
    r = client.put(f"/pessoas/unidades/{sede['id']}", headers=h_admin,
                   json={"nome": "Sede", "unidade_pai_id": filial["id"]})
    assert r.status_code == 400
    _pessoa(client, h_admin, nome="Pessoa Filial", unidade_id=filial["id"])
    # filtro por unidade inclui as de baixo
    assert client.get("/pessoas", params={"unidade_id": sede["id"]}, headers=h_admin).json()["total"] == 1
    g = client.post("/pessoas/grupos", json={"nome": "Brigada"}, headers=h_admin).json()
    r = client.post(f"/pessoas/grupos/{g['id']}/membros", json={"pessoa_id": lider["id"], "funcao": "Chefe"},
                    headers=h_admin)
    assert r.status_code == 201
    assert client.get("/pessoas/grupos", headers=h_admin).json()[0]["total_membros"] == 1
    assert client.get("/pessoas", params={"grupo_id": g["id"]}, headers=h_admin).json()["total"] == 1


def test_escopo_do_lider(client, db, h_admin):
    """Quem não tem pessoas:ler mas lidera uma unidade vê só o recorte dela
    e faz a chamada dos encontros dela."""
    u, h_lider = usuario_com_perfis(client, db, "lider1")
    lider = _pessoa(client, h_admin, nome="Líder Célula")
    from atmos.pessoas.models import Pessoa
    db.query(Pessoa).filter_by(id=lider["id"]).update({"usuario_id": u.id})
    db.commit()
    cel = client.post("/pessoas/unidades", json={"nome": "Célula Norte", "responsavel_id": lider["id"]},
                      headers=h_admin).json()
    outra = client.post("/pessoas/unidades", json={"nome": "Célula Sul"}, headers=h_admin).json()
    membro = _pessoa(client, h_admin, nome="Membro Norte", unidade_id=cel["id"])
    estranho = _pessoa(client, h_admin, nome="Membro Sul", unidade_id=outra["id"])

    nomes = {i["nome"] for i in client.get("/pessoas", headers=h_lider).json()["itens"]}
    assert nomes == {"Líder Célula", "Membro Norte"}
    assert client.get(f"/pessoas/{estranho['id']}", headers=h_lider).status_code == 404
    assert client.put(f"/pessoas/{membro['id']}", json={"nome": "Hack"}, headers=h_lider).status_code == 403

    e = client.post("/pessoas/encontros", json={"titulo": "Reunião", "data": date.today().isoformat(),
                                                "unidade_id": cel["id"]}, headers=h_lider)
    assert e.status_code == 201, e.text
    sug = client.get(f"/pessoas/encontros/{e.json()['id']}/sugestao-chamada", headers=h_lider).json()
    assert [s["pessoa_nome"] for s in sug] == ["Membro Norte"]
    r = client.put(f"/pessoas/encontros/{e.json()['id']}/chamada", headers=h_lider, json={
        "presencas": [{"pessoa_id": membro["id"], "status": "presente"}],
        "visitantes": [{"nome": "Visitante Novo", "telefone": "11999990000"}]})
    assert r.status_code == 200, r.text
    assert r.json()["presentes"] == 1 and r.json()["visitantes"] == 1
    r = client.post("/pessoas/encontros", json={"titulo": "X", "data": date.today().isoformat(),
                                                "unidade_id": outra["id"]}, headers=h_lider)
    assert r.status_code == 403
    vis = r = client.get(f"/pessoas/encontros/{e.json()['id']}", headers=h_admin).json()["lista_visitantes"][0]
    r = client.post(f"/pessoas/encontros/visitantes/{vis['id']}/cadastrar", headers=h_admin)
    assert r.status_code == 201 and r.json()["nome"] == "Visitante Novo"
    ficha = client.get(f"/pessoas/{membro['id']}", headers=h_admin).json()
    assert ficha["presencas"]["presente"] == 1 and ficha["presencas"]["taxa"] == 100.0


def test_usuario_sem_vinculo_nao_ve_nada(client, h_comum):
    assert client.get("/pessoas", headers=h_comum).status_code == 403


def test_curso_concluido_gera_certificado_com_validade(client, h_admin):
    curso = client.post("/pessoas/cursos", json={"nome": "NR-35", "validade_meses": 24},
                        headers=h_admin).json()
    turma = client.post("/pessoas/turmas", json={"curso_id": curso["id"], "nome": "Turma 1"},
                        headers=h_admin).json()
    p = _pessoa(client, h_admin)
    m = client.post(f"/pessoas/turmas/{turma['id']}/matriculas", json={"pessoa_id": p["id"]},
                    headers=h_admin).json()
    assert client.post(f"/pessoas/turmas/{turma['id']}/matriculas", json={"pessoa_id": p["id"]},
                       headers=h_admin).status_code == 409
    r = client.put(f"/pessoas/matriculas/{m['id']}", headers=h_admin,
                   json={"situacao": "concluido", "concluido_em": "2025-03-10"})
    assert r.status_code == 200 and r.json()["documento_gerado_id"]
    docs = client.get(f"/pessoas/{p['id']}/documentos", headers=h_admin).json()
    assert docs[0]["tipo"] == "NR-35" and docs[0]["valido_ate"] == "2027-03-10"


def test_entrega_de_material(client, h_admin):
    mat = client.post("/pessoas/materiais", json={"nome": "Capacete", "codigo": "CA 12345"},
                      headers=h_admin).json()
    p = _pessoa(client, h_admin)
    e = client.post("/pessoas/entregas", headers=h_admin, json={
        "material_id": mat["id"], "pessoa_id": p["id"], "entregue_em": "2025-01-05"}).json()
    pend = client.get("/pessoas/entregas", params={"pendentes_devolucao": True}, headers=h_admin).json()
    assert len(pend) == 1 and pend[0]["material_nome"] == "Capacete"
    client.post(f"/pessoas/entregas/{e['id']}/devolucao", headers=h_admin)
    assert client.get("/pessoas/entregas", params={"pendentes_devolucao": True}, headers=h_admin).json() == []


def test_lancamentos_e_permissao_financeira(client, db, h_admin):
    p = _pessoa(client, h_admin)
    for tipo, valor, cat in (("entrada", "100.50", "Mensalidade"), ("entrada", "50", "Doação"),
                             ("saida", "30.25", "Material")):
        r = client.post("/pessoas/lancamentos", headers=h_admin, json={
            "tipo": tipo, "valor": valor, "categoria": cat, "data": "2025-02-01", "pessoa_id": p["id"]})
        assert r.status_code == 201, r.text
    res = client.get("/pessoas/lancamentos/resumo", headers=h_admin).json()
    assert res["entradas"] == "150.50" and res["saidas"] == "30.25" and res["saldo"] == "120.25"
    _, h_sec = usuario_com_perfis(client, db, "sec1", "secretaria_pessoas")
    assert client.get("/pessoas/lancamentos", headers=h_sec).status_code == 403
    assert client.get("/pessoas", headers=h_sec).status_code == 200


def test_comunicados(client, db, h_admin):
    client.post("/pessoas/comunicados", headers=h_admin, json={"titulo": "Rascunho", "conteudo": "a"})
    r = client.post("/pessoas/comunicados", headers=h_admin,
                    json={"titulo": "Festa", "conteudo": "Sexta", "status": "publicado"})
    assert r.json()["publicado_em"]
    _, h = usuario_com_perfis(client, db, "leitor", "consulta_pessoas")
    assert [c["titulo"] for c in client.get("/pessoas/comunicados", headers=h).json()] == ["Festa"]


def test_importar_csv_previa_e_aplicar(client, h_admin):
    csv = ("Nome;CPF;Telefone;Nascimento;Filial;Vínculo\n"
           f"Ana Souza;{CPF_VALIDO};11 91234-5678;10/05/1990;Centro;Funcionário\n"
           "Sem CPF Bom;123;;;Centro;\n"
           f"Bruno Lima;{CPF_VALIDO_2};;1985-01-02;Norte;Terceiro\n").encode()
    r = client.post("/pessoas/importar", headers=h_admin, data={"aplicar": "false"},
                    files={"arquivo": ("p.csv", csv, "text/csv")})
    assert r.status_code == 200, r.text
    assert r.json()["validas"] == 2 and r.json()["erros"][0]["linha"] == 3 and r.json()["criadas"] == 0
    r = client.post("/pessoas/importar", headers=h_admin, data={"aplicar": "true"},
                    files={"arquivo": ("p.csv", csv, "text/csv")})
    assert r.json()["criadas"] == 2
    ana = client.get("/pessoas", params={"busca": "Ana"}, headers=h_admin).json()["itens"][0]
    assert ana["unidade_nome"] == "Centro" and ana["categoria_nome"] == "Funcionário"
    assert {u["nome"] for u in client.get("/pessoas/unidades", headers=h_admin).json()} == {"Centro", "Norte"}
    exp = client.get("/pessoas/exportar.csv", headers=h_admin)
    assert exp.status_code == 200 and "Ana Souza" in exp.text


def test_conceder_acesso_cria_login_unico(client, h_admin):
    p = _pessoa(client, h_admin, email="maria@empresa.com")
    r = client.post(f"/pessoas/{p['id']}/acesso", headers=h_admin, json={
        "username": "maria", "senha": "senha-forte-123", "perfis": ["consulta_pessoas"]})
    assert r.status_code == 201, r.text
    assert r.json()["pessoa"]["usuario_id"] and r.json()["convite"] is None
    h = auth(token_de(client, "maria"))
    d = client.get("/plataforma", headers=h).json()
    assert d["usuario"]["permissoes"] == ["pessoas:ler"]
    assert client.get("/pessoas", headers=h).status_code == 200
    assert client.post(f"/pessoas/{p['id']}/acesso", headers=h_admin, json={
        "username": "maria2", "senha": "senha-forte-123"}).status_code == 409


def test_resumo_do_modulo(client, h_admin):
    hoje = date.today()
    _pessoa(client, h_admin, nome="Aniversariante", data_nascimento=hoje.replace(year=1990, day=1).isoformat())
    r = client.get("/pessoas/resumo", headers=h_admin).json()
    assert r["ativos"] == 1 and r["aniversariantes_mes"][0]["nome"] == "Aniversariante"


def test_ia_resumo_e_pergunta_sem_dados_sensiveis(client, h_admin):
    from test_atmos_atendimento import IAFalsa

    from indoc.ai import provedores

    p = _pessoa(client, h_admin, nome="Carlos Técnico", cpf=CPF_VALIDO, telefone="11977776666",
                email="carlos@x.com", endereco="Rua Secreta", cargo="Eletricista")
    client.post(f"/pessoas/{p['id']}/documentos", headers=h_admin,
                json={"tipo": "NR-10", "valido_ate": (date.today() + timedelta(days=5)).isoformat()})
    ia = IAFalsa(["Carlos é eletricista; NR-10 vence em breve.", "Há 1 pessoa ativa."])
    provedores.definir_provedor(ia)
    try:
        r = client.post(f"/pessoas/{p['id']}/ia/resumo", headers=h_admin)
        assert r.status_code == 200, r.text
        assert r.json()["resposta"].startswith("Carlos é eletricista")
        prompt = ia.chamadas[0]["mensagens"][0]["content"]
        assert "Cargo: Eletricista" in prompt and "NR-10" in prompt
        for sensivel in ("52998224725", "11977776666", "carlos@x.com", "Rua Secreta"):
            assert sensivel not in prompt
        r = client.post("/pessoas/ia/perguntar", json={"pergunta": "Quantas pessoas ativas?"}, headers=h_admin)
        assert r.status_code == 200 and "Pessoas cadastradas: 1" in ia.chamadas[1]["mensagens"][0]["content"]
    finally:
        provedores.definir_provedor(None)
    # sem provedor configurado: 503, não 500
    assert client.post(f"/pessoas/{p['id']}/ia/resumo", headers=h_admin).status_code == 503
