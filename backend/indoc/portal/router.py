"""Portais de fornecedor e cliente (FASES 26 e 27).

## Por que este router é pequeno

A tentação seria dar ao portal uma API própria — `/portal/documentos`,
`/portal/grds`, `/portal/tarefas`. Seria um erro: viraria uma segunda superfície
a manter em paralelo, e o dia em que as duas divergissem a divergência seria um
vazamento.

O confinamento mora no `PermissionService`, por onde `/documentos`, `/grds` e
`/tarefas` já passam. O portal reusa esses endpoints e o que sobra para cá é só
o que não existe em lugar nenhum: quem sou eu, a que projetos chego, e a
administração das organizações externas.

## Administração

Criar organização, liberar projeto e cadastrar usuário externo é operação de
administrador (`exige_admin`) — e um usuário externo nunca é admin, então a
porta está fechada por construção, não por lembrança.
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, joinedload

import schemas as schemas_legado
from auth import get_current_user, hash_password
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.hierarchy.models import Area, Projeto
from indoc.permissions.deps import exige_admin, get_permissions
from indoc.permissions.models import Perfil
from indoc.permissions.service import PermissionService
from indoc.permissions.service import projeto as recurso_projeto
from indoc.portal.models import AcessoPortal, OrganizacaoExterna
from indoc.portal.schemas import (
    AcessoIn,
    AcessoOut,
    OrganizacaoIn,
    OrganizacaoOut,
    OrganizacaoUpdate,
    PortalMeOut,
    ResumoPortalOut,
    UsuarioExternoIn,
    UsuarioExternoOut,
)
from indoc.users.models import User

router = APIRouter(prefix="/portal", tags=["portal"])


# ────────────────────────── o próprio portal ──────────────────────────

def _organizacao_out(db: Session, org: OrganizacaoExterna) -> dict:
    return {
        "id": org.id, "nome": org.nome, "tipo": org.tipo,
        "documento": org.documento, "contato_email": org.contato_email,
        "observacao": org.observacao, "ativo": org.ativo,
        "created_at": org.created_at,
        "total_usuarios": db.query(User).filter(
            User.organizacao_externa_id == org.id
        ).count(),
        "total_projetos": db.query(AcessoPortal).filter(
            AcessoPortal.organizacao_id == org.id, AcessoPortal.ativo.is_(True)
        ).count(),
    }


@router.get("/me", response_model=PortalMeOut)
def quem_sou_eu(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    perms: PermissionService = Depends(get_permissions),
):
    """Identidade e escopo do usuário atual.

    Responde também para o usuário interno (`externo: false`), para que a UI
    tenha um só caminho em vez de adivinhar qual chamar.
    """
    if not perms.eh_externo:
        return {
            "usuario": user.username, "email": user.email,
            "externo": False, "organizacao": None, "projetos": [],
        }

    org = db.query(OrganizacaoExterna).filter(
        OrganizacaoExterna.id == user.organizacao_externa_id
    ).first()

    escopo = perms.escopo_externo()
    projetos: list[dict] = []
    if escopo:
        linhas = db.query(Projeto, Area).join(Area, Area.id == Projeto.area_id).filter(
            Projeto.id.in_(escopo)
        ).order_by(Projeto.nome).all()
        for proj, area in linhas:
            projetos.append({
                "id": proj.id,
                "nome": proj.nome,
                "codigo": getattr(proj, "codigo", None),
                "area": area.nome if area else None,
                "ambiente": area.ambiente.nome if area and area.ambiente else None,
                # Por projeto, não uma lista só: o mesmo cliente pode ter
                # consulta num contrato e aprovação noutro (FASE 27).
                "permissoes": sorted(perms.permissoes_em(recurso_projeto(proj.id))),
            })

    return {
        "usuario": user.username, "email": user.email, "externo": True,
        "organizacao": _organizacao_out(db, org) if org else None,
        "projetos": projetos,
    }


@router.get("/resumo", response_model=ResumoPortalOut)
def resumo(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    perms: PermissionService = Depends(get_permissions),
):
    """Contadores da home do portal.

    Cada número sai da mesma consulta que a tela correspondente usa — nenhum
    é recalculado por outro caminho, para que o badge nunca discorde da lista.
    """
    from indoc.documents.models import Documento
    from indoc.inbox import service as inbox
    from indoc.transmittal.models import StatusGRD, Transmittal, TransmittalDestinatario

    projetos = perms.projetos_legiveis()
    q = db.query(Documento)
    if projetos is not None:
        q = q.filter(Documento.projeto_id.in_(projetos)) if projetos else q.filter(
            Documento.id.is_(None)
        )

    contagens = inbox.contagens(db, user)

    a_confirmar = db.query(TransmittalDestinatario).join(
        Transmittal, Transmittal.id == TransmittalDestinatario.transmittal_id
    ).filter(
        TransmittalDestinatario.usuario_id == user.id,
        TransmittalDestinatario.confirmado_em.is_(None),
        Transmittal.status == StatusGRD.EMITIDA.value,
    ).count()

    return {
        "documentos": q.count(),
        "tarefas": contagens.get(inbox.Categoria.MINHAS.value, 0),
        "grds_a_confirmar": a_confirmar,
        "atrasados": contagens.get(inbox.Categoria.ATRASADOS.value, 0),
    }


# ────────────────────────── organizações (admin) ──────────────────────────

@router.get("/organizacoes", response_model=list[OrganizacaoOut])
def listar_organizacoes(
    tipo: Optional[str] = None,
    db: Session = Depends(get_db),
    _: PermissionService = Depends(exige_admin),
):
    q = db.query(OrganizacaoExterna)
    if tipo:
        q = q.filter(OrganizacaoExterna.tipo == tipo)
    return [_organizacao_out(db, o) for o in q.order_by(OrganizacaoExterna.nome).all()]


@router.post("/organizacoes", response_model=OrganizacaoOut, status_code=201)
def criar_organizacao(
    data: OrganizacaoIn,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(exige_admin),
):
    if db.query(OrganizacaoExterna).filter(OrganizacaoExterna.nome == data.nome).first():
        raise HTTPException(400, "Já existe uma organização com este nome")
    org = OrganizacaoExterna(
        nome=data.nome, tipo=data.tipo, documento=data.documento,
        contato_email=data.contato_email, observacao=data.observacao, ativo=data.ativo,
    )
    db.add(org)
    db.commit()
    db.refresh(org)
    registrar(db, Action.CRIACAO, user=perms.user, entity_type="organizacao_externa",
              entity_id=org.id, after={"nome": org.nome, "tipo": org.tipo})
    return _organizacao_out(db, org)


@router.put("/organizacoes/{org_id}", response_model=OrganizacaoOut)
def atualizar_organizacao(
    org_id: int,
    data: OrganizacaoUpdate,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(exige_admin),
):
    org = _organizacao_ou_404(db, org_id)
    antes = {"nome": org.nome, "ativo": org.ativo}
    for campo, valor in data.model_dump(exclude_unset=True).items():
        setattr(org, campo, valor)
    db.commit()
    db.refresh(org)
    # Desativar a organização corta o acesso de todos os usuários dela na
    # requisição seguinte — `_acessos_vigentes` exige `OrganizacaoExterna.ativo`.
    registrar(db, Action.EDICAO, user=perms.user, entity_type="organizacao_externa",
              entity_id=org.id, before=antes, after={"nome": org.nome, "ativo": org.ativo})
    return _organizacao_out(db, org)


@router.delete("/organizacoes/{org_id}", response_model=schemas_legado.OkOut)
def excluir_organizacao(
    org_id: int,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(exige_admin),
):
    """Só exclui organização sem usuários. Com usuários, desative-a.

    Excluir levaria junto o vínculo de quem já acessou e entrou em auditoria;
    desativar corta o acesso e preserva o histórico.
    """
    org = _organizacao_ou_404(db, org_id)
    if db.query(User).filter(User.organizacao_externa_id == org.id).first():
        raise HTTPException(
            400, "Há usuários vinculados a esta organização. Desative-a em vez de excluir."
        )
    db.delete(org)
    db.commit()
    registrar(db, Action.EXCLUSAO, user=perms.user, entity_type="organizacao_externa",
              entity_id=org_id, before={"nome": org.nome})
    return {"ok": True}


def _organizacao_ou_404(db: Session, org_id: int) -> OrganizacaoExterna:
    org = db.query(OrganizacaoExterna).filter(OrganizacaoExterna.id == org_id).first()
    if org is None:
        raise HTTPException(404, "Organização não encontrada")
    return org


# ────────────────────────── acessos a projeto (admin) ──────────────────────

def _acesso_out(acesso: AcessoPortal) -> dict:
    return {
        "id": acesso.id, "organizacao_id": acesso.organizacao_id,
        "projeto_id": acesso.projeto_id,
        "projeto_nome": acesso.projeto.nome if acesso.projeto else None,
        "perfil_id": acesso.perfil_id,
        "perfil_nome": acesso.perfil.nome if acesso.perfil else None,
        "ativo": acesso.ativo, "created_at": acesso.created_at,
    }


@router.get("/organizacoes/{org_id}/acessos", response_model=list[AcessoOut])
def listar_acessos(
    org_id: int,
    db: Session = Depends(get_db),
    _: PermissionService = Depends(exige_admin),
):
    _organizacao_ou_404(db, org_id)
    acessos = db.query(AcessoPortal).options(
        joinedload(AcessoPortal.projeto), joinedload(AcessoPortal.perfil)
    ).filter(AcessoPortal.organizacao_id == org_id).order_by(AcessoPortal.id).all()
    return [_acesso_out(a) for a in acessos]


@router.post("/organizacoes/{org_id}/acessos", response_model=AcessoOut, status_code=201)
def liberar_projeto(
    org_id: int,
    data: AcessoIn,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(exige_admin),
):
    """Libera um projeto à organização, com o perfil que vale ali.

    Reemitir para o mesmo projeto não duplica: reativa e atualiza o perfil da
    linha existente, que é o que se quer ao reabrir um contrato encerrado.
    """
    _organizacao_ou_404(db, org_id)
    if not db.query(Projeto.id).filter(Projeto.id == data.projeto_id).first():
        raise HTTPException(400, "Projeto não encontrado")
    if data.perfil_id is not None and not db.query(Perfil.id).filter(
        Perfil.id == data.perfil_id
    ).first():
        raise HTTPException(400, "Perfil não encontrado")

    acesso = db.query(AcessoPortal).filter(
        AcessoPortal.organizacao_id == org_id,
        AcessoPortal.projeto_id == data.projeto_id,
    ).first()
    if acesso is None:
        acesso = AcessoPortal(organizacao_id=org_id, projeto_id=data.projeto_id,
                              created_by_id=perms.user.id)
        db.add(acesso)
    acesso.perfil_id = data.perfil_id
    acesso.ativo = data.ativo
    db.commit()
    db.refresh(acesso)

    registrar(db, Action.ALTERACAO_PERMISSAO, user=perms.user,
              entity_type="acesso_portal", entity_id=acesso.id,
              project_id=acesso.projeto_id,
              after={"organizacao_id": org_id, "perfil_id": acesso.perfil_id,
                     "ativo": acesso.ativo})
    return _acesso_out(acesso)


@router.delete("/organizacoes/{org_id}/acessos/{acesso_id}",
               response_model=schemas_legado.OkOut)
def revogar_acesso(
    org_id: int,
    acesso_id: int,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(exige_admin),
):
    """Revoga desativando, não apagando.

    Saber que a organização teve acesso ao projeto entre março e agosto é
    informação de auditoria; um DELETE a destruiria.
    """
    acesso = db.query(AcessoPortal).filter(
        AcessoPortal.id == acesso_id, AcessoPortal.organizacao_id == org_id
    ).first()
    if acesso is None:
        raise HTTPException(404, "Acesso não encontrado")
    acesso.ativo = False
    db.commit()
    registrar(db, Action.ALTERACAO_PERMISSAO, user=perms.user,
              entity_type="acesso_portal", entity_id=acesso.id,
              project_id=acesso.projeto_id,
              before={"ativo": True}, after={"ativo": False})
    return {"ok": True}


# ────────────────────────── usuários externos (admin) ──────────────────────

@router.get("/organizacoes/{org_id}/usuarios", response_model=list[UsuarioExternoOut])
def listar_usuarios_externos(
    org_id: int,
    db: Session = Depends(get_db),
    _: PermissionService = Depends(exige_admin),
):
    _organizacao_ou_404(db, org_id)
    return db.query(User).filter(
        User.organizacao_externa_id == org_id
    ).order_by(User.username).all()


@router.post("/organizacoes/{org_id}/usuarios", response_model=UsuarioExternoOut,
             status_code=201)
def criar_usuario_externo(
    org_id: int,
    data: UsuarioExternoIn,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(exige_admin),
):
    """Cria um usuário já confinado à organização.

    `role` fica em `user` e não é parâmetro: um usuário externo não escolhe
    papel. Ainda que alguém grave `admin` direto no banco, o confinamento o
    ignora — ver `PermissionService.is_admin`.
    """
    org = _organizacao_ou_404(db, org_id)
    if db.query(User).filter(User.username == data.username).first():
        raise HTTPException(400, "Username já existe")
    if db.query(User).filter(User.email == data.email).first():
        raise HTTPException(400, "Email já existe")

    user = User(
        username=data.username, email=data.email,
        hashed_password=hash_password(data.password),
        role="user", organizacao_externa_id=org.id,
        departamento=data.departamento or org.nome, cargo=data.cargo,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    registrar(db, Action.CRIACAO, user=perms.user, entity_type="usuario",
              entity_id=user.id,
              after={"username": user.username, "organizacao_externa_id": org.id})
    return user


@router.delete("/organizacoes/{org_id}/usuarios/{user_id}",
               response_model=schemas_legado.OkOut)
def desvincular_usuario(
    org_id: int,
    user_id: int,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(exige_admin),
):
    """Tira o usuário da organização e o desativa.

    Apenas soltar o vínculo transformaria um externo num usuário interno sem
    confinamento — o oposto do pretendido. Quem sai de um fornecedor não vira
    funcionário da casa.
    """
    user = db.query(User).filter(
        User.id == user_id, User.organizacao_externa_id == org_id
    ).first()
    if user is None:
        raise HTTPException(404, "Usuário não encontrado nesta organização")
    user.organizacao_externa_id = None
    user.is_active = False
    db.commit()
    registrar(db, Action.EDICAO, user=perms.user, entity_type="usuario",
              entity_id=user.id, before={"organizacao_externa_id": org_id},
              after={"organizacao_externa_id": None, "is_active": False})
    return {"ok": True}


__all__ = ["router"]
