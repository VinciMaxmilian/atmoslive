"""API da lixeira (FASE 40).

| operação | exige |
|---|---|
| excluir documento | `delete` no documento + motivo |
| ver a lixeira | `delete` no projeto |
| restaurar | `delete` no projeto |

Na lixeira a permissão é conferida no PROJETO: o documento excluído não
concede nada a ninguém (ver `PermissionService.pode`), justamente para que
arquivo, prévia e download dele fiquem fechados.
"""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session, joinedload

import schemas as schemas_legado
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.documents import lixeira
from indoc.documents.models import Documento
from indoc.permissions.constants import Permission
from indoc.permissions.deps import get_permissions
from indoc.permissions.service import PermissionService
from indoc.permissions.service import documento as rec_documento
from indoc.permissions.service import projeto as rec_projeto

router = APIRouter(tags=["lixeira"])


class ExcluidoOut(BaseModel):
    id: int
    codigo: str
    titulo: str
    projeto_id: int
    projeto: Optional[str] = None
    excluido_em: datetime
    excluido_por: Optional[str] = None
    motivo_exclusao: Optional[str] = None


@router.delete("/documentos/{doc_id}", response_model=schemas_legado.OkOut)
def excluir(doc_id: int, motivo: str = Query(..., min_length=3, max_length=2000),
            db: Session = Depends(get_db),
            perms: PermissionService = Depends(get_permissions)):
    """Manda o documento para a lixeira. Nada é apagado."""
    perms.exigir(Permission.DELETE, rec_documento(doc_id))
    doc = db.query(Documento).filter(Documento.id == doc_id).first()
    if doc is None:
        raise HTTPException(404, "Documento não encontrado")
    try:
        lixeira.excluir(doc, perms.user, motivo)
    except lixeira.ExclusaoRecusada as e:
        raise HTTPException(400, str(e)) from None
    db.commit()
    registrar(db, Action.EXCLUSAO, user=perms.user, entity_type="documento",
              entity_id=doc.id, document_id=doc.id, project_id=doc.projeto_id,
              before={"codigo": doc.codigo, "titulo": doc.nome},
              metadata={"operacao": "lixeira", "motivo": motivo})
    return {"ok": True}


@router.get("/lixeira/documentos", response_model=list[ExcluidoOut])
def listar(projeto_id: Optional[int] = None, db: Session = Depends(get_db),
           perms: PermissionService = Depends(get_permissions)):
    q = db.query(Documento).execution_options(incluir_excluidos=True).options(
        joinedload(Documento.projeto)
    ).filter(Documento.excluido_em.isnot(None))
    if projeto_id:
        q = q.filter(Documento.projeto_id == projeto_id)
    projetos = perms.projetos_legiveis(Permission.DELETE)
    if projetos is not None:
        q = q.filter(Documento.projeto_id.in_(projetos)) if projetos else q.filter(False)

    from indoc.users.models import User
    nomes = dict(db.query(User.id, User.username).all())
    return [
        {"id": d.id, "codigo": d.codigo, "titulo": d.nome, "projeto_id": d.projeto_id,
         "projeto": d.projeto.nome if d.projeto else None, "excluido_em": d.excluido_em,
         "excluido_por": nomes.get(d.excluido_por_id), "motivo_exclusao": d.motivo_exclusao}
        for d in q.order_by(Documento.excluido_em.desc()).limit(500).all()
    ]


@router.post("/lixeira/documentos/{doc_id}/restaurar", response_model=schemas_legado.OkOut)
def restaurar(doc_id: int, db: Session = Depends(get_db),
              perms: PermissionService = Depends(get_permissions)):
    doc = lixeira.buscar_incluindo_excluidos(db, doc_id)
    if doc is None:
        raise HTTPException(404, "Documento não encontrado")
    perms.exigir(Permission.DELETE, rec_projeto(doc.projeto_id))
    try:
        antes = lixeira.restaurar(doc)
    except lixeira.ExclusaoRecusada as e:
        raise HTTPException(400, str(e)) from None
    db.commit()
    registrar(db, Action.EDICAO, user=perms.user, entity_type="documento",
              entity_id=doc.id, document_id=doc.id, project_id=doc.projeto_id,
              before=antes, after={"excluido_em": None},
              metadata={"operacao": "restauracao"})
    return {"ok": True}


__all__ = ["router"]
