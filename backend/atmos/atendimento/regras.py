"""Regras determinísticas do atendimento (sem IA), vindas do Automa:
pedido de humano, palavrão, nota de avaliação e pedido de reembolso."""
import re
import unicodedata
from typing import Optional

_HUMANO = ["atendente", "humano", "humana", "falar com alguem", "falar com uma pessoa",
           "pessoa de verdade", "gente de verdade", "atendimento humano", "suporte humano",
           "operador", "quero uma pessoa"]
_PALAVRAO = ["merda", "porra", "caralho", "krl", "puta", "puto", "foda", "foda-se", "fodase",
             "foder", "fudido", "fodido", "bosta", "desgraca", "arrombado", "cacete", "vsf",
             "fdp", "pqp", "vtnc"]
_BANCOS = ["banco do brasil", "mercado pago", "will bank", "santander", "bradesco", "sicredi",
           "pagbank", "nubank", "sicoob", "original", "picpay", "caixa", "inter", "safra",
           "itau", "next", "neon", "btg", "c6", "bb"]

_CHAVE_PIX = re.compile(
    r"("
    r"[\w.+-]+@[\w-]+\.[\w.-]+"                                     # e-mail
    r"|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"  # aleatória
    r"|\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}"                              # CNPJ
    r"|\+?55\s?\(?\d{2}\)?\s?9\d{4}-?\d{4}"                          # telefone
    r"|\d{3}\.\d{3}\.\d{3}-?\d{2}"                                   # CPF
    r"|(?<!\d)\d{11}(?!\d)"                                          # CPF/telefone puro
    r")", re.IGNORECASE)
_BANCO = re.compile(r"\b(" + "|".join(re.escape(b) for b in _BANCOS) + r")\b")
_NOTA = re.compile(r"^\s*([1-5])\s*$")


def normalizar(texto: str) -> str:
    d = unicodedata.normalize("NFD", (texto or "").lower())
    return "".join(c for c in d if unicodedata.category(c) != "Mn")


def _algum(norm: str, termos: list[str]) -> bool:
    return any(re.search(r"\b" + re.escape(t).replace(r"\ ", r"\s+") + r"\b", norm) for t in termos)


def motivo_escalada(texto: Optional[str]) -> Optional[str]:
    if not texto:
        return None
    n = normalizar(texto)
    if _algum(n, _HUMANO):
        return "pedido_humano"
    if _algum(n, _PALAVRAO):
        return "linguagem"
    return None


def nota(texto: Optional[str]) -> Optional[int]:
    m = _NOTA.match(texto or "")
    return int(m.group(1)) if m else None


def pedido_reembolso(texto: Optional[str]) -> Optional[dict]:
    """Chave PIX + nome de banco na mesma mensagem."""
    if not texto:
        return None
    chave = _CHAVE_PIX.search(texto)
    banco = _BANCO.search(normalizar(texto))
    if chave is None or banco is None:
        return None
    return {"chave_pix": chave.group(0), "banco": banco.group(1)}
