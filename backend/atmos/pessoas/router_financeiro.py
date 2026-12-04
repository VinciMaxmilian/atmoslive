"""Lançamentos (contribuições, mensalidades, ofertas, despesas) e comunicados."""
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func

from atmos.pessoas import schemas as s
from atmos.pessoas.deps import Ctx, ctx
from atmos.pessoas.models import Comunicado, Encontro, Lancamento, Pessoa, Unidade
from atmos.plataforma.acesso import pode
from atmos.plataforma.permissoes import PESSOAS_CONFIGURAR, PESSOAS_FINANCEIRO
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.core.time import utcnow

router = APIRouter(prefix="/pessoas", tags=["pessoas-financeiro"])


def _fin(c: Ctx) -> None:
    if not pode(c.db, c.user, PESSOAS_FINANCEIRO):
        raise HTTPException(403, "Sem permissão: pessoas:financeiro")


def _lanc_out(c: Ctx, lanc: Lancamento) -> dict:
    nome = c.db.query(Pessoa.nome).filter(Pessoa.id == lanc.pessoa_id).scalar() if lanc.pessoa_id else None
    return {col.name: getattr(lanc, col.name) for col in Lancamento.__table__.columns} | {"pessoa_nome": nome}


def _filtrar(q, de, ate, unidade_id, pessoa_id, tipo, categoria):
    if de:
        q = q.filter(Lancamento.data >= de)
    if ate:
        q = q.filter(Lancamento.data <= ate)
    if unidade_id:
        q = q.filter(Lancamento.unidade_id == unidade_id)
    if pessoa_id:
        q = q.filter(Lancamento.pessoa_id == pessoa_id)
    if tipo:
        q = q.filter(Lancamento.tipo == tipo)
    if categoria:
        q = q.filter(Lancamento.categoria == categoria)
    return q


@router.get("/lancamentos", response_model=list[s.LancamentoOut])
def listar_lancamentos(c: Ctx = Depends(ctx), de: Optional[date] = None, ate: Optional[date] = None,
                       unidade_id: Optional[int] = None, pessoa_id: Optional[int] = None,
                       tipo: Optional[str] = None, categoria: Optional[str] = None,
                       skip: int = Query(0, ge=0), limit: int = Query(200, ge=1, le=2000)):
    _fin(c)
    q = _filtrar(c.db.query(Lancamento), de, ate, unidade_id, pessoa_id, tipo, categoria)
    return [_lanc_out(c, lanc) for lanc in q.order_by(Lancamento.data.desc(), Lancamento.id.desc())
            .offset(skip).limit(limit).all()]


@router.get("/lancamentos/resumo")
def resumo_lancamentos(c: Ctx = Depends(ctx), de: Optional[date] = None, ate: Optional[date] = None,
                       unidade_id: Optional[int] = None):
    _fin(c)
    q = _filtrar(c.db.query(Lancamento.tipo, Lancamento.categoria, func.sum(Lancamento.valor)),
                 de, ate, unidade_id, None, None, None)
    linhas = q.group_by(Lancamento.tipo, Lancamento.categoria).all()
    entradas = sum((Decimal(v or 0) for t, _, v in linhas if t == "entrada"), Decimal(0))
    saidas = sum((Decimal(v or 0) for t, _, v in linhas if t == "saida"), Decimal(0))
    return {
        "entradas": str(entradas), "saidas": str(saidas), "saldo": str(entradas - saidas),
        "por_categoria": [{"tipo": t, "categoria": cat, "total": str(Decimal(v or 0))}
                          for t, cat, v in linhas],
    }


@router.post("/lancamentos", response_model=s.LancamentoOut, status_code=201)
def criar_lancamento(data: s.LancamentoIn, c: Ctx = Depends(ctx)):
    _fin(c)
    for modelo, id_, nome in ((Pessoa, data.pessoa_id, "Pessoa"), (Unidade, data.unidade_id, "Unidade"),
                              (Encontro, data.encontro_id, "Encontro")):
        if id_ is not None and c.db.get(modelo, id_) is None:
            raise HTTPException(400, f"{nome} {id_} não existe")
    lanc = Lancamento(**data.model_dump(), criado_por_id=c.user.id)
    c.db.add(lanc)
    c.db.commit()
    c.db.refresh(lanc)
    registrar(c.db, Action.CRIACAO, user=c.user, entity_type="lancamento", entity_id=lanc.id,
              after=data.model_dump(mode="json"))
    return _lanc_out(c, lanc)


@router.delete("/lancamentos/{lancamento_id:int}", status_code=204)
def excluir_lancamento(lancamento_id: int, c: Ctx = Depends(ctx)):
    _fin(c)
    lanc = c.db.get(Lancamento, lancamento_id)
    if lanc is None:
        raise HTTPException(404, "Lançamento não encontrado")
    antes = _lanc_out(c, lanc)
    c.db.delete(lanc)
    c.db.commit()
    registrar(c.db, Action.EXCLUSAO, user=c.user, entity_type="lancamento", entity_id=lancamento_id,
              before={k: str(v) for k, v in antes.items()})


# ── comunicados ─────────────────────────────────────────────────────────

@router.get("/comunicados", response_model=list[s.ComunicadoOut])
def listar_comunicados(c: Ctx = Depends(ctx), status: Optional[str] = None):
    """Publicados para todos com acesso ao módulo; rascunhos só para quem configura."""
    c.exigir_leitura()
    q = c.db.query(Comunicado)
    if not pode(c.db, c.user, PESSOAS_CONFIGURAR):
        q = q.filter(Comunicado.status == "publicado")
    elif status:
        q = q.filter(Comunicado.status == status)
    return q.order_by(Comunicado.criado_em.desc()).limit(200).all()


def _gravar_comunicado(c: Ctx, com: Comunicado, data: s.ComunicadoIn) -> Comunicado:
    for k, v in data.model_dump().items():
        setattr(com, k, v)
    if data.status == "publicado" and com.publicado_em is None:
        com.publicado_em = utcnow()
    c.db.commit()
    c.db.refresh(com)
    return com


@router.post("/comunicados", response_model=s.ComunicadoOut, status_code=201)
def criar_comunicado(data: s.ComunicadoIn, c: Ctx = Depends(ctx)):
    if not pode(c.db, c.user, PESSOAS_CONFIGURAR):
        raise HTTPException(403, "Sem permissão: pessoas:configurar")
    com = Comunicado(autor_id=c.user.id, titulo=data.titulo, conteudo=data.conteudo)
    c.db.add(com)
    return _gravar_comunicado(c, com, data)


@router.put("/comunicados/{comunicado_id:int}", response_model=s.ComunicadoOut)
def atualizar_comunicado(comunicado_id: int, data: s.ComunicadoIn, c: Ctx = Depends(ctx)):
    if not pode(c.db, c.user, PESSOAS_CONFIGURAR):
        raise HTTPException(403, "Sem permissão: pessoas:configurar")
    com = c.db.get(Comunicado, comunicado_id)
    if com is None:
        raise HTTPException(404, "Comunicado não encontrado")
    return _gravar_comunicado(c, com, data)
