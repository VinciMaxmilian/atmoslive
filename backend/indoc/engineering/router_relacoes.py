"""API de relacionamento entre documentos (FASE 50).

| operação | exige |
|---|---|
| listar relações / grafo | `read` no documento (e cada vizinho só se legível) |
| criar relação | `manage_metadata` na origem e `read` no destino |
| criar `substitui` | `manage_metadata` nos DOIS — o status do destino muda |
| remover relação | `manage_metadata` na origem |
"""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.engineering import relacoes
from indoc.engineering.comum import doc_ou_404
from indoc.engineering.models import DocumentRelation, TipoRelacao
from indoc.permissions.constants import Permission
from indoc.permissions.deps import get_permissions
from indoc.permissions.service import PermissionService
from indoc.permissions.service import documento as rec_documento

router = APIRouter(prefix="/engenharia", tags=["engenharia: relações"])


class RelacaoIn(BaseModel):
    destino_id: int
    tipo: str = Field(min_length=3, max_length=20)
    observacao: Optional[str] = Field(default=None, max_length=2000)


class DocRef(BaseModel):
    id: int
    codigo: str
    titulo: str
    status_documental: Optional[str] = None
    revisao: Optional[str] = None
    projeto_id: Optional[int] = None


class RelacaoOut(BaseModel):
    id: Optional[int] = None          # nulo nas derivadas (substitui)
    tipo: str
    origem_id: int
    destino_id: int
    derivada: bool
    direcao: str
    rotulo: str
    observacao: Optional[str] = None
    criada_em: Optional[datetime] = None
    criada_por: Optional[str] = None
    documento: DocRef


@router.get("/relacoes/tipos")
def tipos():
    """Catálogo: rótulo, rótulo inverso, se é simétrica e se é derivada."""
    return relacoes.catalogo()


@router.get("/documentos/{doc_id}/relacoes", response_model=list[RelacaoOut])
def listar(doc_id: int, db: Session = Depends(get_db),
           perms: PermissionService = Depends(get_permissions)):
    perms.exigir(Permission.READ, rec_documento(doc_id))
    doc_ou_404(db, doc_id)
    return relacoes.listar(db, doc_id, perms)


@router.get("/documentos/{doc_id}/grafo")
def grafo(doc_id: int, profundidade: int = Query(2, ge=1, le=relacoes.MAX_PROFUNDIDADE),
          tipos: Optional[str] = Query(None, description="tipos separados por vírgula"),
          db: Session = Depends(get_db), perms: PermissionService = Depends(get_permissions)):
    """Vizinhança do documento para navegação gráfica, só com o que é legível."""
    perms.exigir(Permission.READ, rec_documento(doc_id))
    doc_ou_404(db, doc_id)
    filtro = None
    if tipos:
        filtro = {t.strip() for t in tipos.split(",") if t.strip()}
        invalidos = filtro - {t.value for t in TipoRelacao}
        if invalidos:
            raise HTTPException(400, f"Tipo(s) inválido(s): {sorted(invalidos)}")
    return relacoes.grafo(db, doc_id, perms, profundidade, filtro)


@router.post("/documentos/{doc_id}/relacoes", status_code=201)
def criar(doc_id: int, data: RelacaoIn, db: Session = Depends(get_db),
          perms: PermissionService = Depends(get_permissions)):
    perms.exigir(Permission.MANAGE_METADATA, rec_documento(doc_id))
    origem = doc_ou_404(db, doc_id)
    # Destino ilegível responde como inexistente: 403 confirmaria que existe.
    if not perms.pode(Permission.READ, rec_documento(data.destino_id)):
        raise HTTPException(404, "Documento de destino não encontrado")
    destino = doc_ou_404(db, data.destino_id)
    if data.tipo == TipoRelacao.SUBSTITUI.value:
        perms.exigir(Permission.MANAGE_METADATA, rec_documento(destino.id))

    try:
        aresta = relacoes.criar(
            db, origem, destino, data.tipo, perms.user, data.observacao,
            pode_ler=lambda i: perms.pode(Permission.READ, rec_documento(i)))
    except relacoes.RelacaoRecusada as e:
        db.rollback()
        raise HTTPException(400, str(e)) from None
    db.commit()

    if aresta["derivada"]:
        # Mesma trilha do ciclo de vida: é ele que mudou.
        registrar(db, Action.ALTERACAO_METADATA, user=perms.user, entity_type="documento",
                  entity_id=destino.id, project_id=destino.projeto_id, document_id=destino.id,
                  before=aresta["ciclo"]["antes"], after=aresta["ciclo"]["depois"],
                  metadata={"operacao": "ciclo_de_vida", "via": "relacao_substitui"})
    else:
        registrar(db, Action.CRIACAO, user=perms.user, entity_type="documento_relacao",
                  entity_id=aresta["id"], project_id=origem.projeto_id, document_id=origem.id,
                  after={k: aresta[k] for k in ("tipo", "origem_id", "destino_id", "observacao")})
    return {k: v for k, v in aresta.items() if k != "ciclo"}


@router.delete("/relacoes/{relacao_id}")
def remover(relacao_id: int, db: Session = Depends(get_db),
            perms: PermissionService = Depends(get_permissions)):
    rel = db.query(DocumentRelation).filter(DocumentRelation.id == relacao_id).first()
    if rel is None:
        raise HTTPException(404, "Relação não encontrada")
    perms.exigir(Permission.MANAGE_METADATA, rec_documento(rel.origem_id))
    antes = {"tipo": rel.tipo, "origem_id": rel.origem_id, "destino_id": rel.destino_id,
             "observacao": rel.observacao}
    projeto_id = rel.origem.projeto_id if rel.origem else None
    db.delete(rel)
    db.commit()
    registrar(db, Action.EXCLUSAO, user=perms.user, entity_type="documento_relacao",
              entity_id=relacao_id, project_id=projeto_id, document_id=antes["origem_id"],
              before=antes)
    return {"ok": True}


__all__ = ["router"]
