"""Pessoa com login: cria o usuário do núcleo e liga à ficha.

Um login só para a plataforma inteira — o mesmo usuário entra no Documentos
e no Atendimento se os perfis dele permitirem.

Sem senha informada, a pessoa recebe um convite (link de uso único) e cria a
própria senha. `conceder_lote` faz o mesmo para várias pessoas de uma vez.
"""
import re
import unicodedata
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from atmos.pessoas.models import Pessoa
from atmos.pessoas.schemas import AcessoIn
from atmos.plataforma import service as plataforma
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.auth import senhas
from indoc.auth.password import hash_password
from indoc.permissions.models import Perfil, UsuarioPerfil
from indoc.permissions.seed import atribuir_perfil_padrao
from indoc.users.models import User


def conceder(db: Session, p: Pessoa, data: AcessoIn, autor: User) -> tuple[User, Optional[senhas.LinkEmitido]]:
    if p.usuario_id:
        raise HTTPException(409, "Esta pessoa já tem acesso ao sistema")
    email = data.email or p.email
    if not email:
        raise HTTPException(400, "Informe um e-mail para o login")
    if db.query(User).filter(User.username == data.username).first():
        raise HTTPException(409, "Username já existe")
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(409, "E-mail já usado por outro usuário")
    perfis = _perfis(db, data.perfis)
    try:
        plataforma.verificar_limite(db, "usuarios")
    except plataforma.LimiteAtingido as e:
        raise HTTPException(402, str(e)) from None
    if data.senha:
        senhas.validar_politica(data.senha)
    u = _criar_usuario(db, p, data.username, email, data.senha, perfis, autor)
    convite = None if data.senha else senhas.emitir(db, u, senhas.CONVITE, autor=autor)
    return u, convite


def _perfis(db: Session, nomes: list[str]) -> list[Perfil]:
    perfis = []
    for nome in nomes:
        perfil = db.query(Perfil).filter(Perfil.nome == nome, Perfil.ativo.is_(True)).first()
        if perfil is None:
            raise HTTPException(400, f"Perfil inexistente: {nome}")
        perfis.append(perfil)
    return perfis


def _criar_usuario(db: Session, p: Pessoa, username: str, email: str, senha: Optional[str],
                   perfis: list[Perfil], autor: User) -> User:
    u = User(username=username, email=email,
             hashed_password=hash_password(senha) if senha else senhas.senha_inutilizavel(),
             role="user", cargo=p.cargo)
    db.add(u)
    db.flush()
    p.usuario_id = u.id
    db.commit()
    db.refresh(u)
    if perfis:
        for perfil in perfis:
            db.add(UsuarioPerfil(usuario_id=u.id, perfil_id=perfil.id))
        db.commit()
    else:
        atribuir_perfil_padrao(db, u)
    registrar(db, Action.CRIACAO, user=autor, entity_type="usuario", entity_id=u.id,
              metadata={"pessoa_id": p.id, "perfis": [x.nome for x in perfis], "convite": not senha})
    return u


def _username_livre(db: Session, email: str) -> str:
    """Usuário a partir do e-mail (ana.souza@… → ana.souza), único."""
    base = unicodedata.normalize("NFKD", email.split("@")[0]).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9._-]", "", base)[:90] or "usuario"
    if len(base) < 3:
        base = f"{base}{'0' * (3 - len(base))}"
    candidato, n = base, 1
    while db.query(User).filter(User.username == candidato).first():
        n += 1
        candidato = f"{base}{n}"
    return candidato


def conceder_lote(db: Session, pessoas: list[Pessoa], perfis_nomes: list[str], autor: User,
                  simular: bool = False) -> dict:
    """Convite para cada pessoa sem login que tenha e-mail próprio. Quem já
    tem login, não tem e-mail ou usa um e-mail de outro usuário é listado
    com o motivo, sem interromper os demais."""
    perfis = _perfis(db, perfis_nomes)
    itens, criados = [], 0
    for p in pessoas:
        item = {"pessoa_id": p.id, "nome": p.nome, "email": p.email}
        email = (p.email or "").strip().lower()
        if p.usuario_id:
            itens.append({**item, "situacao": "ja_tem"})
            continue
        if not email:
            itens.append({**item, "situacao": "sem_email"})
            continue
        if db.query(User).filter(User.email == email).first():
            itens.append({**item, "situacao": "email_em_uso"})
            continue
        username = _username_livre(db, email)
        if simular:
            itens.append({**item, "situacao": "previsto", "username": username})
            continue
        try:
            plataforma.verificar_limite(db, "usuarios")
        except plataforma.LimiteAtingido as e:
            raise HTTPException(402, f"{e} ({criados} acesso(s) criado(s) antes do limite)") from None
        u = _criar_usuario(db, p, username, email, None, perfis, autor)
        convite = senhas.emitir(db, u, senhas.CONVITE, autor=autor)
        criados += 1
        itens.append({**item, "situacao": "criado", "username": username, "email": email,
                      "link": convite.link, "enviado": convite.enviado})
    return {"criados": criados, "ignorados": len(itens) - criados - sum(i["situacao"] == "previsto" for i in itens),
            "itens": itens}
