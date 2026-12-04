"""Texto para a IA: normalização, tokens, trechos e BM25 (FASE 72).

Python puro, sem dependência: é o que garante que o RAG funcione numa
instalação sem provedor de embedding — a recuperação cai para o ranking
lexical (BM25), que para código de documento, tag de equipamento e termo
técnico ("P-101", "XV-200", "NPSH") costuma ser MELHOR que o semântico.

## Página

O extrator de PDF (FASE 30) junta as páginas sem marcador. Quando o texto
trouxer quebra de página (`\\f`, form feed) o trecho sabe a página; sem ela,
`pagina` fica nula e a citação mostra documento, revisão e arquivo — a FASE 74
pede a página "quando possível", e inventar uma seria pior que omitir.
"""
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import Optional

# Palavras que não discriminam nada numa busca em português técnico.
STOPWORDS = frozenset("""
a o as os um uma uns umas de do da dos das em no na nos nas por pelo pela pelos
pelas para pra com sem sob sobre entre ate até e ou mas que se ao aos à às é ser
são foi era como mais menos muito muita qual quais quanto quantos quantas quando
onde quem este esta estes estas esse essa esses essas isto isso aquele aquela
seu sua seus suas meu minha nosso nossa ele ela eles elas eu voce você vocês
nao não sim ja já tem têm ter há ha documento documentos doc docs me mostre
mostrar diga dizer liste listar quero gostaria favor existe existem the of and
to in is for on
""".split())

_TOKEN = re.compile(r"[a-z0-9]+(?:[-./][a-z0-9]+)*")
# Tag de equipamento/instrumento: P-101, XV-200, TQ-3001A, PSV 12.
TAG_EQUIPAMENTO = re.compile(r"\b[A-Z]{1,4}-\d{2,5}[A-Z]?\b")


def normalizar(texto: Optional[str]) -> str:
    """Minúsculas e sem acento: "Mecânica" e "mecanica" são o mesmo termo."""
    if not texto:
        return ""
    decomposto = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in decomposto if not unicodedata.combining(c))


def tokens(texto: Optional[str], *, manter_stopwords: bool = False) -> list[str]:
    achados = _TOKEN.findall(normalizar(texto))
    if manter_stopwords:
        return achados
    return [t for t in achados if t not in STOPWORDS and len(t) > 1]


def termos_unicos(texto: Optional[str], maximo: int = 12) -> list[str]:
    vistos: list[str] = []
    for t in tokens(texto):
        if t not in vistos:
            vistos.append(t)
        if len(vistos) >= maximo:
            break
    return vistos


# ────────────────────────── trechos ──────────────────────────

@dataclass(frozen=True)
class Fatia:
    ordem: int
    pagina: Optional[int]
    texto: str


def fatiar(texto: Optional[str], tamanho: int = 1200, sobreposicao: int = 150) -> list[Fatia]:
    """Corta o texto em trechos de até `tamanho` caracteres, quebrando em linha.

    A sobreposição repete o fim do trecho anterior no começo do seguinte: uma
    frase cortada ao meio continua inteira em algum dos dois.
    """
    if not texto or not texto.strip():
        return []
    tamanho = max(200, tamanho)
    sobreposicao = max(0, min(sobreposicao, tamanho // 2))
    paginas = texto.split("\f")
    com_pagina = len(paginas) > 1

    fatias: list[Fatia] = []
    for n, conteudo in enumerate(paginas, 1):
        atual = ""
        for linha in conteudo.splitlines():
            linha = " ".join(linha.split())
            if not linha:
                continue
            while len(linha) > tamanho:            # linha gigante (CSV, OCR sem quebra)
                if atual:
                    fatias.append(Fatia(len(fatias), n if com_pagina else None, atual))
                    atual = ""
                fatias.append(Fatia(len(fatias), n if com_pagina else None, linha[:tamanho]))
                linha = linha[tamanho - sobreposicao:]
            if atual and len(atual) + 1 + len(linha) > tamanho:
                fatias.append(Fatia(len(fatias), n if com_pagina else None, atual))
                cauda = atual[-sobreposicao:] if sobreposicao else ""
                # A cauda começa numa palavra inteira.
                cauda = cauda[cauda.find(" ") + 1:] if " " in cauda else cauda
                atual = f"{cauda} {linha}".strip() if cauda else linha
            else:
                atual = f"{atual}\n{linha}" if atual else linha
        if atual:
            fatias.append(Fatia(len(fatias), n if com_pagina else None, atual))
    return fatias


# ────────────────────────── BM25 ──────────────────────────

def bm25(consulta: list[str], documentos: list[list[str]], k1: float = 1.5,
         b: float = 0.75) -> list[float]:
    """Pontuação BM25 de cada documento (lista de tokens) para a consulta.

    O IDF é calculado sobre os próprios candidatos — que já chegam pré-filtrados
    pela ACL e pelos termos. É uma aproximação do IDF da base inteira, boa o
    bastante para ordenar trechos, e não exige manter estatística global.
    """
    if not consulta or not documentos:
        return [0.0] * len(documentos)
    n = len(documentos)
    media = sum(len(d) for d in documentos) / n or 1.0
    df = Counter()
    for d in documentos:
        for t in set(d):
            df[t] += 1
    pontos = []
    for d in documentos:
        freq = Counter(d)
        total = 0.0
        for termo in consulta:
            f = freq.get(termo, 0)
            if not f:
                # Prefixo: "bomba" acha "bombas"; vale menos que o termo exato.
                f = 0.5 * sum(c for t, c in freq.items() if len(termo) >= 4 and t.startswith(termo))
            if not f:
                continue
            idf = math.log(1 + (n - df.get(termo, 0) + 0.5) / (df.get(termo, 0) + 0.5))
            total += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * len(d) / media))
        pontos.append(total)
    return pontos


def cosseno(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    num = sum(x * y for x, y in zip(a, b, strict=True))
    da = math.sqrt(sum(x * x for x in a))
    db = math.sqrt(sum(y * y for y in b))
    return num / (da * db) if da and db else 0.0


def cortar(texto: Optional[str], limite: int) -> str:
    texto = texto or ""
    return texto if len(texto) <= limite else texto[: limite - 1].rstrip() + "…"


__all__ = ["Fatia", "STOPWORDS", "TAG_EQUIPAMENTO", "bm25", "cortar", "cosseno", "fatiar",
           "normalizar", "termos_unicos", "tokens"]
