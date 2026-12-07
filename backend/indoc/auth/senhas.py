"""Senhas por link de uso único (Atmos Live).

Fecha as lacunas do login dos colaboradores:

- **convite**: o admin dá acesso sem escolher a senha; a pessoa recebe um
  link e cria a própria senha no primeiro acesso;
- **esqueci minha senha**: a pessoa pede o link pela tela de login;
- **redefinição pelo admin**: gera um link novo (por e-mail ou para entregar
  em mãos), sem que o admin conheça a senha;
- **troca pelo próprio usuário**, logado, confirmando a senha atual.

Definir a senha por link encerra todas as sessões da conta; trocar logado
encerra as outras sessões e mantém a atual.
"""
import hashlib
import logging
import secrets
from dataclasses import dataclass
from datetime import timedelta
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

import config
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.auth.models import TokenSenha
from indoc.auth.password import hash_password, verify_password
from indoc.core.time import utcnow
from indoc.users.models import User

logger = logging.getLogger("indoc.auth")

CONVITE = "convite"
REDEFINICAO = "redefinicao"
TIPOS = (CONVITE, REDEFINICAO)
SENHA_MINIMA = 8


@dataclass
class LinkEmitido:
    token: str          # em claro: só existe nesta resposta
    link: str           # caminho relativo (/definir-senha?token=…) ou URL completa
    expira_em: object
    enviado: bool       # se saiu por e-mail


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def senha_inutilizavel() -> str:
    """Hash de um segredo aleatório que ninguém conhece: a conta existe, mas
    só entra depois de criar a senha pelo convite."""
    return hash_password(secrets.token_urlsafe(32))


def link_para(token: str) -> str:
    caminho = f"/definir-senha?token={token}"
    return f"{config.APP_URL}{caminho}" if config.APP_URL else caminho


def validar_politica(senha: str, user: Optional[User] = None) -> None:
    if len(senha or "") < SENHA_MINIMA:
        raise HTTPException(400, f"A senha precisa ter pelo menos {SENHA_MINIMA} caracteres")
    if len(senha) > 200:
        raise HTTPException(400, "Senha longa demais")
    if user is not None and senha.strip().lower() in {(user.username or "").lower(), (user.email or "").lower()}:
        raise HTTPException(400, "A senha não pode ser igual ao usuário ou ao e-mail")


def email_disponivel() -> bool:
    from indoc.integrations.providers import EmailProvider

    return bool(EmailProvider().configurado() and config.APP_URL)


def _enviar_email(user: User, tipo: str, link: str, expira_em) -> bool:
    """Só envia quando há SMTP e endereço público (APP_URL): sem APP_URL o
    link seria relativo e inútil fora do navegador de quem o gerou."""
    from indoc.integrations.providers import EmailProvider

    email = EmailProvider()
    if not (email.configurado() and config.APP_URL and user.email):
        return False
    if tipo == CONVITE:
        assunto = "Seu acesso ao Atmos Live"
        texto = (f"Olá, {user.username}!\n\nVocê recebeu acesso ao Atmos Live. Crie sua senha pelo link abaixo "
                 f"(válido até {expira_em:%d/%m/%Y %H:%M} UTC):\n\n{link}\n\nSeu usuário: {user.username}\n")
    else:
        assunto = "Redefinição de senha do Atmos Live"
        texto = (f"Olá, {user.username}!\n\nRecebemos um pedido para redefinir sua senha. Use o link abaixo "
                 f"(válido até {expira_em:%d/%m/%Y %H:%M} UTC):\n\n{link}\n\n"
                 "Se não foi você, ignore este e-mail: sua senha atual continua valendo.\n")
    return email.enviar(user.email, assunto, texto)


def emitir(db: Session, user: User, tipo: str, autor: Optional[User] = None, enviar: bool = True) -> LinkEmitido:
    """Gera um link novo e invalida os anteriores ainda não usados da conta."""
    if tipo not in TIPOS:
        raise ValueError(tipo)
    agora = utcnow()
    for antigo in db.query(TokenSenha).filter(TokenSenha.usuario_id == user.id, TokenSenha.usado_em.is_(None)).all():
        antigo.usado_em = agora
    validade = (timedelta(days=config.CONVITE_VALIDADE_DIAS) if tipo == CONVITE
                else timedelta(minutes=config.SENHA_REDEFINICAO_MINUTOS))
    token = secrets.token_urlsafe(32)
    registro = TokenSenha(usuario_id=user.id, tipo=tipo, token_hash=_hash(token), criado_em=agora,
                          expira_em=agora + validade, criado_por_id=autor.id if autor else None)
    db.add(registro)
    db.commit()
    link = link_para(token)
    enviado = _enviar_email(user, tipo, link, registro.expira_em) if enviar else False
    registrar(db, Action.SENHA_LINK_EMITIDO, user=autor, user_id=None if autor else user.id,
              entity_type="usuario", entity_id=user.id,
              metadata={"tipo": tipo, "por_email": enviado, "pelo_proprio": autor is None})
    return LinkEmitido(token=token, link=link, expira_em=registro.expira_em, enviado=enviado)


def _registro(db: Session, token: str) -> Optional[TokenSenha]:
    if not token:
        return None
    return db.query(TokenSenha).filter(TokenSenha.token_hash == _hash(token)).first()


def consultar(db: Session, token: str) -> dict:
    """O que a tela de definir senha precisa mostrar antes do envio."""
    r = _registro(db, token)
    if r is None or not r.valido() or not r.usuario or not r.usuario.is_active:
        raise HTTPException(400, "Link inválido ou expirado. Peça um novo.")
    return {"tipo": r.tipo, "username": r.usuario.username, "expira_em": r.expira_em}


def definir(db: Session, token: str, nova: str) -> User:
    r = _registro(db, token)
    if r is None or not r.valido() or not r.usuario or not r.usuario.is_active:
        raise HTTPException(400, "Link inválido ou expirado. Peça um novo.")
    user = r.usuario
    validar_politica(nova, user)
    user.hashed_password = hash_password(nova)
    r.usado_em = utcnow()
    db.commit()
    from indoc.auth.service import AuthService

    AuthService(db).revogar_todas(user.id, motivo="senha_definida")
    registrar(db, Action.SENHA_DEFINIDA, user_id=user.id, entity_type="usuario", entity_id=user.id,
              metadata={"via": r.tipo})
    return user


def trocar(db: Session, user: User, atual: str, nova: str, sessao_atual: Optional[int]) -> int:
    if not verify_password(atual or "", user.hashed_password):
        raise HTTPException(400, "Senha atual incorreta")
    if atual == nova:
        raise HTTPException(400, "A nova senha precisa ser diferente da atual")
    validar_politica(nova, user)
    user.hashed_password = hash_password(nova)
    db.commit()
    from indoc.auth.service import AuthService

    encerradas = AuthService(db).revogar_todas(user.id, motivo="senha_trocada", exceto=sessao_atual)
    registrar(db, Action.SENHA_DEFINIDA, user=user, entity_type="usuario", entity_id=user.id,
              metadata={"via": "troca", "sessoes_encerradas": encerradas})
    return encerradas


def esqueci(db: Session, login: str) -> None:
    """Pedido público. Nunca revela se a conta existe: a resposta é a mesma.
    Limita os pedidos por conta para não virar canal de spam."""
    login = (login or "").strip()
    if not login:
        return
    user = (db.query(User).filter(User.username == login).first()
            or db.query(User).filter(User.email == login.lower()).first()
            or db.query(User).filter(User.email == login).first())
    if user is None or not user.is_active or not user.email or user.bloqueado_em is not None:
        return
    if not email_disponivel():
        # Sem e-mail não há como entregar o link; emitir só invalidaria um
        # convite pendente. Quem esqueceu pede ao administrador.
        return
    uma_hora = utcnow() - timedelta(hours=1)
    recentes = db.query(TokenSenha).filter(TokenSenha.usuario_id == user.id, TokenSenha.tipo == REDEFINICAO,
                                           TokenSenha.criado_em >= uma_hora, TokenSenha.criado_por_id.is_(None)).count()
    if recentes >= config.SENHA_PEDIDOS_POR_HORA:
        logger.warning("Pedidos de redefinição demais para o usuário %s", user.id)
        return
    emitir(db, user, REDEFINICAO)
