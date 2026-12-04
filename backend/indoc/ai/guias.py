"""Documentação do sistema como fonte do assistente.

O usuário pergunta "como aprovo um documento?" ou "como funciona o handover?"
e a resposta vem dos guias do site (`docs-site/`), citados como `[G#]` com
link para a página em `/docs/`. Os guias não são acervo: não passam pela ACL
de documento, mas têm o próprio controle de **público**:

| público  | quem vê                                          |
|----------|--------------------------------------------------|
| admin    | administrador (instalação, operação, arquitetura)|
| interno  | qualquer usuário interno (módulos, conceitos, API)|
| externo  | só o usuário do portal                           |
| todos    | todos                                            |

O público vem do front-matter da página (`ia_acesso: admin`) ou, sem ele, da
pasta — ver `PUBLICO_POR_PASTA`. Usuário externo só enxerga o que for
`externo`/`todos`: o portal não pode aprender, pelo assistente, a operação
interna da empresa.

Índice em memória (BM25), refeito quando algum arquivo muda — são algumas
centenas de trechos, não vale tabela nem worker.
"""
from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from pathlib import Path

import config
from indoc.ai import texto

logger = logging.getLogger("indoc.ai")

# Fora do assistente: referência gerada do OpenAPI (é o /docs da API, enorme
# e sem prosa) e o roadmap (status de fases, não "como usar").
IGNORAR = ("api/referencia/", "roadmap.md", "node_modules/", ".vitepress/", "public/",
           "scripts/", "openapi/")

PUBLICO_POR_PASTA = (
    ("comecando/", "admin"),
    ("operacao/", "admin"),
    ("arquitetura/", "admin"),
    ("conceitos/portal-externo", "todos"),
)
PUBLICO_PADRAO = "interno"
VISIVEL = {
    "admin": {"admin", "interno", "todos"},
    "interno": {"interno", "todos"},
    "externo": {"externo", "todos"},
}

_FRONT = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.S)
_INCLUDE = re.compile(r"<!--\s*@include:\s*([^\s{]+?)(?:\{(\d*),?(\d*)\})?\s*-->")
_TAG = re.compile(r"</?[a-zA-Z][^>]*>")
_SECAO = re.compile(r"^(#{1,3})\s+(.+)$", re.M)


@dataclass
class Trecho:
    caminho: str        # relativo ao site, ex.: modulos/workflow.md
    titulo: str         # "Workflow — Transições"
    url: str            # /docs/modulos/workflow.html
    publico: str
    texto: str
    tokens: list[str]


def pasta() -> Path | None:
    if config.IA_DOCS_DIR:
        p = Path(config.IA_DOCS_DIR)
    else:
        p = Path(__file__).resolve().parents[3] / "docs-site"
    return p if p.is_dir() else None


def _incluir(caminho: Path, conteudo: str) -> str:
    """Resolve o `<!--@include: arquivo{ini,fim}-->` do VitePress."""
    def troca(m):
        alvo = (caminho.parent / m.group(1)).resolve()
        try:
            linhas = alvo.read_text(encoding="utf-8").splitlines()
        except OSError:
            return ""
        ini = int(m.group(2)) if m.group(2) else 1
        fim = int(m.group(3)) if m.group(3) else len(linhas)
        return "\n".join(linhas[ini - 1:fim])
    return _INCLUDE.sub(troca, conteudo)


def _publico(rel: str, front: str) -> str:
    m = re.search(r"^ia_acesso:\s*(\w+)", front, re.M)
    if m and m.group(1) in {"admin", "interno", "externo", "todos"}:
        return m.group(1)
    for prefixo, publico in PUBLICO_POR_PASTA:
        if rel.startswith(prefixo):
            return publico
    return PUBLICO_PADRAO


def _url(rel: str) -> str:
    base = rel[:-3]
    if base == "index" or base.endswith("/index"):
        base = base[: -len("index")]
        return f"/docs/{base}index.html"
    return f"/docs/{base}.html"


def _trechos_do_arquivo(raiz: Path, arquivo: Path) -> list[Trecho]:
    rel = arquivo.relative_to(raiz).as_posix()
    bruto = arquivo.read_text(encoding="utf-8")
    m = _FRONT.match(bruto)
    front = m.group(1) if m else ""
    corpo = _incluir(arquivo, bruto[m.end():] if m else bruto)
    corpo = _TAG.sub("", corpo)
    publico = _publico(rel, front)

    titulo_pag = None
    t = re.search(r"^title:\s*(.+)$", front, re.M)
    if t:
        titulo_pag = t.group(1).strip().strip("'\"")
    h1 = re.search(r"^#\s+(.+)$", corpo, re.M)
    titulo_pag = titulo_pag or (h1.group(1).strip() if h1 else rel)

    # Um trecho por seção (## / ###); seção longa é fatiada.
    marcas = list(_SECAO.finditer(corpo))
    secoes = []
    if not marcas:
        secoes.append((titulo_pag, corpo))
    else:
        if marcas[0].start() > 0:
            secoes.append((titulo_pag, corpo[: marcas[0].start()]))
        for i, mm in enumerate(marcas):
            fim = marcas[i + 1].start() if i + 1 < len(marcas) else len(corpo)
            nome = mm.group(2).strip()
            titulo = titulo_pag if mm.group(1) == "#" else f"{titulo_pag} — {nome}"
            secoes.append((titulo, corpo[mm.start():fim]))

    saida = []
    for titulo, txt in secoes:
        for fatia in texto.fatiar(txt, 1400, 100):
            conteudo = fatia.texto.strip()
            if len(conteudo) < 40:
                continue
            # O título conta em dobro: "Aprovar e revisar" é a melhor pista de
            # que a seção responde "como aprovo?".
            saida.append(Trecho(rel, titulo, _url(rel), publico, conteudo,
                                radicais(f"{titulo} {titulo} {conteudo}")))
    return saida


_trava = threading.Lock()
_cache: dict = {"assinatura": None, "trechos": []}


def _arquivos(raiz: Path) -> list[Path]:
    return sorted(p for p in raiz.rglob("*.md")
                  if not any(i in p.relative_to(raiz).as_posix() for i in IGNORAR))


def indice() -> list[Trecho]:
    """Trechos de todos os guias, refeitos se algum arquivo mudou."""
    raiz = pasta()
    if raiz is None:
        return []
    arquivos = _arquivos(raiz)
    # Os .md de docs/ entram por include: a mudança neles também conta.
    extras = sorted((raiz.parent / "docs").glob("*.md")) if (raiz.parent / "docs").is_dir() else []
    assinatura = tuple((str(p), p.stat().st_mtime_ns) for p in arquivos + extras)
    with _trava:
        if assinatura != _cache["assinatura"]:
            trechos = []
            for arq in arquivos:
                try:
                    trechos.extend(_trechos_do_arquivo(raiz, arq))
                except (OSError, UnicodeDecodeError):
                    logger.warning("Guia ilegível para o assistente: %s", arq)
            _cache.update(assinatura=assinatura, trechos=trechos)
            logger.info("Guias do assistente indexados: %s trechos", len(trechos))
        return _cache["trechos"]


def radicais(frase: str) -> list[str]:
    """Tokens reduzidos ao radical (5 primeiras letras): "aprovo", "aprovar" e
    "aprovação" casam. Bruto, mas suficiente para perguntas de uso — e fica só
    nos guias; o RAG do acervo continua com os tokens inteiros."""
    return [t[:5] for t in texto.tokens(frase)]


def nivel(perms) -> str:
    if getattr(perms, "eh_externo", False):
        return "externo"
    return "admin" if perms.is_admin else "interno"


def buscar(perms, pergunta: str, k: int | None = None) -> list[Trecho]:
    """Os guias mais relevantes que ESTE usuário pode ler."""
    visivel = VISIVEL[nivel(perms)]
    candidatos = [t for t in indice() if t.publico in visivel]
    consulta = radicais(pergunta)
    if not candidatos or not consulta:
        return []
    notas = texto.bm25(consulta, [t.tokens for t in candidatos])
    # O manual é escrito para quem usa o sistema: em empate técnico com o guia
    # de módulo (escrito para quem configura/integra), ganha o manual.
    notas = [n * (1.3 if t.caminho.startswith("manual/") else 1.0)
             for n, t in zip(notas, candidatos, strict=True)]
    ordem = sorted(range(len(candidatos)), key=lambda i: notas[i], reverse=True)
    escolhidos, paginas = [], set()
    for i in ordem:
        if notas[i] <= 0 or len(escolhidos) >= (k or config.IA_DOCS_TRECHOS):
            break
        t = candidatos[i]
        # Um trecho por página: três seções da mesma página competem com o acervo.
        if t.caminho in paginas:
            continue
        paginas.add(t.caminho)
        escolhidos.append(t)
    return escolhidos


__all__ = ["Trecho", "buscar", "indice", "nivel", "pasta"]
