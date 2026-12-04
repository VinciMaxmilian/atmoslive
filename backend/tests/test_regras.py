"""Motor de regras (FASES 9 e 48).

O plano proíbe `eval`: uma condição é estrutura JSON validada e avaliada, nunca
código. Estes testes cobrem a gramática, a avaliação e o que acontece com
regra malformada.
"""
import pytest

from indoc.rules import engine as regras


def cond(campo, op, valor=None):
    c = {"campo": campo, "op": op}
    if valor is not None:
        c["valor"] = valor
    return c


# ────────────────────────── validação ──────────────────────────

def test_condicao_vazia_e_valida():
    regras.validar(None)
    regras.validar({})


def test_folha_valida():
    regras.validar(cond("disciplina", "==", "MEC"))


def test_campo_desconhecido_e_recusado():
    with pytest.raises(regras.RegraInvalida, match="campo desconhecido"):
        regras.validar(cond("inventado", "==", "x"))


def test_operador_desconhecido_e_recusado():
    with pytest.raises(regras.RegraInvalida, match="operador desconhecido"):
        regras.validar(cond("disciplina", "~=", "x"))


def test_operador_binario_exige_valor():
    with pytest.raises(regras.RegraInvalida, match="exige 'valor'"):
        regras.validar({"campo": "disciplina", "op": "=="})


def test_operador_unario_dispensa_valor():
    regras.validar(cond("disciplina", "vazio"))
    regras.validar(cond("disciplina", "nao_vazio"))


def test_in_exige_lista():
    with pytest.raises(regras.RegraInvalida, match="lista"):
        regras.validar({"campo": "disciplina", "op": "in", "valor": "MEC"})


def test_campo_dinamico_e_aceito():
    regras.validar(cond("campo:Contrato", "==", "CT-001"))


def test_prefixo_sem_nome_e_recusado():
    with pytest.raises(regras.RegraInvalida):
        regras.validar(cond("campo:", "==", "x"))


def test_composicao_valida():
    regras.validar({"e": [cond("disciplina", "==", "MEC"),
                          {"ou": [cond("paginas", ">", 10),
                                  cond("formato", "==", "A1")]}]})


def test_e_exige_lista_nao_vazia():
    with pytest.raises(regras.RegraInvalida, match="lista não vazia"):
        regras.validar({"e": []})


def test_operador_logico_nao_aceita_chave_extra():
    with pytest.raises(regras.RegraInvalida, match="outras chaves"):
        regras.validar({"e": [cond("disciplina", "==", "MEC")], "campo": "x"})


def test_chave_inesperada_na_folha():
    with pytest.raises(regras.RegraInvalida, match="inesperada"):
        regras.validar({"campo": "disciplina", "op": "==", "valor": "x", "extra": 1})


def test_aninhamento_excessivo_e_recusado():
    profunda = cond("disciplina", "==", "MEC")
    for _ in range(12):
        profunda = {"nao": profunda}
    with pytest.raises(regras.RegraInvalida, match="aninhada"):
        regras.validar(profunda)


def test_condicao_que_nao_e_objeto():
    with pytest.raises(regras.RegraInvalida):
        regras.validar(["lista"])


# ────────────────────────── avaliação ──────────────────────────

CTX = {
    "disciplina": "MEC",
    "tipo_documental": "DWG",
    "status_documental": "VIG",
    "paginas": 12,
    "nome": "Memorial de Cálculo",
    "projeto_id": 3,
    "idioma": None,
    "campo:Contrato": "CT-001",
    "usuario.role": "user",
    "usuario.grupos": [4, 7],
}


def av(c):
    return regras.avaliar(c, CTX)


def test_sem_condicao_e_sempre_verdadeiro():
    assert av(None) is True
    assert av({}) is True


def test_igualdade():
    assert av(cond("disciplina", "==", "MEC")) is True
    assert av(cond("disciplina", "==", "ELE")) is False
    assert av(cond("disciplina", "!=", "ELE")) is True


def test_igualdade_tolera_tipo():
    """O JSON da regra pode trazer texto onde o banco tem número."""
    assert av(cond("projeto_id", "==", "3")) is True
    assert av(cond("paginas", "==", 12)) is True


def test_booleano_nao_casa_com_numero():
    assert regras.avaliar(cond("ativo", "==", True), {"ativo": 1}) is False
    assert regras.avaliar(cond("ativo", "==", True), {"ativo": True}) is True


def test_comparacao_numerica():
    assert av(cond("paginas", ">", 10)) is True
    assert av(cond("paginas", ">=", 12)) is True
    assert av(cond("paginas", "<", 12)) is False
    assert av(cond("paginas", "<=", 12)) is True


def test_comparacao_numerica_com_tipo_incompativel_e_falsa():
    """Regra mal configurada não pode derrubar a movimentação do documento."""
    assert av(cond("nome", ">", 10)) is False


def test_in_e_not_in():
    assert av(cond("disciplina", "in", ["MEC", "ELE"])) is True
    assert av(cond("disciplina", "not_in", ["CIV"])) is True
    assert av(cond("disciplina", "in", ["CIV"])) is False


def test_in_sobre_lista_significa_intersecao():
    """usuario.grupos é lista: 'pertence a algum destes grupos'."""
    assert av(cond("usuario.grupos", "in", [7, 9])) is True
    assert av(cond("usuario.grupos", "in", [1, 2])) is False


def test_contains_e_starts_with():
    assert av(cond("nome", "contains", "cálculo")) is True
    assert av(cond("nome", "starts_with", "memorial")) is True
    assert av(cond("nome", "contains", "planta")) is False


def test_vazio_e_nao_vazio():
    assert av(cond("idioma", "vazio")) is True
    assert av(cond("disciplina", "nao_vazio")) is True
    assert av(cond("disciplina", "vazio")) is False


def test_campo_ausente_e_tratado_como_vazio():
    assert av(cond("categoria", "vazio")) is True
    assert av(cond("categoria", "==", "PRJ")) is False


def test_campo_dinamico():
    assert av(cond("campo:Contrato", "==", "CT-001")) is True


def test_composicao_e():
    assert av({"e": [cond("disciplina", "==", "MEC"), cond("paginas", ">", 10)]}) is True
    assert av({"e": [cond("disciplina", "==", "MEC"), cond("paginas", ">", 99)]}) is False


def test_composicao_ou():
    assert av({"ou": [cond("disciplina", "==", "ELE"), cond("paginas", ">", 10)]}) is True
    assert av({"ou": [cond("disciplina", "==", "ELE"), cond("paginas", ">", 99)]}) is False


def test_negacao():
    assert av({"nao": cond("disciplina", "==", "ELE")}) is True


def test_exemplo_do_plano():
    """'Se disciplina == Mecânica → Engenharia Mecânica'."""
    assert av(cond("disciplina", "==", "MEC")) is True


# ────────────────────────── descrição ──────────────────────────

def test_descrever_condicao():
    assert regras.descrever(None) == "sempre"
    assert regras.descrever(cond("disciplina", "==", "MEC")) == "disciplina == 'MEC'"
    assert "E" in regras.descrever({"e": [cond("paginas", ">", 1),
                                          cond("disciplina", "==", "MEC")]})
    assert regras.descrever({"nao": cond("disciplina", "vazio")}).startswith("NÃO")


# ────────────────────────── contexto real ──────────────────────────

def test_contexto_traz_codigo_da_taxonomia_nao_o_id(db, client, h_admin, documento):
    """Regra gravada como disciplina=='MEC' sobrevive a renomear o item."""
    from indoc.taxonomy.constants import SLUG_DISCIPLINA
    from indoc.taxonomy.service import item_por_codigo

    item = item_por_codigo(db, SLUG_DISCIPLINA, "MEC")
    client.put(f"/documentos/{documento['id']}/metadados", headers=h_admin,
               json={"disciplina_id": item.id})

    import models

    doc = db.query(models.Documento).filter(
        models.Documento.id == documento["id"]
    ).first()
    ctx = regras.contexto_do_documento(db, doc)
    assert ctx["disciplina"] == "MEC"


def test_contexto_inclui_campos_dinamicos(db, client, h_admin, documento, hierarquia):
    campo = client.post(
        f"/hierarquia/tipos-documento/{hierarquia['tipo_documento_id']}/campos",
        json={"nome": "Contrato", "tipo": "text"}, headers=h_admin,
    ).json()
    client.put(f"/documentos/{documento['id']}/campos", headers=h_admin,
               json={"valores": [{"campo_id": campo["id"], "valor": "CT-9"}]})

    import models

    doc = db.query(models.Documento).filter(
        models.Documento.id == documento["id"]
    ).first()
    ctx = regras.contexto_do_documento(db, doc)
    assert ctx["campo:Contrato"] == "CT-9"


def test_contexto_inclui_grupos_do_usuario(db, comum, documento):
    import models

    grupo = models.Grupo(nome="Mecânica")
    db.add(grupo)
    db.commit()
    db.add(models.UsuarioGrupo(usuario_id=comum.id, grupo_id=grupo.id))
    db.commit()

    doc = db.query(models.Documento).filter(
        models.Documento.id == documento["id"]
    ).first()
    ctx = regras.contexto_do_documento(db, doc, comum)
    assert ctx["usuario.grupos"] == [grupo.id]
    assert ctx["usuario.role"] == "user"
