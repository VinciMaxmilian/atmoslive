"""Ajudantes dos testes do Atmos."""
from conftest import auth, criar_usuario, token_de

from indoc.permissions.models import Perfil, UsuarioPerfil


def usuario_com_perfis(client, db, username, *perfis):
    u = criar_usuario(db, username)
    for nome in perfis:
        perfil = db.query(Perfil).filter_by(nome=nome).one()
        db.add(UsuarioPerfil(usuario_id=u.id, perfil_id=perfil.id))
    db.commit()
    return u, auth(token_de(client, username))


CPF_VALIDO = "529.982.247-25"
CPF_VALIDO_2 = "111.444.777-35"
