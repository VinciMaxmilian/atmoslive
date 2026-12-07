"""Rotas de senha: convite, esqueci, definir pelo link, trocar e redefinir.

As três primeiras são públicas (quem as usa ainda não tem sessão). A troca
exige login; a redefinição de terceiros exige administrador.
"""
from datetime import datetime
from typing import Optional

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from auth import get_current_user, require_admin
from database import get_db
from indoc.auth import senhas, tokens
from indoc.auth.deps import _extrair, oauth2_scheme
from indoc.users.models import User

router = APIRouter(prefix="/auth/senha", tags=["auth-senha"])
router_admin = APIRouter(prefix="/usuarios", tags=["usuarios"])


class EsqueciIn(BaseModel):
    login: str = Field(min_length=1, max_length=200)


class DefinirIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    senha: str = Field(min_length=1, max_length=200)


class TrocarIn(BaseModel):
    senha_atual: str = Field(min_length=1, max_length=200)
    nova_senha: str = Field(min_length=1, max_length=200)


class LinkOut(BaseModel):
    link: str
    expira_em: datetime
    enviado: bool
    username: str
    email: Optional[str] = None


class TokenInfo(BaseModel):
    tipo: str
    username: str
    expira_em: datetime


@router.get("/opcoes")
def opcoes():
    """A tela de login usa para decidir se oferece "Esqueci minha senha"."""
    return {"email_disponivel": senhas.email_disponivel(), "senha_minima": senhas.SENHA_MINIMA}


@router.post("/esqueci")
def esqueci(data: EsqueciIn, db: Session = Depends(get_db)):
    senhas.esqueci(db, data.login)
    return {"ok": True,
            "mensagem": "Se houver uma conta com esse usuário ou e-mail, enviamos um link para redefinir a senha."}


@router.get("/token", response_model=TokenInfo)
def consultar(token: str, db: Session = Depends(get_db)):
    return senhas.consultar(db, token)


@router.post("/definir")
def definir(data: DefinirIn, db: Session = Depends(get_db)):
    user = senhas.definir(db, data.token, data.senha)
    return {"ok": True, "username": user.username}


def _sessao_atual(request: Request, header_token: Optional[str]) -> Optional[int]:
    try:
        payload = tokens.ler_access_token(_extrair(request, header_token).token)
        return payload.get("sid")
    except (HTTPException, jwt.PyJWTError):
        return None


@router.post("/trocar")
def trocar(data: TrocarIn, request: Request, header_token: Optional[str] = Depends(oauth2_scheme),
           db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    encerradas = senhas.trocar(db, user, data.senha_atual, data.nova_senha, _sessao_atual(request, header_token))
    return {"ok": True, "sessoes_encerradas": encerradas}


@router_admin.post("/{uid}/redefinir-senha", response_model=LinkOut)
def redefinir(uid: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    """Gera um link de redefinição para outro usuário. Vai por e-mail quando
    possível e volta na resposta para o admin entregar em mãos se preciso."""
    user = db.query(User).filter(User.id == uid).first()
    if user is None:
        raise HTTPException(404, "Usuário não encontrado")
    if not user.is_active:
        raise HTTPException(400, "Usuário inativo: reative antes de redefinir a senha")
    emitido = senhas.emitir(db, user, senhas.REDEFINICAO, autor=admin)
    return LinkOut(link=emitido.link, expira_em=emitido.expira_em, enviado=emitido.enviado,
                   username=user.username, email=user.email)
