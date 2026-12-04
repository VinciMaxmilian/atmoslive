"""Caixa de entrada e delegação (FASES 14 e 15)."""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session, joinedload

import config
import schemas as schemas_legado
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.auth.deps import get_current_user, is_admin
from indoc.collab import notificacoes
from indoc.core.time import utcnow
from indoc.inbox import service
from indoc.inbox.models import Delegacao
from indoc.users.models import User

router = APIRouter(tags=["tarefas"])


# ────────────────────────── schemas ──────────────────────────

class ItemCaixaOut(BaseModel):
    documento_id: int
    codigo: str
    nome: str
    projeto: Optional[str] = None
    projeto_id: Optional[int] = None
    disciplina: Optional[str] = None
    atividade_id: Optional[int] = None
    atividade: Optional[str] = None
    tipo_atividade: Optional[str] = None
    responsavel: Optional[str] = None
    revisao_indice: Optional[int] = None
    vence_em: Optional[datetime] = None
    situacao_prazo: str
    horas_restantes: Optional[float] = None


class PaginaCaixaOut(BaseModel):
    total: int
    skip: int
    limit: int
    itens: list[ItemCaixaOut]


class ContagensOut(BaseModel):
    contagens: dict[str, int]
    categorias: list[str] = list(service.CATEGORIAS)


class DelegacaoCreate(BaseModel):
    delegado_id: int
    titular_id: Optional[int] = None  # admin pode delegar por outro
    atividade_id: Optional[int] = None
    documento_id: Optional[int] = None
    inicio: Optional[datetime] = None
    fim: Optional[datetime] = None
    motivo: Optional[str] = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _periodo_coerente(self):
        if self.inicio and self.fim and self.fim <= self.inicio:
            raise ValueError("o fim da delegação precisa ser depois do início")
        return self


class DelegacaoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    titular_id: int
    titular: Optional[str] = None
    delegado_id: int
    delegado: Optional[str] = None
    atividade_id: Optional[int] = None
    documento_id: Optional[int] = None
    inicio: datetime
    fim: Optional[datetime] = None
    motivo: Optional[str] = None
    ativa: bool
    vigente: bool = False
    revogada_em: Optional[datetime] = None


# ────────────────────────── caixa de entrada ──────────────────────────

@router.get("/tarefas", response_model=PaginaCaixaOut)
def caixa_de_entrada(
    categoria: str = Query(service.Categoria.MINHAS.value),
    projeto_id: Optional[int] = None,
    disciplina_id: Optional[int] = None,
    atividade_id: Optional[int] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(config.DEFAULT_PAGE_SIZE, ge=1, le=config.MAX_PAGE_SIZE),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """O que está esperando por mim.

    A tarefa não é uma tabela: é a interseção de "documento parado numa
    atividade" com "essa atividade é sua". Ver `indoc/inbox/service.py`.
    """
    if categoria not in service.CATEGORIAS:
        raise HTTPException(
            400, f"Categoria inválida. Use uma de {list(service.CATEGORIAS)}"
        )
    return service.consultar(
        db, user, categoria, projeto_id=projeto_id, disciplina_id=disciplina_id,
        atividade_id=atividade_id, skip=skip, limit=limit,
    )


@router.get("/tarefas/contagens", response_model=ContagensOut)
def contagens(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Badges das abas."""
    return {"contagens": service.contagens(db, user)}


# ────────────────────────── delegação ──────────────────────────

def _delegacao_out(d: Delegacao) -> dict:
    return {
        "id": d.id,
        "titular_id": d.titular_id,
        "titular": d.titular.username if d.titular else None,
        "delegado_id": d.delegado_id,
        "delegado": d.delegado.username if d.delegado else None,
        "atividade_id": d.atividade_id,
        "documento_id": d.documento_id,
        "inicio": d.inicio,
        "fim": d.fim,
        "motivo": d.motivo,
        "ativa": d.ativa,
        "vigente": d.vigente(),
        "revogada_em": d.revogada_em,
    }


@router.get("/delegacoes", response_model=list[DelegacaoOut])
def listar_delegacoes(
    incluir_encerradas: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """As minhas: as que eu concedi e as que recebi.

    Admin vê todas — é quem precisa auditar quem estava agindo por quem.
    """
    q = db.query(Delegacao).options(
        joinedload(Delegacao.titular), joinedload(Delegacao.delegado)
    )
    if not is_admin(user):
        q = q.filter(
            (Delegacao.titular_id == user.id) | (Delegacao.delegado_id == user.id)
        )
    if not incluir_encerradas:
        q = q.filter(Delegacao.ativa.is_(True), Delegacao.revogada_em.is_(None))
    return [_delegacao_out(d) for d in q.order_by(Delegacao.inicio.desc()).all()]


@router.post("/delegacoes", response_model=DelegacaoOut, status_code=201)
def delegar(
    data: DelegacaoCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Delega as minhas atividades a outra pessoa.

    Delegar **não** transfere a responsabilidade: o titular continua
    respondendo, e a delegação inteira fica na auditoria.

    Só admin delega em nome de terceiro — senão qualquer um daria a si mesmo
    poder de agir pelos outros.
    """
    titular_id = data.titular_id or user.id
    if titular_id != user.id and not is_admin(user):
        raise HTTPException(403, "Só admin pode delegar em nome de outro usuário")

    if data.delegado_id == titular_id:
        raise HTTPException(400, "Não faz sentido delegar para si mesmo")

    for campo, uid in (("titular", titular_id), ("delegado", data.delegado_id)):
        alvo = db.query(User).filter(User.id == uid, User.is_active.is_(True)).first()
        if not alvo:
            raise HTTPException(400, f"Usuário {campo} não encontrado ou inativo")

    delegacao = Delegacao(
        titular_id=titular_id,
        delegado_id=data.delegado_id,
        atividade_id=data.atividade_id,
        documento_id=data.documento_id,
        inicio=data.inicio or utcnow(),
        fim=data.fim,
        motivo=data.motivo,
        criada_por_id=user.id,
    )
    db.add(delegacao)
    db.commit()
    db.refresh(delegacao)

    notificacoes.notificar_delegacao(db, delegacao, user)
    registrar(
        db, Action.CRIACAO, user=user, entity_type="delegacao",
        entity_id=delegacao.id, document_id=data.documento_id,
        after={
            "titular_id": titular_id, "delegado_id": data.delegado_id,
            "atividade_id": data.atividade_id, "documento_id": data.documento_id,
            "inicio": delegacao.inicio, "fim": delegacao.fim,
            "motivo": data.motivo,
        },
    )
    return _delegacao_out(delegacao)


@router.delete("/delegacoes/{delegacao_id}", response_model=schemas_legado.OkOut)
def revogar(
    delegacao_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Encerra a delegação. A linha permanece — é evidência de quem podia agir."""
    delegacao = db.query(Delegacao).filter(Delegacao.id == delegacao_id).first()
    if not delegacao:
        raise HTTPException(404, "Delegação não encontrada")
    if delegacao.titular_id != user.id and not is_admin(user):
        raise HTTPException(403, "Só o titular ou um admin pode revogar")

    delegacao.ativa = False
    delegacao.revogada_em = utcnow()
    db.commit()

    registrar(db, Action.EXCLUSAO, user=user, entity_type="delegacao",
              entity_id=delegacao_id,
              before={"titular_id": delegacao.titular_id,
                      "delegado_id": delegacao.delegado_id},
              metadata={"operacao": "revogacao"})
    return {"ok": True}
