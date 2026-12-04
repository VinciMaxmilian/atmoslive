"""API de BI (FASE 84): tokens de leitura e datasets.

Paginação por cursor (`desde_id`): o refresh incremental de um BI pede "o que
veio depois do último id que eu já tenho", e offset numa tabela que cresce
devolve linha repetida ou pulada.
"""
import csv
import hashlib
import io
import secrets
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.auth.deps import get_current_user
from indoc.bi.datasets import DATASETS
from indoc.bi.models import TokenBI
from indoc.core.time import utcnow
from indoc.permissions.service import PermissionService
from indoc.users.models import User

router = APIRouter(prefix="/bi", tags=["bi"])

PREFIXO = "indoc_bi_"
MAX_DIAS = 365


class TokenIn(BaseModel):
    nome: str = Field(min_length=2, max_length=100)
    validade_dias: int = Field(default=90, ge=1, le=MAX_DIAS)


class TokenOut(BaseModel):
    id: int
    nome: str
    prefixo: str
    criado_em: datetime
    expira_em: Optional[datetime] = None
    revogado_em: Optional[datetime] = None
    ultimo_uso_em: Optional[datetime] = None


def _hash(valor: str) -> str:
    return hashlib.sha256(valor.encode()).hexdigest()


def _token_valido(db: Session, bruto: str) -> Optional[TokenBI]:
    if not bruto.startswith(PREFIXO):
        return None
    prefixo = bruto[: len(PREFIXO) + 8]
    t = db.query(TokenBI).filter(TokenBI.prefixo == prefixo).first()
    if t is None or not secrets.compare_digest(t.hash_sha256, _hash(bruto)):
        return None
    if t.revogado_em is not None or (t.expira_em and t.expira_em < utcnow()):
        return None
    return t


def perms_bi(request: Request, db: Session = Depends(get_db)) -> PermissionService:
    """Token de BI no header OU a sessão normal. O token só vale aqui."""
    auth = request.headers.get("Authorization", "")
    if auth.startswith(f"Bearer {PREFIXO}"):
        token = _token_valido(db, auth[len("Bearer "):].strip())
        if token is None:
            raise HTTPException(401, "Token de BI inválido, expirado ou revogado")
        user = db.query(User).filter(User.id == token.usuario_id, User.is_active.is_(True)).first()
        if user is None or user.bloqueado_em is not None:
            raise HTTPException(401, "Dono do token inativo")
        token.ultimo_uso_em = utcnow()
        db.commit()
        return PermissionService(db, user)
    # Sem token de BI: autenticação normal (JWT no header ou cookie de sessão).
    jwt_header = auth[len("Bearer "):].strip() if auth.startswith("Bearer ") else None
    user = get_current_user(request, jwt_header, db)
    return PermissionService(db, user)


# ────────────────────────── tokens ──────────────────────────

@router.get("/tokens", response_model=list[TokenOut])
def meus_tokens(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return db.query(TokenBI).filter(TokenBI.usuario_id == user.id).order_by(TokenBI.id.desc()).all()


@router.post("/tokens", status_code=201)
def criar_token(data: TokenIn, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    """Cria um token de leitura. O valor aparece só nesta resposta."""
    if user.organizacao_externa_id is not None:
        # Externo não exporta base: o portal é para consultar o próprio escopo.
        raise HTTPException(403, "Usuário externo não cria token de BI")
    bruto = PREFIXO + secrets.token_urlsafe(32)
    t = TokenBI(usuario_id=user.id, nome=data.nome, prefixo=bruto[: len(PREFIXO) + 8],
                hash_sha256=_hash(bruto),
                expira_em=utcnow() + timedelta(days=data.validade_dias))
    db.add(t)
    db.commit()
    db.refresh(t)
    registrar(db, Action.CRIACAO, user=user, entity_type="token_bi", entity_id=t.id,
              after={"nome": t.nome, "prefixo": t.prefixo, "expira_em": t.expira_em.isoformat()})
    return {"id": t.id, "nome": t.nome, "prefixo": t.prefixo, "expira_em": t.expira_em,
            "token": bruto,
            "aviso": "Guarde agora: o token não é exibido de novo."}


@router.delete("/tokens/{token_id}", response_model=TokenOut)
def revogar_token(token_id: int, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    t = db.query(TokenBI).filter(TokenBI.id == token_id, TokenBI.usuario_id == user.id).first()
    if t is None:
        raise HTTPException(404, "Token não encontrado")
    if t.revogado_em is None:
        t.revogado_em = utcnow()
        db.commit()
        registrar(db, Action.EDICAO, user=user, entity_type="token_bi", entity_id=t.id,
                  after={"revogado_em": t.revogado_em.isoformat()}, metadata={"operacao": "revogacao"})
    db.refresh(t)
    return t


# ────────────────────────── datasets ──────────────────────────

@router.get("/datasets")
def catalogo(_: PermissionService = Depends(perms_bi)):
    return [{"nome": d.nome, "descricao": d.descricao, "colunas": list(d.colunas)}
            for d in DATASETS.values()]


def _valor(v):
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


@router.get("/datasets/{nome}")
def dataset(nome: str, formato: str = Query("json", pattern="^(json|csv)$"),
            desde_id: int = Query(0, ge=0), limite: int = Query(5000, ge=1, le=50_000),
            db: Session = Depends(get_db), perms: PermissionService = Depends(perms_bi)):
    """Linhas do dataset, filtradas pela ACL de quem pede. Exportação é auditada."""
    d = DATASETS.get(nome)
    if d is None:
        raise HTTPException(404, "Dataset não encontrado")
    linhas = d.linhas(db, perms, desde_id, limite)
    registrar(db, Action.EXPORTACAO, user=perms.user, entity_type="dataset_bi",
              metadata={"dataset": nome, "linhas": len(linhas), "desde_id": desde_id,
                        "formato": formato})
    proximo = linhas[-1][0] if len(linhas) == limite else None

    if formato == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(d.colunas)
        for linha in linhas:
            w.writerow([_valor(v) for v in linha])
        return Response(buf.getvalue(), media_type="text/csv; charset=utf-8", headers={
            "Content-Disposition": f'attachment; filename="{nome}.csv"',
            "X-Proximo-Desde-Id": str(proximo or ""),
        })
    return {"dataset": nome, "colunas": list(d.colunas), "proximo_desde_id": proximo,
            "linhas": [dict(zip(d.colunas, (_valor(v) for v in linha), strict=True))
                       for linha in linhas]}


__all__ = ["perms_bi", "router"]
