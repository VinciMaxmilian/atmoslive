"""API das feature flags (FASE 96).

| Operação | Exige |
|---|---|
| `GET /flags` — o mapa {chave: ligada} para MIM | autenticado |
| `GET /flags/catalogo` — catálogo com o estado gravado | admin |
| `PUT /flags/{chave}` — liga/desliga e define o público | admin |

Ligar e desligar funcionalidade é decisão da instalação inteira, por isso é
admin (como a própria ACL), e não uma permissão delegável por projeto.
"""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.auth.deps import get_current_user
from indoc.flags import service
from indoc.flags.catalogo import CATALOGO
from indoc.flags.models import FeatureFlag
from indoc.permissions.deps import exige_admin
from indoc.permissions.models import Grupo, Perfil
from indoc.permissions.service import PermissionService
from indoc.users.models import User

router = APIRouter(prefix="/flags", tags=["flags"])


class FlagIn(BaseModel):
    habilitada: bool
    perfis: list[int] = Field(default_factory=list, max_length=200)
    grupos: list[int] = Field(default_factory=list, max_length=200)
    usuarios: list[int] = Field(default_factory=list, max_length=500)
    observacao: Optional[str] = Field(default=None, max_length=2000)


class FlagOut(BaseModel):
    chave: str
    nome: str
    descricao: str
    efeito: str
    padrao: bool
    # `configurada=False`: nunca mexida, vale o padrão do catálogo.
    configurada: bool
    habilitada: bool
    perfis: list[int] = []
    grupos: list[int] = []
    usuarios: list[int] = []
    observacao: Optional[str] = None
    atualizado_em: Optional[datetime] = None
    atualizado_por: Optional[str] = None


def _foto(f: Optional[FeatureFlag]) -> Optional[dict]:
    if f is None:
        return None
    return {"habilitada": f.habilitada, "perfis": f.perfis_json or [],
            "grupos": f.grupos_json or [], "usuarios": f.usuarios_json or [],
            "observacao": f.observacao}


def _out(db: Session, chave: str, f: Optional[FeatureFlag]) -> dict:
    func = CATALOGO[chave]
    autor = None
    if f is not None and f.atualizado_por_id:
        u = db.get(User, f.atualizado_por_id)
        autor = u.username if u else None
    return {
        "chave": chave, "nome": func.nome, "descricao": func.descricao,
        "efeito": func.efeito, "padrao": func.padrao,
        "configurada": f is not None,
        "habilitada": f.habilitada if f is not None else func.padrao,
        "perfis": (f.perfis_json or []) if f else [],
        "grupos": (f.grupos_json or []) if f else [],
        "usuarios": (f.usuarios_json or []) if f else [],
        "observacao": f.observacao if f else None,
        "atualizado_em": f.atualizado_em if f else None,
        "atualizado_por": autor,
    }


def _validar_ids(db: Session, modelo, ids: list[int], rotulo: str) -> list[int]:
    ids = sorted(set(ids))
    if not ids:
        return []
    achados = {i for (i,) in db.query(modelo.id).filter(modelo.id.in_(ids)).all()}
    faltam = [i for i in ids if i not in achados]
    if faltam:
        raise HTTPException(400, f"{rotulo} inexistente(s): {faltam}")
    return ids


@router.get("", response_model=dict[str, bool])
def minhas_flags(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """O que a interface usa para esconder menu e rota. Esconder é
    conveniência: quem barra de verdade é o guard `exige_flag` no servidor."""
    return service.mapa(db, user)


@router.get("/catalogo", response_model=list[FlagOut])
def catalogo(db: Session = Depends(get_db), _: PermissionService = Depends(exige_admin)):
    gravadas = {f.chave: f for f in db.query(FeatureFlag).all()}
    return [_out(db, chave, gravadas.get(chave)) for chave in CATALOGO]


@router.put("/{chave}", response_model=FlagOut)
def definir(chave: str, data: FlagIn, db: Session = Depends(get_db),
            perms: PermissionService = Depends(exige_admin)):
    if chave not in CATALOGO:
        raise HTTPException(404, "Funcionalidade fora do catálogo")
    perfis = _validar_ids(db, Perfil, data.perfis, "Perfil")
    grupos = _validar_ids(db, Grupo, data.grupos, "Grupo")
    usuarios = _validar_ids(db, User, data.usuarios, "Usuário")

    f = db.query(FeatureFlag).filter(FeatureFlag.chave == chave).first()
    antes = _foto(f)
    if f is None:
        f = FeatureFlag(chave=chave)
        db.add(f)
    f.habilitada = data.habilitada
    f.perfis_json = perfis or None
    f.grupos_json = grupos or None
    f.usuarios_json = usuarios or None
    f.observacao = data.observacao
    f.atualizado_por_id = perms.user.id
    db.flush()
    registrar(db, Action.CONFIGURACAO, user=perms.user, entity_type="feature_flag",
              entity_id=f.id, before=antes, after=_foto(f),
              metadata={"chave": chave}, commit=False)
    db.commit()
    db.refresh(f)
    return _out(db, chave, f)


__all__ = ["router"]
