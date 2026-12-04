"""Baseline de planejamento (FASE 21).

Repare no que **não** existe aqui: não há `PUT /baselines/{id}` nem
`DELETE`. O plano diz "nunca sobrescrever baseline", e a forma de garantir isso
não é lembrar de não fazê-lo — é não haver por onde.

Reprogramar é `POST /baselines` de novo: nasce a versão seguinte, a anterior
perde a vigência e continua inteira.
"""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session, joinedload

from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.documents.models import Documento
from indoc.permissions.constants import Permission
from indoc.permissions.deps import get_permissions
from indoc.permissions.service import PermissionService, filtrar_por_projetos
from indoc.permissions.service import projeto as rec_projeto
from indoc.planning import service
from indoc.planning.models import Baseline

router = APIRouter(tags=["planejamento"])


# ────────────────────────── schemas ──────────────────────────

class BaselineCreate(BaseModel):
    nome: str = Field(min_length=1, max_length=200)
    projeto_id: Optional[int] = None
    justificativa: Optional[str] = None


class BaselineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nome: str
    projeto_id: Optional[int] = None
    projeto: Optional[str] = None
    versao: int
    tipo: str
    origem_id: Optional[int] = None
    justificativa: Optional[str] = None
    vigente: bool
    total_itens: int = 0
    created_at: Optional[object] = None
    created_by: Optional[str] = None


class ItemBaselineOut(BaseModel):
    documento_id: int
    codigo: Optional[str] = None
    titulo: Optional[str] = None
    disciplina: Optional[str] = None
    data_prevista: Optional[date] = None
    data_aprovacao_prevista: Optional[date] = None


class SituacaoOut(BaseModel):
    documento_id: int
    codigo: Optional[str] = None
    titulo: Optional[str] = None
    data_prevista_baseline: Optional[date] = None
    data_prevista: Optional[date] = None
    data_real: Optional[date] = None
    data_aprovacao_prevista: Optional[date] = None
    data_aprovacao_real: Optional[date] = None
    dias_atraso: Optional[int] = None
    dias_desvio: Optional[int] = None
    na_baseline: bool = False


class DatasUpdate(BaseModel):
    """Previsão ATUAL e datas de aprovação. A baseline não entra aqui."""

    data_prevista: Optional[date] = None
    data_real: Optional[date] = None
    data_aprovacao_prevista: Optional[date] = None
    data_aprovacao_real: Optional[date] = None


# ────────────────────────── apoio ──────────────────────────

def _baseline_out(db: Session, b: Baseline) -> dict:
    from indoc.planning.models import BaselineItem

    return {
        "id": b.id, "nome": b.nome, "projeto_id": b.projeto_id,
        "projeto": b.projeto.nome if b.projeto else None,
        "versao": b.versao, "tipo": b.tipo, "origem_id": b.origem_id,
        "justificativa": b.justificativa, "vigente": b.vigente,
        "total_itens": db.query(BaselineItem).filter(
            BaselineItem.baseline_id == b.id
        ).count(),
        "created_at": b.created_at,
        "created_by": b.created_by.username if b.created_by else None,
    }


def _baseline_ou_404(db: Session, baseline_id: int, perms: PermissionService) -> Baseline:
    b = db.query(Baseline).options(joinedload(Baseline.projeto)).filter(
        Baseline.id == baseline_id
    ).first()
    if b is None:
        raise HTTPException(404, "Baseline não encontrada")
    if b.projeto_id is not None:
        perms.exigir(Permission.READ, rec_projeto(b.projeto_id))
    return b


# ────────────────────────── endpoints ──────────────────────────

@router.get("/baselines", response_model=list[BaselineOut])
def listar(
    projeto_id: Optional[int] = None,
    apenas_vigentes: bool = False,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Baselines dos projetos que o usuário pode ler.

    As não vigentes continuam na lista: a pergunta "atrasou em relação a qual
    plano" só tem resposta se as versões anteriores estiverem visíveis.
    """
    q = db.query(Baseline).options(
        joinedload(Baseline.projeto), joinedload(Baseline.created_by)
    )
    if projeto_id:
        q = q.filter(Baseline.projeto_id == projeto_id)
    if apenas_vigentes:
        q = q.filter(Baseline.vigente.is_(True))

    visiveis = perms.projetos_legiveis(Permission.READ)
    if visiveis is not None:
        # A baseline global (`projeto_id` nulo) é visível a quem enxerga
        # qualquer projeto — ela é a rede de todos eles.
        q = q.filter(
            Baseline.projeto_id.in_(visiveis) | Baseline.projeto_id.is_(None)
        ) if visiveis else q.filter(Baseline.projeto_id.is_(None))

    return [
        _baseline_out(db, b)
        for b in q.order_by(Baseline.projeto_id, Baseline.versao.desc()).all()
    ]


@router.post("/baselines", response_model=BaselineOut, status_code=201)
def criar_baseline(
    data: BaselineCreate,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Congela o planejamento atual como baseline.

    Exige `manage_metadata`: definir a referência contra a qual o projeto
    inteiro será medido é decisão de controle documental, não de quem edita um
    documento.

    Criar de novo para o mesmo projeto **não** sobrescreve: nasce a versão
    seguinte e a anterior perde só a vigência.
    """
    if data.projeto_id is not None:
        perms.exigir(Permission.MANAGE_METADATA, rec_projeto(data.projeto_id))
    else:
        perms.exigir(Permission.MANAGE_METADATA)

    q = db.query(Documento).options(joinedload(Documento.disciplina))
    if data.projeto_id is not None:
        q = q.filter(Documento.projeto_id == data.projeto_id)
    q = filtrar_por_projetos(q, Documento.projeto_id, perms)
    documentos = q.all()

    if not documentos:
        raise HTTPException(
            400, "Não há documentos para congelar — uma baseline vazia não "
                 "serviria de referência a nada"
        )

    nova = service.criar(
        db, data.nome, data.projeto_id, perms.user, documentos, data.justificativa
    )
    db.commit()
    db.refresh(nova)

    registrar(db, Action.CRIACAO, user=perms.user, entity_type="baseline",
              entity_id=nova.id, project_id=data.projeto_id,
              after={"nome": nova.nome, "versao": nova.versao,
                     "itens": len(documentos), "tipo": nova.tipo})
    return _baseline_out(db, nova)


@router.get("/baselines/{baseline_id}", response_model=list[ItemBaselineOut])
def itens(
    baseline_id: int,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """O planejamento congelado, exatamente como estava."""
    b = _baseline_ou_404(db, baseline_id, perms)
    return [
        {
            "documento_id": i.documento_id, "codigo": i.codigo, "titulo": i.titulo,
            "disciplina": i.disciplina, "data_prevista": i.data_prevista,
            "data_aprovacao_prevista": i.data_aprovacao_prevista,
        }
        for i in b.itens
    ]


@router.get("/planejamento", response_model=list[SituacaoOut])
def planejamento(
    projeto_id: Optional[int] = None,
    apenas_com_desvio: bool = False,
    baseline_id: Optional[int] = None,
    limit: int = Query(500, ge=1, le=5000),
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Atraso, adiantamento e desvio, lado a lado.

    Os três vêm separados de propósito. Um "desvio total" que somasse atraso e
    desvio esconderia qual dos dois está acontecendo — e são problemas de
    naturezas diferentes: um é execução, o outro é planejamento.

    `baseline_id` permite medir contra uma versão anterior: a pergunta da obra
    costuma ser "atrasou em relação a qual plano".
    """
    referencia = (
        _baseline_ou_404(db, baseline_id, perms) if baseline_id
        else service.baseline_vigente(db, projeto_id)
    )
    mapa = service.mapa_da_baseline(db, referencia)

    q = db.query(Documento)
    if projeto_id:
        q = q.filter(Documento.projeto_id == projeto_id)
    q = filtrar_por_projetos(q, Documento.projeto_id, perms)
    documentos = q.order_by(Documento.codigo).limit(limit).all()

    linhas = []
    for doc in documentos:
        situacao = service.situacao(doc, mapa.get(doc.id))
        if apenas_com_desvio and not situacao["dias_desvio"]:
            continue
        linhas.append({
            "documento_id": doc.id, "codigo": doc.codigo, "titulo": doc.nome,
            **situacao,
        })
    return linhas


@router.put("/documentos/{doc_id}/planejamento", response_model=SituacaoOut)
def atualizar_datas(
    doc_id: int,
    data: DatasUpdate,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Atualiza a previsão ATUAL e as datas de aprovação.

    A baseline não é tocada por aqui — nem por engano: ela não tem coluna neste
    documento. Mover a previsão atual afasta o documento da baseline, e é assim
    que o desvio aparece, em vez de a mudança sumir.
    """
    from indoc.permissions.service import documento as rec_documento

    perms.exigir(Permission.UPDATE, rec_documento(doc_id))
    doc = db.query(Documento).filter(Documento.id == doc_id).first()
    if doc is None:
        raise HTTPException(404, "Documento não encontrado")

    mudancas = data.model_dump(exclude_unset=True)
    antes = {campo: getattr(doc, campo) for campo in mudancas}
    for campo, valor in mudancas.items():
        setattr(doc, campo, valor)
    db.commit()
    db.refresh(doc)

    registrar(db, Action.ALTERACAO_METADATA, user=perms.user,
              entity_type="documento", entity_id=doc.id, document_id=doc.id,
              project_id=doc.projeto_id,
              before={k: str(v) for k, v in antes.items()},
              after={k: str(v) for k, v in mudancas.items()})

    referencia = service.baseline_vigente(db, doc.projeto_id)
    item = service.mapa_da_baseline(db, referencia).get(doc.id)
    return {"documento_id": doc.id, "codigo": doc.codigo, "titulo": doc.nome,
            **service.situacao(doc, item)}


__all__ = ["router"]
