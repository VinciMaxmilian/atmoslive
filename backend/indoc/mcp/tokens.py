"""Tokens do servidor MCP: criação, validação e ACL do dono.

Mesmo esquema do token de BI (`indoc/bi/router.py`): prefixo em claro para
achar a linha, SHA-256 do valor inteiro, comparação em tempo constante.
Prefixo próprio (`indoc_mcp_`) — um token de BI apresentado ao `/mcp` (ou o
contrário) nem chega a ser procurado na tabela errada.
"""
import hashlib
import secrets
from datetime import timedelta

from sqlalchemy.orm import Session

from indoc.core.time import utcnow
from indoc.mcp.models import TokenMCP

PREFIXO = "indoc_mcp_"
TAMANHO_PREFIXO = len(PREFIXO) + 8
MAX_DIAS = 365


def _hash(valor: str) -> str:
    return hashlib.sha256(valor.encode()).hexdigest()


def criar(db: Session, usuario_id: int, nome: str, validade_dias: int) -> tuple[TokenMCP, str]:
    bruto = PREFIXO + secrets.token_urlsafe(32)
    t = TokenMCP(usuario_id=usuario_id, nome=nome, prefixo=bruto[:TAMANHO_PREFIXO],
                 hash_sha256=_hash(bruto), expira_em=utcnow() + timedelta(days=validade_dias))
    db.add(t)
    db.commit()
    db.refresh(t)
    return t, bruto


def validar(db: Session, bruto: str | None) -> TokenMCP | None:
    """O token, se válido, vigente e não revogado. None em qualquer outro caso."""
    bruto = (bruto or "").strip()
    if not bruto.startswith(PREFIXO):
        return None
    t = db.query(TokenMCP).filter(TokenMCP.prefixo == bruto[:TAMANHO_PREFIXO]).first()
    if t is None or not secrets.compare_digest(t.hash_sha256, _hash(bruto)):
        return None
    if t.revogado_em is not None or (t.expira_em and t.expira_em < utcnow()):
        return None
    return t


def dono(db: Session, token: TokenMCP):
    """O usuário dono, se ativo e não bloqueado. Marca o último uso."""
    from indoc.users.models import User

    user = db.query(User).filter(User.id == token.usuario_id, User.is_active.is_(True)).first()
    if user is None or user.bloqueado_em is not None or user.organizacao_externa_id is not None:
        return None
    token.ultimo_uso_em = utcnow()
    db.commit()
    return user


__all__ = ["MAX_DIAS", "PREFIXO", "criar", "dono", "validar"]
