"""Pessoa com login: cria o usuário do núcleo e liga à ficha.

Um login só para a plataforma inteira — o mesmo usuário entra no Documentos
e no Atendimento se os perfis dele permitirem.
"""
from fastapi import HTTPException
from sqlalchemy.orm import Session

from atmos.pessoas.models import Pessoa
from atmos.pessoas.schemas import AcessoIn
from atmos.plataforma import service as plataforma
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.auth.password import hash_password
from indoc.permissions.models import Perfil, UsuarioPerfil
from indoc.permissions.seed import atribuir_perfil_padrao
from indoc.users.models import User


def conceder(db: Session, p: Pessoa, data: AcessoIn, autor: User) -> User:
    if p.usuario_id:
        raise HTTPException(409, "Esta pessoa já tem acesso ao sistema")
    email = data.email or p.email
    if not email:
        raise HTTPException(400, "Informe um e-mail para o login")
    if db.query(User).filter(User.username == data.username).first():
        raise HTTPException(409, "Username já existe")
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(409, "E-mail já usado por outro usuário")
    perfis = []
    for nome in data.perfis:
        perfil = db.query(Perfil).filter(Perfil.nome == nome, Perfil.ativo.is_(True)).first()
        if perfil is None:
            raise HTTPException(400, f"Perfil inexistente: {nome}")
        perfis.append(perfil)
    try:
        plataforma.verificar_limite(db, "usuarios")
    except plataforma.LimiteAtingido as e:
        raise HTTPException(402, str(e)) from None

    u = User(username=data.username, email=email, hashed_password=hash_password(data.senha),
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
              metadata={"pessoa_id": p.id, "perfis": data.perfis})
    return u
