"""Motor de regras (FASES 9 e 48).

O plano é explícito: **não usar `eval`**. Uma condição é uma estrutura JSON
validada, avaliada por este módulo — não há caminho por onde um texto vindo do
banco vire código executado.

## Gramática

Folha (comparação):

    {"campo": "disciplina", "op": "==", "valor": "MEC"}

Composição:

    {"e":   [cond, cond, ...]}     todas verdadeiras
    {"ou":  [cond, cond, ...]}     alguma verdadeira
    {"nao": cond}                  negação

`None` ou `{}` significa "sem condição" e avalia como verdadeiro — é o caso da
transição incondicional, que é a maioria.

## Campos

| Campo | Origem |
|---|---|
| `disciplina` `tipo_documental` `categoria` | código do item de taxonomia |
| `status_documental` `confidencialidade` | código |
| `projeto_id` `area_id` `ambiente_id` | hierarquia |
| `responsavel_id` `originador_id` `aprovador_id` | ids |
| `revisao_indice` `paginas` | números |
| `nome` `codigo` `idioma` `formato` | texto |
| `campo:<Nome>` | valor de campo dinâmico do documento |
| `usuario.role` `usuario.id` | quem está executando |
| `usuario.grupos` | lista de ids de grupo do executor |

Campo desconhecido é erro de configuração e é recusado na gravação da regra —
não na hora de mover o documento, quando já seria tarde.
"""
from typing import Any, Optional

OPERADORES = (
    "==", "!=", ">", ">=", "<", "<=",
    "in", "not_in", "contains", "starts_with",
    "vazio", "nao_vazio",
)

# Operadores que dispensam `valor`.
UNARIOS = frozenset({"vazio", "nao_vazio"})

CAMPOS_DOCUMENTO = (
    "disciplina", "tipo_documental", "categoria",
    "status_documental", "confidencialidade",
    "projeto_id", "area_id", "ambiente_id", "tipo_documento_id",
    "responsavel_id", "originador_id", "aprovador_id",
    "revisao_indice", "paginas",
    "nome", "codigo", "idioma", "formato",
)

CAMPOS_USUARIO = ("usuario.id", "usuario.role", "usuario.grupos")

PREFIXO_CAMPO_DINAMICO = "campo:"


class RegraInvalida(ValueError):
    """Estrutura de condição malformada. Levantada na GRAVAÇÃO da regra."""


# ────────────────────────── validação ──────────────────────────

def validar(condicao: Optional[dict], _profundidade: int = 0) -> None:
    """Recusa condição malformada. Levanta `RegraInvalida`."""
    if condicao is None or condicao == {}:
        return
    if _profundidade > 10:
        raise RegraInvalida("condição aninhada demais (máx. 10 níveis)")
    if not isinstance(condicao, dict):
        raise RegraInvalida(f"condição deve ser um objeto, veio {type(condicao).__name__}")

    chaves = set(condicao)

    for operador_logico in ("e", "ou"):
        if operador_logico in chaves:
            if chaves != {operador_logico}:
                raise RegraInvalida(f"'{operador_logico}' não aceita outras chaves junto")
            itens = condicao[operador_logico]
            if not isinstance(itens, list) or not itens:
                raise RegraInvalida(f"'{operador_logico}' exige uma lista não vazia")
            for item in itens:
                validar(item, _profundidade + 1)
            return

    if "nao" in chaves:
        if chaves != {"nao"}:
            raise RegraInvalida("'nao' não aceita outras chaves junto")
        validar(condicao["nao"], _profundidade + 1)
        return

    # Folha
    if "campo" not in chaves or "op" not in chaves:
        raise RegraInvalida(
            "condição precisa de 'campo' e 'op', ou de 'e'/'ou'/'nao'"
        )
    extras = chaves - {"campo", "op", "valor"}
    if extras:
        raise RegraInvalida(f"chave(s) inesperada(s): {', '.join(sorted(extras))}")

    campo = condicao["campo"]
    if not isinstance(campo, str) or not campo:
        raise RegraInvalida("'campo' deve ser texto não vazio")
    if not campo_conhecido(campo):
        raise RegraInvalida(
            f"campo desconhecido: '{campo}'. Use um de "
            f"{', '.join(CAMPOS_DOCUMENTO + CAMPOS_USUARIO)} ou "
            f"'{PREFIXO_CAMPO_DINAMICO}<nome do campo>'"
        )

    op = condicao["op"]
    if op not in OPERADORES:
        raise RegraInvalida(
            f"operador desconhecido: '{op}'. Use um de {', '.join(OPERADORES)}"
        )
    if op not in UNARIOS and "valor" not in chaves:
        raise RegraInvalida(f"o operador '{op}' exige 'valor'")
    if op in ("in", "not_in") and not isinstance(condicao.get("valor"), list):
        raise RegraInvalida(f"o operador '{op}' exige uma lista em 'valor'")


def campo_conhecido(campo: str) -> bool:
    return (
        campo in CAMPOS_DOCUMENTO
        or campo in CAMPOS_USUARIO
        or (campo.startswith(PREFIXO_CAMPO_DINAMICO) and len(campo) > len(PREFIXO_CAMPO_DINAMICO))
    )


# ────────────────────────── contexto ──────────────────────────

def contexto_do_documento(db, doc, user=None) -> dict[str, Any]:
    """Achata o documento (e quem executa) no dicionário que a regra consulta.

    Taxonomia entra pelo CÓDIGO, não pelo id: uma regra gravada como
    `disciplina == "MEC"` continua valendo se o item for renomeado, e é legível
    para quem a configura.
    """
    from indoc.documents.models import CampoFormulario, ValorCampo
    from indoc.taxonomy.models import TaxonomyItem

    def codigo(item_id):
        if not item_id:
            return None
        item = db.query(TaxonomyItem).filter(TaxonomyItem.id == item_id).first()
        return item.codigo if item else None

    ctx: dict[str, Any] = {
        "disciplina": codigo(doc.disciplina_id),
        "tipo_documental": codigo(doc.tipo_documental_id),
        "categoria": codigo(doc.categoria_id),
        "status_documental": doc.status_documental,
        "confidencialidade": doc.confidencialidade,
        "projeto_id": doc.projeto_id,
        "area_id": doc.area_id,
        "ambiente_id": doc.ambiente_id,
        "tipo_documento_id": doc.tipo_documento_id,
        "responsavel_id": doc.responsavel_id,
        "originador_id": doc.originador_id,
        "aprovador_id": doc.aprovador_id,
        "revisao_indice": doc.revisao_indice,
        "paginas": doc.paginas,
        "nome": doc.nome,
        "codigo": doc.codigo,
        "idioma": doc.idioma,
        "formato": doc.formato,
    }

    # Campos dinâmicos, por NOME do campo.
    valores = (
        db.query(ValorCampo.valor, CampoFormulario.nome)
        .join(CampoFormulario, CampoFormulario.id == ValorCampo.campo_id)
        .filter(ValorCampo.documento_id == doc.id)
        .all()
    )
    for valor, nome_campo in valores:
        ctx[f"{PREFIXO_CAMPO_DINAMICO}{nome_campo}"] = valor

    if user is not None:
        from indoc.permissions.models import UsuarioGrupo

        grupos = db.query(UsuarioGrupo.grupo_id).filter(
            UsuarioGrupo.usuario_id == user.id
        ).all()
        ctx["usuario.id"] = user.id
        ctx["usuario.role"] = user.role
        ctx["usuario.grupos"] = [g for (g,) in grupos]

    return ctx


# ────────────────────────── avaliação ──────────────────────────

def avaliar(condicao: Optional[dict], contexto: dict[str, Any]) -> bool:
    """Avalia a condição. Sem condição = verdadeiro (transição incondicional)."""
    if condicao is None or condicao == {}:
        return True
    if not isinstance(condicao, dict):
        return False

    if "e" in condicao:
        return all(avaliar(c, contexto) for c in condicao["e"])
    if "ou" in condicao:
        return any(avaliar(c, contexto) for c in condicao["ou"])
    if "nao" in condicao:
        return not avaliar(condicao["nao"], contexto)

    return _comparar(
        contexto.get(condicao.get("campo")),
        condicao.get("op"),
        condicao.get("valor"),
    )


def _numerico(a, b):
    """Converte os dois lados para número, ou devolve None se não der.

    Uma comparação `>` entre tipos incompatíveis é falsa, não um erro: regra
    mal configurada não pode derrubar a movimentação de um documento.
    """
    try:
        return float(a), float(b)
    except (TypeError, ValueError):
        return None


def _comparar(atual: Any, op: str, esperado: Any) -> bool:
    if op == "vazio":
        return atual is None or atual == "" or atual == []
    if op == "nao_vazio":
        return not (atual is None or atual == "" or atual == [])

    if op == "==":
        return _iguais(atual, esperado)
    if op == "!=":
        return not _iguais(atual, esperado)

    if op in (">", ">=", "<", "<="):
        par = _numerico(atual, esperado)
        if par is None:
            return False
        a, b = par
        return {">": a > b, ">=": a >= b, "<": a < b, "<=": a <= b}[op]

    if op in ("in", "not_in"):
        lista = esperado if isinstance(esperado, list) else []
        # `usuario.grupos` é lista: "pertence a algum destes grupos".
        if isinstance(atual, list):
            houve = any(_iguais(x, y) for x in atual for y in lista)
        else:
            houve = any(_iguais(atual, y) for y in lista)
        return houve if op == "in" else not houve

    if op == "contains":
        return esperado is not None and str(esperado).lower() in str(atual or "").lower()
    if op == "starts_with":
        return str(atual or "").lower().startswith(str(esperado or "").lower())

    return False


def _iguais(a: Any, b: Any) -> bool:
    """Igualdade tolerante a tipo.

    O JSON da regra pode trazer `"1"` onde o banco tem `1` — comparar como
    texto evita que uma regra correta falhe por causa do tipo. Booleano é
    tratado à parte para `True` não casar com `1`.
    """
    if a is None or b is None:
        return a is b
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if a == b:
        return True
    return str(a) == str(b)


def descrever(condicao: Optional[dict]) -> str:
    """Condição em texto, para exibir na interface e na auditoria."""
    if condicao is None or condicao == {}:
        return "sempre"
    if "e" in condicao:
        return "(" + " E ".join(descrever(c) for c in condicao["e"]) + ")"
    if "ou" in condicao:
        return "(" + " OU ".join(descrever(c) for c in condicao["ou"]) + ")"
    if "nao" in condicao:
        return f"NÃO {descrever(condicao['nao'])}"
    campo, op = condicao.get("campo"), condicao.get("op")
    if op in UNARIOS:
        return f"{campo} {op}"
    return f"{campo} {op} {condicao.get('valor')!r}"


__all__ = [
    "validar",
    "avaliar",
    "descrever",
    "contexto_do_documento",
    "campo_conhecido",
    "RegraInvalida",
    "OPERADORES",
    "CAMPOS_DOCUMENTO",
    "CAMPOS_USUARIO",
    "PREFIXO_CAMPO_DINAMICO",
]
