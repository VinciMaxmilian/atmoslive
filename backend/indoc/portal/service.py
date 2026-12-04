"""Escopo do usuário externo (FASES 26 e 27).

Duas perguntas, respondidas aqui e em mais lugar nenhum:

1. **Até onde ele pode chegar?** `projetos_do_portal` — os projetos liberados à
   organização dele. É o confinamento, aplicado pelo `PermissionService` antes
   de qualquer outra consideração.
2. **O que pode fazer lá dentro?** `perfis_do_portal` — o perfil configurado no
   acesso, valendo no escopo daquele projeto.

A separação importa: o confinamento não é uma permissão que se possa conceder.
Nenhuma linha de ACL, nenhum perfil global e nenhum `role='admin'` gravado por
engano tira um externo de fora do escopo da organização dele. A FASE 26 pede
"nunca deve conseguir navegar para recursos fora do seu escopo", e "nunca"
só se sustenta se a regra não for configurável.
"""
from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from indoc.permissions.constants import ResourceType
from indoc.permissions.models import Perfil
from indoc.portal.models import AcessoPortal, OrganizacaoExterna


@dataclass(frozen=True)
class PerfilDoPortal:
    """Atribuição de perfil derivada do acesso da organização.

    Tem a mesma forma de `UsuarioPerfil` de propósito: o `PermissionService`
    trata as duas sem saber a diferença. A vantagem sobre gravar linhas de
    `UsuarioPerfil` de verdade é não haver nada para sincronizar quando entra
    ou sai gente da organização, nem linhas órfãs quando o acesso é revogado.
    """

    perfil_id: int
    resource_type: str
    resource_id: int


def eh_externo(user) -> bool:
    return getattr(user, "organizacao_externa_id", None) is not None


def _acessos_vigentes(db: Session, user) -> list[AcessoPortal]:
    if not eh_externo(user):
        return []
    return (
        db.query(AcessoPortal)
        .join(OrganizacaoExterna, OrganizacaoExterna.id == AcessoPortal.organizacao_id)
        .filter(
            AcessoPortal.organizacao_id == user.organizacao_externa_id,
            AcessoPortal.ativo.is_(True),
            OrganizacaoExterna.ativo.is_(True),
        )
        .all()
    )


def projetos_do_portal(db: Session, user) -> set[int]:
    """Ids de projeto que este usuário externo alcança. Vazio = alcança nada."""
    return {a.projeto_id for a in _acessos_vigentes(db, user)}


def perfis_do_portal(db: Session, user) -> list[PerfilDoPortal]:
    """Perfis que a organização confere a este usuário, projeto a projeto."""
    acessos = _acessos_vigentes(db, user)
    if not acessos:
        return []

    padrao_id: Optional[int] = None
    if any(a.perfil_id is None for a in acessos):
        organizacao = db.query(OrganizacaoExterna).filter(
            OrganizacaoExterna.id == user.organizacao_externa_id
        ).first()
        if organizacao is not None:
            linha = db.query(Perfil.id).filter(
                Perfil.nome == organizacao.perfil_padrao, Perfil.ativo.is_(True)
            ).first()
            padrao_id = linha[0] if linha else None

    perfis: list[PerfilDoPortal] = []
    for acesso in acessos:
        perfil_id = acesso.perfil_id or padrao_id
        if perfil_id is None:
            # Sem perfil configurado e sem o semente correspondente no banco:
            # o acesso não concede nada. Ficar em silêncio é o certo — inventar
            # um perfil aqui seria conceder permissão que ninguém escolheu.
            continue
        perfis.append(
            PerfilDoPortal(
                perfil_id=perfil_id,
                resource_type=ResourceType.PROJETO.value,
                resource_id=acesso.projeto_id,
            )
        )
    return perfis


__all__ = ["PerfilDoPortal", "eh_externo", "projetos_do_portal", "perfis_do_portal"]
