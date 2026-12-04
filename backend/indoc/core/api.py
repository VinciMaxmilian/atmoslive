"""Convenções da API corporativa (FASE 54).

**Versionamento.** Toda rota responde em `/api/v1/...`. O prefixo é tratado
por uma camada ASGI que o retira antes do roteamento — assim nenhum router
precisa saber da versão e um módulo novo já nasce versionado, sem lista de
routers para manter em dia. O OpenAPI declara `servers: /api/v1`, então os
caminhos documentados são relativos à versão.

Os caminhos sem prefixo continuam respondendo (o frontend e integrações
antigas usam), com o cabeçalho `Deprecation: true`. Quando existir a v2, ela
entra como outra camada com seu próprio mapeamento; a v1 não muda.

**Erros.** Todo erro sai como

    {"detail": <o de sempre>, "codigo": "nao_encontrado", "request_id": "…"}

`detail` mantém o formato do FastAPI (texto, ou a lista de erros de
validação) para não quebrar cliente nenhum; `codigo` é estável e serve para
o cliente decidir sem interpretar mensagem; `request_id` liga o erro ao log.

**Paginação e ordenação.** `skip`/`limit` com `total` na resposta;
ordenação por `ordenar=campo` ou `ordenar=-campo` (decrescente), só sobre
colunas que o endpoint declara — ver `ordenar()`.
"""
from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from indoc.core.request_context import get_request_id

PREFIXO_V1 = "/api/v1"
VERSAO = "1"
# `/v1` é o mesmo caminho visto de trás do proxy do navegador (nginx/Vite),
# que corta o `/api` antes de repassar: `/api/v1/x` no navegador chega aqui
# como `/v1/x`.
PREFIXOS = (PREFIXO_V1, "/v1")

# Infraestrutura fica fora do versionamento: orquestrador e Prometheus não
# devem receber aviso de descontinuação por bater em /health.
_SEM_AVISO = ("/health", "/ready", "/metrics", "/docs", "/redoc", "/openapi.json")

CODIGOS = {
    400: "requisicao_invalida", 401: "nao_autenticado", 402: "modulo_nao_contratado",
    403: "sem_permissao",
    404: "nao_encontrado", 405: "metodo_nao_permitido", 409: "conflito",
    413: "muito_grande", 415: "formato_nao_suportado", 422: "validacao",
    423: "bloqueado", 429: "limite_excedido", 503: "indisponivel",
}


def codigo_de(status: int) -> str:
    return CODIGOS.get(status, "erro_servidor" if status >= 500 else "erro")


class VersaoApiMiddleware:
    """ASGI puro: `/api/v1/x` vira `/x` antes do roteamento."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)

        caminho = scope["path"]
        prefixo = next((p for p in PREFIXOS
                        if caminho == p or caminho.startswith(p + "/")), None)
        versionado = prefixo is not None
        if versionado:
            novo = caminho[len(prefixo):] or "/"
            scope = {**scope, "path": novo, "raw_path": novo.encode()}
        aviso = not versionado and not caminho.startswith(_SEM_AVISO)

        async def enviar(mensagem):
            if mensagem["type"] == "http.response.start":
                cabecalhos = list(mensagem.get("headers", []))
                cabecalhos.append((b"x-api-version", VERSAO.encode()))
                if aviso:
                    cabecalhos.append((b"deprecation", b"true"))
                    cabecalhos.append(
                        (b"link", f'<{PREFIXO_V1}{caminho}>; rel="successor-version"'.encode()))
                mensagem = {**mensagem, "headers": cabecalhos}
            await send(mensagem)

        await self.app(scope, receive, enviar)


def _erro(status: int, detail, headers=None) -> JSONResponse:
    return JSONResponse(
        {"detail": jsonable_encoder(detail), "codigo": codigo_de(status),
         "request_id": get_request_id()},
        status_code=status, headers=headers)


async def _http(_request: Request, exc: StarletteHTTPException):
    return _erro(exc.status_code, exc.detail, getattr(exc, "headers", None))


async def _validacao(_request: Request, exc: RequestValidationError):
    return _erro(422, exc.errors())


def configurar(app: FastAPI) -> None:
    """Liga versionamento, OpenAPI e erros padronizados no app."""
    app.add_middleware(VersaoApiMiddleware)
    app.add_exception_handler(StarletteHTTPException, _http)
    app.add_exception_handler(HTTPException, _http)
    app.add_exception_handler(RequestValidationError, _validacao)
    app.servers = [{"url": PREFIXO_V1, "description": f"API v{VERSAO}"}]


# ────────────────────────── ordenação ──────────────────────────

def ordenar(q, ordenar: str | None, colunas: dict, padrao):
    """Aplica `ordenar=campo`/`-campo` restrito às `colunas` permitidas.

    Campo fora da lista é 400, não silêncio: um cliente que pediu
    `ordenar=senha` precisa saber que não foi atendido — e não pode, por
    tentativa e erro, ordenar por coluna que não deveria ver.
    """
    if not ordenar:
        return q.order_by(*padrao) if isinstance(padrao, (list, tuple)) else q.order_by(padrao)
    criterios = []
    for parte in ordenar.split(","):
        parte = parte.strip()
        decrescente = parte.startswith("-")
        nome = parte.lstrip("-+")
        if nome not in colunas:
            raise HTTPException(
                400, f"Ordenação por '{nome}' não suportada. Use: {', '.join(sorted(colunas))}")
        coluna = colunas[nome]
        criterios.append(coluna.desc() if decrescente else coluna.asc())
    return q.order_by(*criterios)
