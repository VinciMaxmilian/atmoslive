"""Tipos de campo, validação e avaliação do formulário (FASES 46–48).

A validação é no SERVIDOR. A tela também valida, para ser agradável — mas uma
regra que só existisse no navegador seria contornada por qualquer chamada
direta à API.

## Armazenamento

`ValorCampo.valor` é texto. Cada tipo tem uma forma canônica: número com
ponto, data ISO, `true`/`false`, id como texto, lista como JSON. A forma
canônica é o que a regra de negócio e a busca leem — "1.500,00" e "1500"
não podem ser dois valores diferentes.
"""
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

TIPOS = (
    "text", "textarea", "number", "moeda", "date", "datetime", "select", "multiselect",
    "checkbox", "usuario", "grupo", "taxonomia", "documento",
)
TIPOS_COM_OPCOES = ("select", "multiselect")
# Campos sistêmicos que nunca somem da tela.
SISTEMICOS_FIXOS = ("codigo", "nome")


class ValorInvalido(ValueError):
    pass


@dataclass
class Resultado:
    erros: dict[str, str] = field(default_factory=dict)
    avisos: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.erros


def _numero(bruto: str) -> float:
    texto = bruto.strip().replace(" ", "")
    # Aceita "1.500,25" e "1500.25": vírgula decimal é o que o usuário digita.
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    try:
        return float(texto)
    except ValueError:
        raise ValorInvalido("não é um número") from None


def normalizar(db: Session, campo, bruto: Optional[str]) -> Optional[str]:
    """Valor na forma canônica, ou `None` se vazio. Levanta `ValorInvalido`."""
    if bruto is None or (isinstance(bruto, str) and not bruto.strip()):
        return None
    bruto = str(bruto).strip()
    tipo = campo.tipo or "text"

    if tipo in ("text", "textarea"):
        n = len(bruto)
        if campo.minimo is not None and n < campo.minimo:
            raise ValorInvalido(f"mínimo de {int(campo.minimo)} caracteres")
        if campo.maximo is not None and n > campo.maximo:
            raise ValorInvalido(f"máximo de {int(campo.maximo)} caracteres")
        if campo.regex:
            try:
                if not re.fullmatch(campo.regex, bruto):
                    raise ValorInvalido("formato inválido")
            except re.error:
                raise ValorInvalido("regex do campo mal configurada") from None
        return bruto

    if tipo in ("number", "moeda"):
        v = _numero(bruto)
        if campo.minimo is not None and v < campo.minimo:
            raise ValorInvalido(f"menor que o mínimo ({campo.minimo:g})")
        if campo.maximo is not None and v > campo.maximo:
            raise ValorInvalido(f"maior que o máximo ({campo.maximo:g})")
        return f"{v:.2f}" if tipo == "moeda" else f"{v:g}"

    if tipo == "date":
        try:
            return date.fromisoformat(bruto[:10]).isoformat()
        except ValueError:
            raise ValorInvalido("data inválida (use AAAA-MM-DD)") from None

    if tipo == "datetime":
        try:
            return datetime.fromisoformat(bruto).replace(microsecond=0).isoformat()
        except ValueError:
            raise ValorInvalido("data e hora inválidas") from None

    if tipo == "checkbox":
        if bruto.lower() in ("true", "1", "sim", "s", "on"):
            return "true"
        if bruto.lower() in ("false", "0", "nao", "não", "n", "off"):
            return "false"
        raise ValorInvalido("use verdadeiro ou falso")

    if tipo == "select":
        if campo.opcoes and bruto not in campo.opcoes:
            raise ValorInvalido("opção inexistente")
        return bruto

    if tipo == "multiselect":
        try:
            itens = json.loads(bruto) if bruto.startswith("[") else [x.strip() for x in bruto.split(";")]
        except json.JSONDecodeError:
            raise ValorInvalido("lista inválida") from None
        itens = [str(i) for i in itens if str(i).strip()]
        fora = [i for i in itens if campo.opcoes and i not in campo.opcoes]
        if fora:
            raise ValorInvalido(f"opções inexistentes: {', '.join(fora)}")
        return json.dumps(itens, ensure_ascii=False) if itens else None

    if tipo in ("usuario", "grupo", "documento", "taxonomia"):
        try:
            alvo = int(bruto)
        except ValueError:
            raise ValorInvalido("referência inválida") from None
        if not _existe(db, tipo, alvo, campo.taxonomia_slug):
            raise ValorInvalido("referência não encontrada")
        return str(alvo)

    raise ValorInvalido(f"tipo de campo desconhecido: {tipo}")


def _existe(db: Session, tipo: str, alvo: int, slug: Optional[str]) -> bool:
    if tipo == "usuario":
        from indoc.users.models import User
        return db.query(User.id).filter(User.id == alvo, User.is_active.is_(True)).first() is not None
    if tipo == "grupo":
        from indoc.permissions.models import Grupo
        return db.query(Grupo.id).filter(Grupo.id == alvo).first() is not None
    if tipo == "documento":
        from indoc.documents.models import Documento
        return db.query(Documento.id).filter(Documento.id == alvo).first() is not None
    if tipo == "taxonomia":
        from indoc.taxonomy.service import validar_item
        try:
            validar_item(db, alvo, slug or "")
            return True
        except ValueError:
            return False
    return False


def visivel(campo, contexto: dict) -> bool:
    from indoc.rules import engine

    if not getattr(campo, "visivel_se", None):
        return True
    try:
        return engine.avaliar(campo.visivel_se, contexto)
    except Exception:
        return True   # condição quebrada não esconde campo: mostrar é o lado seguro


def vazio(valor: Any) -> bool:
    return valor is None or (isinstance(valor, str) and not valor.strip()) or valor == []


__all__ = ["Resultado", "SISTEMICOS_FIXOS", "TIPOS", "TIPOS_COM_OPCOES", "ValorInvalido",
           "normalizar", "vazio", "visivel"]
