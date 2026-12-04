"""Montagem do código documental (FASE 6).

## Placeholders

| Placeholder | Vem de |
|---|---|
| `{empresa}` | `config.CODIGO_EMPRESA` |
| `{ambiente}` `{area}` `{projeto}` | o `codigo` do nó, com fallback derivado do nome |
| `{disciplina}` `{tipo}` `{categoria}` | o `codigo` do item de taxonomia |
| `{ano}` `{ano2}` `{mes}` | data de criação |
| `{seq}` | contador do prefixo |

Placeholder desconhecido é erro de configuração e o template é recusado na
gravação — não na hora do upload, quando já seria tarde.
"""
import logging
import re
import unicodedata
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import config
from indoc.coding.models import ContadorCodigo, TemplateCodigo
from indoc.core.time import utcnow

logger = logging.getLogger("indoc.coding")

# `[a-z0-9_]` depois da primeira letra: sem o dígito, `{ano2}` não
# casaria e cairia na checagem de "chave solta".
PLACEHOLDER = re.compile(r"\{([a-z_][a-z0-9_]*)\}")

PLACEHOLDERS_ACEITOS = frozenset({
    "empresa", "ambiente", "area", "projeto",
    "disciplina", "tipo", "categoria",
    "ano", "ano2", "mes", "seq",
})

_INVALIDO = re.compile(r"[^A-Za-z0-9]+")


class TemplateInvalido(ValueError):
    pass


class MetadadoAusente(Exception):
    """O template pede um campo que o documento ainda não tem."""

    def __init__(self, faltando: list[str]):
        self.faltando = faltando
        super().__init__(f"metadados ausentes para o código: {', '.join(faltando)}")


def validar_template(template: str) -> list[str]:
    """Confere os placeholders e devolve os usados. Levanta se algo não bate."""
    if not template or not template.strip():
        raise TemplateInvalido("template vazio")

    usados = PLACEHOLDER.findall(template)
    desconhecidos = sorted(set(usados) - PLACEHOLDERS_ACEITOS)
    if desconhecidos:
        raise TemplateInvalido(
            f"placeholder(s) desconhecido(s): {', '.join(desconhecidos)}. "
            f"Aceitos: {', '.join(sorted(PLACEHOLDERS_ACEITOS))}"
        )
    if "seq" not in usados:
        # Sem sequencial, dois documentos da mesma disciplina no mesmo projeto
        # gerariam o mesmo código e o segundo seria recusado pela UNIQUE.
        raise TemplateInvalido("o template precisa conter {seq}")

    # Chaves soltas ({} ou {Algo}) indicam erro de digitação.
    restante = PLACEHOLDER.sub("", template)
    if "{" in restante or "}" in restante:
        raise TemplateInvalido("chave '{' ou '}' sem placeholder válido")

    return usados


def sigla(valor: Optional[str], tamanho: int = 6) -> str:
    """Fallback quando o nó da hierarquia não tem código próprio.

    "Ponte Estaiada" -> "PONTEE". Determinístico: o mesmo nome dá sempre a
    mesma sigla, então o prefixo do contador não muda sozinho.
    """
    if not valor:
        return ""
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFD", valor)
        if unicodedata.category(c) != "Mn"
    )
    return _INVALIDO.sub("", sem_acento).upper()[:tamanho]


def template_aplicavel(db: Session, doc) -> Optional[TemplateCodigo]:
    """Template mais específico que cobre este documento.

    projeto > área > ambiente > global. Só templates ativos entram.
    """
    candidatos = (
        ("projeto", doc.projeto_id),
        ("area", doc.area_id),
        ("ambiente", doc.ambiente_id),
        ("global", None),
    )
    for escopo, escopo_id in candidatos:
        q = db.query(TemplateCodigo).filter(
            TemplateCodigo.escopo == escopo,
            TemplateCodigo.ativo.is_(True),
        )
        q = (q.filter(TemplateCodigo.escopo_id.is_(None)) if escopo_id is None
             else q.filter(TemplateCodigo.escopo_id == escopo_id))
        achado = q.first()
        if achado:
            return achado
    return None


def _valores(db: Session, doc) -> dict[str, str]:
    from indoc.hierarchy.models import Ambiente, Area, Projeto
    from indoc.taxonomy.models import TaxonomyItem

    def codigo_do_no(modelo, id_):
        if not id_:
            return ""
        no = db.query(modelo).filter(modelo.id == id_).first()
        if not no:
            return ""
        return (getattr(no, "codigo", None) or sigla(no.nome))

    def codigo_taxonomia(item_id):
        if not item_id:
            return ""
        item = db.query(TaxonomyItem).filter(TaxonomyItem.id == item_id).first()
        return item.codigo if item else ""

    agora = doc.created_at or utcnow()
    return {
        "empresa": config.CODIGO_EMPRESA,
        "ambiente": codigo_do_no(Ambiente, doc.ambiente_id),
        "area": codigo_do_no(Area, doc.area_id),
        "projeto": codigo_do_no(Projeto, doc.projeto_id),
        "disciplina": codigo_taxonomia(doc.disciplina_id),
        "tipo": codigo_taxonomia(doc.tipo_documental_id),
        "categoria": codigo_taxonomia(doc.categoria_id),
        "ano": f"{agora.year:04d}",
        "ano2": f"{agora.year % 100:02d}",
        "mes": f"{agora.month:02d}",
    }


def montar_prefixo(db: Session, doc, template: TemplateCodigo) -> str:
    """Renderiza tudo menos o `{seq}`. É a chave do contador."""
    usados = validar_template(template.template)
    valores = _valores(db, doc)

    faltando = [
        nome for nome in usados
        if nome != "seq" and not valores.get(nome)
    ]
    if faltando:
        raise MetadadoAusente(faltando)

    return PLACEHOLDER.sub(
        lambda m: "{seq}" if m.group(1) == "seq" else valores[m.group(1)],
        template.template,
    )


def proximo_sequencial(db: Session, chave: str) -> int:
    """Reserva o próximo número da chave, de forma segura sob concorrência.

    `SELECT ... FOR UPDATE` bloqueia a linha do contador até o fim da
    transação, então dois workers que pedem o mesmo prefixo ao mesmo tempo são
    serializados em vez de receberem o mesmo número. SQLite ignora o FOR UPDATE
    mas serializa escritas por si.

    A UNIQUE de `documentos.codigo` continua sendo a garantia final.
    """
    chave = chave[:250]

    linha = (
        db.query(ContadorCodigo)
        .filter(ContadorCodigo.chave == chave)
        .with_for_update()
        .first()
    )

    if linha is None:
        try:
            # SAVEPOINT, não rollback: este serviço roda DENTRO da transação que
            # cria o documento. Um rollback aqui desfaria o trabalho do chamador.
            with db.begin_nested():
                linha = ContadorCodigo(chave=chave, valor=0)
                db.add(linha)
        except IntegrityError:
            # Outro worker criou primeiro; relê já travando a linha dele.
            linha = (
                db.query(ContadorCodigo)
                .filter(ContadorCodigo.chave == chave)
                .with_for_update()
                .first()
            )
            if linha is None:
                raise

    linha.valor += 1
    db.flush()
    return linha.valor


def gerar(db: Session, doc, tentativas: int = 5) -> Optional[str]:
    """Código documental do documento, ou None se não houver template aplicável.

    Levanta `MetadadoAusente` quando o template exige um campo que o documento
    ainda não tem — quem chama decide se isso é erro ou se usa o provisório.
    """
    from indoc.documents.models import Documento

    template = template_aplicavel(db, doc)
    if template is None:
        return None

    prefixo = montar_prefixo(db, doc, template)
    chave = prefixo.replace("{seq}", "#")

    for _ in range(tentativas):
        numero = proximo_sequencial(db, chave)
        codigo = prefixo.replace("{seq}", str(numero).zfill(template.tamanho_sequencial))

        # O contador pode estar atrás do que já existe (código importado à mão,
        # migração de sistema antigo). Pular em vez de estourar na UNIQUE.
        ja_existe = db.query(Documento.id).filter(
            Documento.codigo == codigo, Documento.id != doc.id
        ).first()
        if not ja_existe:
            return codigo
        logger.warning("Código '%s' já em uso; avançando o contador '%s'", codigo, chave)

    raise RuntimeError(
        f"não foi possível gerar código único para o prefixo '{chave}' "
        f"após {tentativas} tentativas"
    )


def codigo_provisorio() -> str:
    """Código de fallback, no formato que o Indoc usava antes da FASE 6.

    Usado quando não há template configurado ou falta metadado. O documento
    nasce identificável e pode ser recodificado depois.
    """
    import uuid

    return f"DOC-{uuid.uuid4().hex[:8].upper()}"


def e_provisorio(codigo: Optional[str]) -> bool:
    return bool(codigo) and codigo.startswith("DOC-")


__all__ = [
    "validar_template",
    "template_aplicavel",
    "montar_prefixo",
    "proximo_sequencial",
    "gerar",
    "codigo_provisorio",
    "e_provisorio",
    "sigla",
    "TemplateInvalido",
    "MetadadoAusente",
    "PLACEHOLDERS_ACEITOS",
]
