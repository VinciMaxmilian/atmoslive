"""Transporte HTTP do servidor MCP e gestão dos tokens (P6, item 6).

`POST /mcp` implementa o transporte "Streamable HTTP" do MCP no modo mais
simples que a especificação permite: cada POST traz uma mensagem JSON-RPC (ou
um lote) e recebe a resposta em `application/json`; só notificações recebem
`202` sem corpo. O servidor não abre stream SSE, então `GET /mcp` responde
405 — também previsto na especificação. Sem estado de sessão: cada requisição
é autenticada pelo token e atendida sozinha.

Segurança do transporte:

- **token próprio** (`Authorization: Bearer indoc_mcp_…`), e nenhuma outra
  credencial vale aqui — nem JWT, nem cookie. Sem cookie, não há CSRF;
- **Origin conferido**: navegador vindo de origem fora de `CORS_ORIGINS` leva
  403 (proteção contra DNS rebinding pedida pela especificação);
- `MCP-Protocol-Version`, quando enviado, precisa ser uma versão conhecida.
"""
import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload

import config
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.auth.deps import get_current_user
from indoc.core.time import utcnow
from indoc.mcp import servidor, tokens
from indoc.mcp.models import TokenMCP
from indoc.permissions.service import PermissionService
from indoc.users.models import User

router = APIRouter(prefix="/mcp", tags=["mcp"])


class TokenIn(BaseModel):
    nome: str = Field(min_length=2, max_length=100)
    validade_dias: int = Field(default=90, ge=1, le=tokens.MAX_DIAS)


class TokenOut(BaseModel):
    id: int
    nome: str
    prefixo: str
    usuario_id: int
    usuario_nome: str | None = None
    criado_em: datetime
    expira_em: datetime | None = None
    revogado_em: datetime | None = None
    ultimo_uso_em: datetime | None = None


def _habilitado() -> None:
    if not config.MCP_HABILITADO:
        raise HTTPException(404, "Servidor MCP desabilitado nesta instalação")


def _eh_admin(user: User) -> bool:
    from indoc.auth.deps import is_admin

    return is_admin(user)


async def _corpo(request: Request) -> bytes:
    return await request.body()


def _nao_autenticado(mensagem: str) -> HTTPException:
    return HTTPException(401, mensagem, headers={"WWW-Authenticate": 'Bearer realm="indoc-mcp"'})


# ────────────────────────── transporte ──────────────────────────

@router.post("")
def mcp(request: Request, corpo: bytes = Depends(_corpo), db: Session = Depends(get_db)):
    _habilitado()
    origem = request.headers.get("origin")
    if origem and origem not in config.CORS_ORIGINS:
        raise HTTPException(403, "Origem não permitida")
    versao = request.headers.get("mcp-protocol-version")
    if versao and versao not in servidor.VERSOES:
        raise HTTPException(400, f"MCP-Protocol-Version não suportada: {versao}")

    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise _nao_autenticado("Envie o token MCP em Authorization: Bearer")
    token = tokens.validar(db, auth[7:])
    if token is None:
        raise _nao_autenticado("Token MCP inválido, expirado ou revogado")
    user = tokens.dono(db, token)
    if user is None:
        raise _nao_autenticado("Dono do token inativo")

    try:
        mensagem = json.loads(corpo or b"")
    except ValueError:
        return JSONResponse(servidor.erro(None, servidor.PARSE_ERROR, "JSON inválido"),
                            status_code=400)
    resposta = servidor.Servidor(db, PermissionService(db, user), "mcp-http",
                                 token.id).processar(mensagem)
    if resposta is None:
        return Response(status_code=202)
    return JSONResponse(resposta)


@router.get("")
def mcp_get():
    """Sem stream SSE iniciado pelo servidor — previsto na especificação."""
    return Response(status_code=405, headers={"Allow": "POST"})


@router.delete("")
def mcp_delete():
    """Sem sessão para encerrar."""
    return Response(status_code=405, headers={"Allow": "POST"})


# ────────────────────────── informação e tokens ──────────────────────────

@router.get("/info")
def info(_: User = Depends(get_current_user)):
    """O que a tela de tokens mostra para configurar o cliente."""
    return {"habilitado": config.MCP_HABILITADO, "caminho": "/mcp",
            "versoes": list(servidor.VERSOES), "prefixo_token": tokens.PREFIXO,
            "limite_por_hora": config.MCP_LIMITE_POR_HORA,
            "ferramentas": [{"nome": f["name"], "descricao": f["description"]}
                            for f in servidor.ferramentas_mcp()]}


@router.get("/tokens", response_model=list[TokenOut])
def listar_tokens(todos: bool = False, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """Os tokens do próprio usuário. Admin com `todos=true` vê os de todos."""
    q = db.query(TokenMCP).options(joinedload(TokenMCP.usuario))
    if not (todos and _eh_admin(user)):
        q = q.filter(TokenMCP.usuario_id == user.id)
    return q.order_by(TokenMCP.id.desc()).limit(500).all()


@router.post("/tokens", status_code=201)
def criar_token(data: TokenIn, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    """Cria um token. O valor aparece só nesta resposta."""
    _habilitado()
    if user.organizacao_externa_id is not None:
        # Mesma regra do token de BI: o portal externo é para consulta pela
        # tela, não para integrar sistemas de terceiros ao acervo.
        raise HTTPException(403, "Usuário externo não cria token MCP")
    t, bruto = tokens.criar(db, user.id, data.nome, data.validade_dias)
    registrar(db, Action.CRIACAO, user=user, entity_type="token_mcp", entity_id=t.id,
              after={"nome": t.nome, "prefixo": t.prefixo, "expira_em": t.expira_em.isoformat()})
    return {"id": t.id, "nome": t.nome, "prefixo": t.prefixo, "expira_em": t.expira_em,
            "token": bruto, "aviso": "Guarde agora: o token não é exibido de novo."}


@router.delete("/tokens/{token_id}", response_model=TokenOut)
def revogar_token(token_id: int, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """Revoga. O dono revoga os seus; admin revoga qualquer um."""
    q = db.query(TokenMCP).filter(TokenMCP.id == token_id)
    if not _eh_admin(user):
        q = q.filter(TokenMCP.usuario_id == user.id)
    t = q.first()
    if t is None:
        raise HTTPException(404, "Token não encontrado")
    if t.revogado_em is None:
        t.revogado_em = utcnow()
        db.commit()
        registrar(db, Action.EDICAO, user=user, entity_type="token_mcp", entity_id=t.id,
                  after={"revogado_em": t.revogado_em.isoformat()},
                  metadata={"operacao": "revogacao", "dono_id": t.usuario_id})
    db.refresh(t)
    return t


__all__ = ["router"]
