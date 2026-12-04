"""API de retenção (FASE 39). Tudo exige `manage_metadata` global."""
from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload

from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.documents.lixeira import ExclusaoRecusada
from indoc.permissions.constants import Permission
from indoc.permissions.deps import exige
from indoc.retention import service
from indoc.retention.models import Destino, Gatilho, PendenciaRetencao, PoliticaRetencao
from indoc.taxonomy.constants import SLUG_CATEGORIA, SLUG_TIPO_DOCUMENTAL
from indoc.taxonomy.service import validar_item

router = APIRouter(prefix="/retencao", tags=["retencao"])
_admin = exige(Permission.MANAGE_METADATA)


class PoliticaIn(BaseModel):
    nome: str = Field(min_length=2, max_length=200)
    descricao: Optional[str] = None
    projeto_id: Optional[int] = None
    tipo_documental_id: Optional[int] = None
    categoria_id: Optional[int] = None
    prazo_meses: int = Field(ge=0, le=1200)
    gatilho: str = Gatilho.STATUS_FINAL.value
    destino: str = Destino.REVISAR.value
    ativo: bool = True


class PoliticaOut(PoliticaIn):
    id: int
    tipo_documental: Optional[str] = None
    categoria: Optional[str] = None
    projeto: Optional[str] = None


class DecisaoIn(BaseModel):
    decisao: str
    justificativa: str = Field(min_length=3, max_length=2000)
    nova_avaliacao_em: Optional[date] = None


class PendenciaOut(BaseModel):
    id: int
    documento_id: int
    codigo: Optional[str] = None
    titulo: Optional[str] = None
    politica_id: int
    politica: Optional[str] = None
    data_base: date
    vence_em: date
    destino: str
    status: str
    criada_em: datetime
    decidida_em: Optional[datetime] = None
    decidida_por: Optional[str] = None
    justificativa: Optional[str] = None
    nova_avaliacao_em: Optional[date] = None


def _politica_out(p: PoliticaRetencao) -> dict:
    return {
        **{c: getattr(p, c) for c in PoliticaIn.model_fields},
        "id": p.id,
        "tipo_documental": p.tipo_documental.nome if p.tipo_documental else None,
        "categoria": p.categoria.nome if p.categoria else None,
        "projeto": p.projeto.nome if p.projeto else None,
    }


def _pendencia_out(p: PendenciaRetencao) -> dict:
    return {
        "id": p.id, "documento_id": p.documento_id, "codigo": p.codigo, "titulo": p.titulo,
        "politica_id": p.politica_id, "politica": p.politica.nome if p.politica else None,
        "data_base": p.data_base, "vence_em": p.vence_em, "destino": p.destino,
        "status": p.status, "criada_em": p.criada_em, "decidida_em": p.decidida_em,
        "decidida_por": p.decidida_por.username if p.decidida_por else None,
        "justificativa": p.justificativa, "nova_avaliacao_em": p.nova_avaliacao_em,
    }


def _validar(db: Session, data: PoliticaIn) -> None:
    if data.gatilho not in {g.value for g in Gatilho}:
        raise HTTPException(400, f"Gatilho inválido. Use um de {[g.value for g in Gatilho]}")
    if data.destino not in {d.value for d in Destino}:
        raise HTTPException(400, f"Destino inválido. Use um de {[d.value for d in Destino]}")
    try:
        validar_item(db, data.tipo_documental_id, SLUG_TIPO_DOCUMENTAL)
        validar_item(db, data.categoria_id, SLUG_CATEGORIA)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@router.get("/politicas", response_model=list[PoliticaOut])
def listar_politicas(db: Session = Depends(get_db), _=Depends(_admin)):
    return [_politica_out(p) for p in db.query(PoliticaRetencao).order_by(PoliticaRetencao.id)]


@router.post("/politicas", response_model=PoliticaOut, status_code=201)
def criar_politica(data: PoliticaIn, db: Session = Depends(get_db), perms=Depends(_admin)):
    _validar(db, data)
    p = PoliticaRetencao(**data.model_dump(), created_by_id=perms.user.id)
    db.add(p)
    db.commit()
    db.refresh(p)
    registrar(db, Action.CRIACAO, user=perms.user, entity_type="politica_retencao",
              entity_id=p.id, after=data.model_dump())
    return _politica_out(p)


@router.put("/politicas/{politica_id}", response_model=PoliticaOut)
def atualizar_politica(politica_id: int, data: PoliticaIn, db: Session = Depends(get_db),
                       perms=Depends(_admin)):
    """Mudar a política não muda pendência já criada — o destino foi copiado nela."""
    p = db.query(PoliticaRetencao).filter(PoliticaRetencao.id == politica_id).first()
    if p is None:
        raise HTTPException(404, "Política não encontrada")
    _validar(db, data)
    antes = {c: getattr(p, c) for c in PoliticaIn.model_fields}
    for campo, valor in data.model_dump().items():
        setattr(p, campo, valor)
    db.commit()
    db.refresh(p)
    registrar(db, Action.EDICAO, user=perms.user, entity_type="politica_retencao",
              entity_id=p.id, before=antes, after=data.model_dump())
    return _politica_out(p)


@router.post("/varrer")
def varrer(db: Session = Depends(get_db), perms=Depends(_admin)):
    """Roda a varredura agora (o Celery beat roda sozinho todo dia)."""
    criadas = service.varrer(db)
    registrar(db, Action.EDICAO, user=perms.user, entity_type="retencao",
              metadata={"operacao": "varredura", "pendencias_criadas": criadas})
    return {"pendencias_criadas": criadas}


@router.get("/pendencias", response_model=list[PendenciaOut])
def listar_pendencias(status: Optional[str] = "pendente", db: Session = Depends(get_db),
                      _=Depends(_admin)):
    q = db.query(PendenciaRetencao).options(
        joinedload(PendenciaRetencao.politica), joinedload(PendenciaRetencao.decidida_por))
    if status:
        q = q.filter(PendenciaRetencao.status == status)
    return [_pendencia_out(p) for p in q.order_by(PendenciaRetencao.vence_em).limit(1000)]


@router.post("/pendencias/{pendencia_id}/decidir", response_model=PendenciaOut)
def decidir(pendencia_id: int, data: DecisaoIn, db: Session = Depends(get_db),
            perms=Depends(_admin)):
    """Decisão humana. "Eliminar" manda à lixeira — reversível e auditado."""
    p = db.query(PendenciaRetencao).options(joinedload(PendenciaRetencao.politica)) \
        .filter(PendenciaRetencao.id == pendencia_id).first()
    if p is None:
        raise HTTPException(404, "Pendência não encontrada")
    try:
        service.decidir(db, p, data.decisao, perms.user, data.justificativa,
                        data.nova_avaliacao_em)
    except (service.DecisaoRecusada, ExclusaoRecusada) as e:
        raise HTTPException(400, str(e)) from None
    db.commit()
    db.refresh(p)
    registrar(db, Action.EDICAO, user=perms.user, entity_type="pendencia_retencao",
              entity_id=p.id, document_id=p.documento_id,
              after={"status": p.status, "justificativa": p.justificativa},
              metadata={"operacao": "decisao_de_retencao", "decisao": data.decisao})
    if data.decisao == "eliminar":
        registrar(db, Action.EXCLUSAO, user=perms.user, entity_type="documento",
                  entity_id=p.documento_id, document_id=p.documento_id,
                  metadata={"operacao": "lixeira", "origem": "retencao", "pendencia": p.id})
    return _pendencia_out(p)


__all__ = ["router"]
