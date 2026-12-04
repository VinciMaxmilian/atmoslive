"""Semente idempotente da plataforma, chamada no startup (como a do núcleo)."""
import logging

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from atmos.plataforma import service
from atmos.plataforma.permissoes import PERFIS_MODULOS
from indoc.permissions.models import Perfil, PerfilPermissao

logger = logging.getLogger("atmos.plataforma")


def garantir_perfis_modulos(db: Session) -> None:
    existentes = {p.nome for p in db.query(Perfil).all()}
    novos = False
    for nome, (descricao, codigos) in PERFIS_MODULOS.items():
        if nome in existentes:
            continue
        perfil = Perfil(nome=nome, descricao=descricao, sistema=True, ativo=True)
        perfil.permissoes = [PerfilPermissao(permission=c) for c in codigos]
        db.add(perfil)
        novos = True
    if novos:
        try:
            db.commit()
        except IntegrityError:
            db.rollback()


def semear(db: Session) -> None:
    service.garantir(db)
    garantir_perfis_modulos(db)
    from atmos.pessoas.service import semear as semear_pessoas
    semear_pessoas(db)
