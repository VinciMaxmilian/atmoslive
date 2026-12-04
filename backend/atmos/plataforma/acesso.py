"""Autorização dos módulos Pessoas e Atendimento.

Usa os perfis do núcleo (`indoc.permissions`): um perfil atribuído no escopo
global concede os códigos `modulo:acao` que tiver. Admin (papel admin/dev,
nunca externo) pode tudo. Usuário externo do portal nunca entra nestes
módulos — o portal é do Documentos.
"""
from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from auth import get_current_user
from database import get_db
from indoc.permissions.constants import QUALQUER_PERMISSAO, ResourceType, SubjectType
from indoc.permissions.models import ACLEntry, PerfilPermissao, UsuarioGrupo, UsuarioPerfil
from indoc.permissions.service import ADMIN_ROLES
from indoc.users.models import User


def eh_admin(user: User) -> bool:
    return user.role in ADMIN_ROLES and user.organizacao_externa_id is None


def codigos_do_usuario(db: Session, user: User) -> set[str]:
    """Códigos concedidos globalmente: perfis globais + ACL global allow."""
    if user.organizacao_externa_id is not None:
        return set()
    perfis = [pid for (pid,) in db.query(UsuarioPerfil.perfil_id).filter(
        UsuarioPerfil.usuario_id == user.id,
        (UsuarioPerfil.resource_type.is_(None)) | (UsuarioPerfil.resource_type == ResourceType.GLOBAL.value),
    ).all()]
    codigos: set[str] = set()
    if perfis:
        codigos |= {p for (p,) in db.query(PerfilPermissao.permission).filter(
            PerfilPermissao.perfil_id.in_(perfis)).all()}
    grupos = [g for (g,) in db.query(UsuarioGrupo.grupo_id).filter(
        UsuarioGrupo.usuario_id == user.id).all()]
    sujeitos = [(SubjectType.USUARIO.value, user.id)] + [(SubjectType.GRUPO.value, g) for g in grupos]
    negados: set[str] = set()
    for tipo, sid in sujeitos:
        for perm, allow in db.query(ACLEntry.permission, ACLEntry.allow).filter(
            ACLEntry.subject_type == tipo, ACLEntry.subject_id == sid,
            ACLEntry.resource_type == ResourceType.GLOBAL.value,
        ).all():
            (codigos if allow else negados).add(perm)
    # O "*" dos perfis do Thoth é das permissões de DOCUMENTO; não vaza para
    # os outros módulos (o perfil "administrador" de documentos não vira RH).
    codigos.discard(QUALQUER_PERMISSAO)
    return codigos - negados


def concede(codigos: set[str], codigo: str) -> bool:
    modulo = codigo.split(":", 1)[0]
    return codigo in codigos or f"{modulo}:*" in codigos


def pode(db: Session, user: User, codigo: str) -> bool:
    if eh_admin(user):
        return True
    return concede(codigos_do_usuario(db, user), codigo)


def exige_permissao(codigo: str):
    def _guard(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> User:
        if not pode(db, user, codigo):
            raise HTTPException(403, f"Sem permissão: {codigo}")
        return user

    return _guard


def usuarios_com(db: Session, codigo: str) -> set[int]:
    """Ids de usuários ativos que têm o código (admins incluídos). Para notificar."""
    modulo = codigo.split(":", 1)[0]
    alvos = {codigo, f"{modulo}:*"}
    ids = {u for (u,) in db.query(User.id).filter(
        User.is_active.is_(True), User.role.in_(ADMIN_ROLES),
        User.organizacao_externa_id.is_(None)).all()}
    perfis = [p for (p,) in db.query(PerfilPermissao.perfil_id).filter(
        PerfilPermissao.permission.in_(alvos)).all()]
    if perfis:
        ids |= {u for (u,) in db.query(UsuarioPerfil.usuario_id).join(
            User, User.id == UsuarioPerfil.usuario_id).filter(
            UsuarioPerfil.perfil_id.in_(perfis), User.is_active.is_(True),
            UsuarioPerfil.resource_type.is_(None)).all()}
    return ids
