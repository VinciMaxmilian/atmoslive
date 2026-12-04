"""Portais de fornecedor e cliente (FASES 26 e 27).

O que estes testes guardam é uma frase do plano: "nunca deve conseguir navegar
para recursos fora do seu escopo". "Nunca" é uma afirmação forte, então os
casos abaixo não se contentam em verificar o caminho feliz — tentam furar o
confinamento por perfil global, por `role='admin'`, por concessão explícita de
ACL e por acesso direto ao id, que são as quatro formas de escapar que a
configuração permitiria se a regra fosse configurável.
"""
import pytest

from tests.conftest import auth, criar_usuario, enviar_documento, token_de

# ────────────────────────── montagem ──────────────────────────

@pytest.fixture
def dois_projetos(client, h_admin):
    """Dois projetos no mesmo ambiente, em áreas diferentes.

    Áreas diferentes para que a poda da árvore seja testável: o externo não
    pode nem ver que a outra área existe.
    """
    amb = client.post("/hierarquia/ambientes", json={"nome": "Eng"},
                      headers=h_admin).json()
    area_a = client.post("/hierarquia/areas",
                         json={"nome": "Civil", "ambiente_id": amb["id"]},
                         headers=h_admin).json()
    area_b = client.post("/hierarquia/areas",
                         json={"nome": "Elétrica", "ambiente_id": amb["id"]},
                         headers=h_admin).json()
    proj_a = client.post("/hierarquia/projetos",
                         json={"nome": "Ponte", "area_id": area_a["id"]},
                         headers=h_admin).json()
    proj_b = client.post("/hierarquia/projetos",
                         json={"nome": "Subestação", "area_id": area_b["id"]},
                         headers=h_admin).json()
    tipo = client.post("/hierarquia/tipos-documento", json={"nome": "Memorial"},
                       headers=h_admin).json()
    return {
        "ambiente_id": amb["id"],
        "area_a": area_a["id"], "area_b": area_b["id"],
        "projeto_a": proj_a["id"], "projeto_b": proj_b["id"],
        "tipo_documento_id": tipo["id"],
    }


def _hier(dois_projetos, qual="a"):
    return {
        "ambiente_id": dois_projetos["ambiente_id"],
        "area_id": dois_projetos[f"area_{qual}"],
        "projeto_id": dois_projetos[f"projeto_{qual}"],
        "tipo_documento_id": dois_projetos["tipo_documento_id"],
    }


def criar_org(client, h_admin, nome="Construtora X", tipo="fornecedor"):
    r = client.post("/portal/organizacoes", headers=h_admin,
                    json={"nome": nome, "tipo": tipo})
    assert r.status_code == 201, r.text
    return r.json()


def liberar(client, h_admin, org_id, projeto_id, perfil_id=None, ativo=True):
    r = client.post(f"/portal/organizacoes/{org_id}/acessos", headers=h_admin,
                    json={"projeto_id": projeto_id, "perfil_id": perfil_id,
                          "ativo": ativo})
    assert r.status_code == 201, r.text
    return r.json()


def criar_externo(client, h_admin, org_id, username="fornec1",
                  senha="senha-forte-123"):
    r = client.post(f"/portal/organizacoes/{org_id}/usuarios", headers=h_admin,
                    json={"username": username, "email": f"{username}@fora.com",
                          "password": senha})
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def fornecedor(client, h_admin, dois_projetos):
    """Fornecedor com acesso apenas ao projeto A."""
    org = criar_org(client, h_admin)
    liberar(client, h_admin, org["id"], dois_projetos["projeto_a"])
    criar_externo(client, h_admin, org["id"])
    return {"org": org, "headers": auth(token_de(client, "fornec1"))}


def perfil_id_por_nome(client, h_admin, nome):
    perfis = client.get("/permissoes/perfis", headers=h_admin).json()
    return next(p["id"] for p in perfis if p["nome"] == nome)


# ────────────────────────── administração ──────────────────────────

def test_admin_cria_organizacao_e_libera_projeto(client, h_admin, dois_projetos):
    org = criar_org(client, h_admin)
    assert org["tipo"] == "fornecedor"

    acesso = liberar(client, h_admin, org["id"], dois_projetos["projeto_a"])
    assert acesso["projeto_nome"] == "Ponte"

    lista = client.get("/portal/organizacoes", headers=h_admin).json()
    assert lista[0]["total_projetos"] == 1


def test_tipo_de_organizacao_invalido_e_rejeitado(client, h_admin):
    r = client.post("/portal/organizacoes", headers=h_admin,
                    json={"nome": "Alguém", "tipo": "parceiro"})
    assert r.status_code == 422


def test_nome_de_organizacao_e_unico(client, h_admin):
    criar_org(client, h_admin)
    r = client.post("/portal/organizacoes", headers=h_admin,
                    json={"nome": "Construtora X", "tipo": "cliente"})
    assert r.status_code == 400


def test_liberar_o_mesmo_projeto_duas_vezes_atualiza_em_vez_de_duplicar(
    client, h_admin, dois_projetos
):
    """Reabrir um contrato encerrado não pode esbarrar na UNIQUE."""
    org = criar_org(client, h_admin)
    primeiro = liberar(client, h_admin, org["id"], dois_projetos["projeto_a"])
    consulta = perfil_id_por_nome(client, h_admin, "consulta")
    segundo = liberar(client, h_admin, org["id"], dois_projetos["projeto_a"],
                      perfil_id=consulta)

    assert primeiro["id"] == segundo["id"]
    assert segundo["perfil_nome"] == "consulta"
    assert len(client.get(f"/portal/organizacoes/{org['id']}/acessos",
                          headers=h_admin).json()) == 1


def test_revogar_desativa_e_preserva_o_registro(client, h_admin, dois_projetos):
    org = criar_org(client, h_admin)
    acesso = liberar(client, h_admin, org["id"], dois_projetos["projeto_a"])

    r = client.delete(f"/portal/organizacoes/{org['id']}/acessos/{acesso['id']}",
                      headers=h_admin)
    assert r.status_code == 200

    acessos = client.get(f"/portal/organizacoes/{org['id']}/acessos",
                         headers=h_admin).json()
    # A linha continua lá: saber que houve acesso é informação de auditoria.
    assert len(acessos) == 1
    assert acessos[0]["ativo"] is False


def test_organizacao_com_usuarios_nao_e_excluida(client, h_admin, dois_projetos):
    org = criar_org(client, h_admin)
    criar_externo(client, h_admin, org["id"])
    r = client.delete(f"/portal/organizacoes/{org['id']}", headers=h_admin)
    assert r.status_code == 400
    assert "Desative" in r.json()["detail"]


def test_organizacao_sem_usuarios_e_excluida(client, h_admin):
    org = criar_org(client, h_admin)
    assert client.delete(f"/portal/organizacoes/{org['id']}",
                         headers=h_admin).status_code == 200
    assert client.get("/portal/organizacoes", headers=h_admin).json() == []


def test_desvincular_usuario_tambem_o_desativa(client, h_admin, dois_projetos):
    """Soltar só o vínculo transformaria um externo em interno sem confinamento."""
    org = criar_org(client, h_admin)
    externo = criar_externo(client, h_admin, org["id"])

    r = client.delete(f"/portal/organizacoes/{org['id']}/usuarios/{externo['id']}",
                      headers=h_admin)
    assert r.status_code == 200

    usuarios = client.get("/usuarios", headers=h_admin).json()
    alvo = next(u for u in usuarios if u["id"] == externo["id"])
    assert alvo["is_active"] is False


def test_usuario_comum_nao_administra_o_portal(client, h_comum):
    assert client.get("/portal/organizacoes", headers=h_comum).status_code == 403
    assert client.post("/portal/organizacoes", headers=h_comum,
                       json={"nome": "X", "tipo": "cliente"}).status_code == 403


# ────────────────────────── confinamento ──────────────────────────

def test_externo_so_lista_documentos_do_projeto_liberado(
    client, h_admin, h_comum, dois_projetos, fluxo_inicial, fornecedor
):
    enviar_documento(client, h_comum, _hier(dois_projetos, "a"), nome="Do fornecedor")
    enviar_documento(client, h_comum, _hier(dois_projetos, "b"), nome="De outro cliente")

    itens = client.get("/documentos", headers=fornecedor["headers"]).json()["itens"]
    assert [d["nome"] for d in itens] == ["Do fornecedor"]


def test_externo_recebe_403_no_documento_fora_do_escopo(
    client, h_comum, dois_projetos, fluxo_inicial, fornecedor
):
    alheio = enviar_documento(client, h_comum, _hier(dois_projetos, "b"))
    r = client.get(f"/documentos/{alheio['id']}", headers=fornecedor["headers"])
    assert r.status_code == 403


def test_perfil_global_nao_tira_o_externo_do_confinamento(
    client, h_admin, h_comum, db, dois_projetos, fluxo_inicial, fornecedor
):
    """Um administrador distraído atribui o perfil `administrador` globalmente.

    Não pode adiantar: o confinamento não é permissão, então não há permissão
    capaz de desfazê-lo.
    """
    alheio = enviar_documento(client, h_comum, _hier(dois_projetos, "b"))
    externo = next(u for u in client.get("/usuarios", headers=h_admin).json()
                   if u["username"] == "fornec1")
    administrador = perfil_id_por_nome(client, h_admin, "administrador")

    r = client.post(f"/permissoes/usuarios/{externo['id']}/perfis", headers=h_admin,
                    json={"perfil_id": administrador})
    assert r.status_code == 201, r.text

    assert client.get(f"/documentos/{alheio['id']}",
                      headers=fornecedor["headers"]).status_code == 403
    itens = client.get("/documentos", headers=fornecedor["headers"]).json()["itens"]
    assert all(d["id"] != alheio["id"] for d in itens)


def test_role_admin_gravado_no_banco_nao_libera_o_externo(
    client, h_admin, h_comum, db, dois_projetos, fluxo_inicial, fornecedor
):
    """A válvula de segurança do ADMIN_ROLES não vale para quem é externo."""
    import models

    alheio = enviar_documento(client, h_comum, _hier(dois_projetos, "b"))
    usuario = db.query(models.User).filter(models.User.username == "fornec1").first()
    usuario.role = "admin"
    db.commit()

    assert client.get(f"/documentos/{alheio['id']}",
                      headers=fornecedor["headers"]).status_code == 403
    # E continua sem alcançar a administração.
    assert client.get("/portal/organizacoes",
                      headers=fornecedor["headers"]).status_code == 403


def test_acl_explicita_fora_do_escopo_nao_vaza(
    client, h_admin, h_comum, dois_projetos, fluxo_inicial, fornecedor
):
    """Concessão pontual num documento de outro projeto continua invisível.

    É a exceção tentando furar o confinamento — e a listagem é o caminho por
    onde ela passaria despercebida.
    """
    alheio = enviar_documento(client, h_comum, _hier(dois_projetos, "b"))
    externo = next(u for u in client.get("/usuarios", headers=h_admin).json()
                   if u["username"] == "fornec1")

    r = client.post("/permissoes/acl", headers=h_admin, json={
        "subject_type": "usuario", "subject_id": externo["id"],
        "resource_type": "documento", "resource_id": alheio["id"],
        "permission": "read", "allow": True,
    })
    assert r.status_code == 201, r.text

    assert client.get(f"/documentos/{alheio['id']}",
                      headers=fornecedor["headers"]).status_code == 403
    itens = client.get("/documentos", headers=fornecedor["headers"]).json()["itens"]
    assert itens == []


def test_arvore_da_hierarquia_e_podada_para_o_externo(client, fornecedor):
    arvore = client.get("/hierarquia", headers=fornecedor["headers"]).json()
    assert len(arvore) == 1
    areas = arvore[0]["areas"]
    assert [a["nome"] for a in areas] == ["Civil"]
    assert [p["nome"] for p in areas[0]["projetos"]] == ["Ponte"]


def test_listagens_de_hierarquia_respeitam_o_escopo(client, fornecedor):
    areas = client.get("/hierarquia/areas", headers=fornecedor["headers"]).json()
    projetos = client.get("/hierarquia/projetos", headers=fornecedor["headers"]).json()
    assert [a["nome"] for a in areas] == ["Civil"]
    assert [p["nome"] for p in projetos] == ["Ponte"]


def test_interno_continua_vendo_a_hierarquia_inteira(client, h_comum, dois_projetos):
    """A poda não pode ter apertado o acesso de quem já usava o sistema."""
    arvore = client.get("/hierarquia", headers=h_comum).json()
    projetos = [p["nome"] for amb in arvore for a in amb["areas"] for p in a["projetos"]]
    assert sorted(projetos) == ["Ponte", "Subestação"]


def test_revogar_o_acesso_corta_na_requisicao_seguinte(
    client, h_admin, h_comum, dois_projetos, fluxo_inicial, fornecedor
):
    doc = enviar_documento(client, h_comum, _hier(dois_projetos, "a"))
    assert client.get(f"/documentos/{doc['id']}",
                      headers=fornecedor["headers"]).status_code == 200

    acessos = client.get(f"/portal/organizacoes/{fornecedor['org']['id']}/acessos",
                         headers=h_admin).json()
    client.delete(
        f"/portal/organizacoes/{fornecedor['org']['id']}/acessos/{acessos[0]['id']}",
        headers=h_admin,
    )

    assert client.get(f"/documentos/{doc['id']}",
                      headers=fornecedor["headers"]).status_code == 403


def test_desativar_a_organizacao_corta_todos_de_uma_vez(
    client, h_admin, h_comum, dois_projetos, fluxo_inicial, fornecedor
):
    doc = enviar_documento(client, h_comum, _hier(dois_projetos, "a"))
    client.put(f"/portal/organizacoes/{fornecedor['org']['id']}", headers=h_admin,
               json={"ativo": False})
    assert client.get(f"/documentos/{doc['id']}",
                      headers=fornecedor["headers"]).status_code == 403


def test_externo_sem_acesso_algum_nao_ve_nada(
    client, h_admin, h_comum, dois_projetos, fluxo_inicial
):
    """Escopo vazio é escopo vazio — não "sem filtro"."""
    org = criar_org(client, h_admin, nome="Sem contrato", tipo="cliente")
    criar_externo(client, h_admin, org["id"], username="cli0")
    h = auth(token_de(client, "cli0"))

    enviar_documento(client, h_comum, _hier(dois_projetos, "a"))
    assert client.get("/documentos", headers=h).json()["itens"] == []
    assert client.get("/hierarquia", headers=h).json() == []
    assert client.get("/hierarquia/projetos", headers=h).json() == []


# ────────────────────────── o que ele pode fazer lá dentro ──────────────

def test_permissoes_sao_configuraveis_por_projeto(client, h_admin, dois_projetos):
    """FASE 27: consulta num contrato, aprovação noutro."""
    org = criar_org(client, h_admin, nome="Cliente Y", tipo="cliente")
    liberar(client, h_admin, org["id"], dois_projetos["projeto_a"],
            perfil_id=perfil_id_por_nome(client, h_admin, "consulta"))
    liberar(client, h_admin, org["id"], dois_projetos["projeto_b"],
            perfil_id=perfil_id_por_nome(client, h_admin, "aprovador"))
    criar_externo(client, h_admin, org["id"], username="cli1")

    me = client.get("/portal/me", headers=auth(token_de(client, "cli1"))).json()
    por_projeto = {p["nome"]: set(p["permissoes"]) for p in me["projetos"]}

    assert por_projeto["Ponte"] == {"read"}
    assert "approve" in por_projeto["Subestação"]
    assert "approve" not in por_projeto["Ponte"]


def test_perfil_padrao_do_tipo_quando_o_acesso_nao_escolhe(client, h_admin, fornecedor):
    """Sem perfil configurado, vale o perfil semente do tipo da organização."""
    me = client.get("/portal/me", headers=fornecedor["headers"]).json()
    permissoes = set(me["projetos"][0]["permissoes"])
    # PERFIL_FORNECEDOR: envia documento e revisão, comenta, baixa.
    assert {"read", "upload", "revise", "comment", "download"} <= permissoes
    assert "approve" not in permissoes


def test_fornecedor_envia_documento_no_projeto_liberado(
    client, dois_projetos, fluxo_inicial, fornecedor
):
    doc = enviar_documento(client, fornecedor["headers"], _hier(dois_projetos, "a"),
                           nome="Proposta técnica")
    assert doc["nome"] == "Proposta técnica"


def test_fornecedor_nao_envia_documento_fora_do_escopo(
    client, dois_projetos, fluxo_inicial, fornecedor
):
    r = client.post("/documentos/upload", headers=fornecedor["headers"],
                    data={**_hier(dois_projetos, "b"), "nome": "Tentativa"},
                    files=[("arquivos", ("p.pdf", b"x", "application/pdf"))])
    assert r.status_code == 403


def test_me_do_usuario_interno_responde_sem_organizacao(client, h_comum):
    """A UI tem um caminho só; quem é interno recebe `externo: false`."""
    me = client.get("/portal/me", headers=h_comum).json()
    assert me["externo"] is False
    assert me["organizacao"] is None


def test_me_descreve_a_organizacao_e_o_escopo(client, fornecedor):
    me = client.get("/portal/me", headers=fornecedor["headers"]).json()
    assert me["externo"] is True
    assert me["organizacao"]["nome"] == "Construtora X"
    assert [p["nome"] for p in me["projetos"]] == ["Ponte"]
    assert me["projetos"][0]["ambiente"] == "Eng"


def test_resumo_conta_apenas_o_escopo(
    client, h_comum, dois_projetos, fluxo_inicial, fornecedor
):
    enviar_documento(client, h_comum, _hier(dois_projetos, "a"))
    enviar_documento(client, h_comum, _hier(dois_projetos, "b"))
    enviar_documento(client, h_comum, _hier(dois_projetos, "b"), nome="Outro")

    resumo = client.get("/portal/resumo", headers=fornecedor["headers"]).json()
    assert resumo["documentos"] == 1


# ────────────────────────── GRD para o externo ──────────────────────────

def test_grd_chega_ao_destinatario_externo(
    client, h_admin, h_comum, db, dois_projetos, fluxo_inicial, fornecedor
):
    """O destinatário externo confirma o recebimento como qualquer outro."""
    doc = enviar_documento(client, h_comum, _hier(dois_projetos, "a"))
    externo = next(u for u in client.get("/usuarios", headers=h_admin).json()
                   if u["username"] == "fornec1")

    grd = client.post("/grds", headers=h_admin, json={
        "projeto_id": dois_projetos["projeto_a"], "destino": "Construtora X",
        "destinatarios": [externo["id"]],
    }).json()
    client.post(f"/grds/{grd['id']}/itens", headers=h_admin,
                json={"documento_id": doc["id"]})
    client.post(f"/grds/{grd['id']}/emitir", headers=h_admin)

    resumo = client.get("/portal/resumo", headers=fornecedor["headers"]).json()
    assert resumo["grds_a_confirmar"] == 1

    r = client.post(f"/grds/{grd['id']}/confirmar", headers=fornecedor["headers"])
    assert r.status_code == 200, r.text
    assert client.get("/portal/resumo",
                      headers=fornecedor["headers"]).json()["grds_a_confirmar"] == 0


def test_externo_nao_ve_grd_de_outro_projeto(
    client, h_admin, h_comum, dois_projetos, fluxo_inicial, fornecedor
):
    doc = enviar_documento(client, h_comum, _hier(dois_projetos, "b"))
    grd = client.post("/grds", headers=h_admin, json={
        "projeto_id": dois_projetos["projeto_b"], "destino": "Outro cliente",
    }).json()
    client.post(f"/grds/{grd['id']}/itens", headers=h_admin,
                json={"documento_id": doc["id"]})

    assert client.get("/grds", headers=fornecedor["headers"]).json()["itens"] == []
    assert client.get(f"/grds/{grd['id']}",
                      headers=fornecedor["headers"]).status_code == 403


# ────────────────────────── interno intocado ──────────────────────────

def test_usuario_interno_nao_paga_pelo_confinamento(client, db, h_comum):
    """`eh_externo` é False e nada mais é consultado por causa dele."""
    from indoc.permissions.service import PermissionService

    usuario = criar_usuario(db, "interno-check")
    perms = PermissionService(db, usuario)
    assert perms.eh_externo is False
    assert perms.escopo_externo() == set()
