"""Encontros (reunião, culto, aula, assembleia) e lista de presença.

Quem tem `pessoas:editar` registra qualquer encontro; o responsável por uma
unidade ou grupo registra os encontros do seu recorte (a chamada da célula
feita pelo próprio líder, como no Irenio).
"""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func

from atmos.pessoas import schemas as s
from atmos.pessoas import service
from atmos.pessoas.deps import Ctx, ctx
from atmos.pessoas.escopo import lidera_encontro
from atmos.pessoas.models import Encontro, EncontroVisitante, GrupoPessoas, Pessoa, Presenca, Turma, Unidade

router = APIRouter(prefix="/pessoas/encontros", tags=["pessoas-encontros"])


def _out(c: Ctx, e: Encontro) -> dict:
    cont = dict(c.db.query(Presenca.status, func.count(Presenca.id)).filter(
        Presenca.encontro_id == e.id).group_by(Presenca.status).all())
    vis = c.db.query(func.count(EncontroVisitante.id)).filter(EncontroVisitante.encontro_id == e.id).scalar()
    return {col.name: getattr(e, col.name) for col in Encontro.__table__.columns} | {
        "presentes": cont.get("presente", 0), "ausentes": cont.get("ausente", 0),
        "justificados": cont.get("justificado", 0), "visitantes": vis}


def _pode_registrar(c: Ctx, e: Encontro) -> None:
    if c.escopo.pode_editar or lidera_encontro(c.escopo, e):
        return
    raise HTTPException(403, "Sem permissão para registrar este encontro")


def _obter(c: Ctx, encontro_id: int) -> Encontro:
    e = c.db.get(Encontro, encontro_id)
    if e is None or not (c.escopo.total or lidera_encontro(c.escopo, e)):
        raise HTTPException(404, "Encontro não encontrado")
    return e


def _validar(c: Ctx, data: s.EncontroIn) -> None:
    for modelo, id_, nome in ((Unidade, data.unidade_id, "Unidade"), (GrupoPessoas, data.grupo_id, "Grupo"),
                              (Turma, data.turma_id, "Turma")):
        if id_ is not None and c.db.get(modelo, id_) is None:
            raise HTTPException(400, f"{nome} {id_} não existe")


@router.get("", response_model=list[s.EncontroOut])
def listar(c: Ctx = Depends(ctx), unidade_id: Optional[int] = None, grupo_id: Optional[int] = None,
           turma_id: Optional[int] = None, de: Optional[date] = None, ate: Optional[date] = None,
           limit: int = Query(100, ge=1, le=1000)):
    c.exigir_leitura()
    q = c.db.query(Encontro)
    if not c.escopo.total:
        q = q.filter((Encontro.unidade_id.in_(c.escopo.unidades or {-1}))
                     | (Encontro.grupo_id.in_(c.escopo.grupos or {-1})))
    for col, val in ((Encontro.unidade_id, unidade_id), (Encontro.grupo_id, grupo_id),
                     (Encontro.turma_id, turma_id)):
        if val:
            q = q.filter(col == val)
    if de:
        q = q.filter(Encontro.data >= de)
    if ate:
        q = q.filter(Encontro.data <= ate)
    return [_out(c, e) for e in q.order_by(Encontro.data.desc()).limit(limit).all()]


@router.post("", response_model=s.EncontroOut, status_code=201)
def criar(data: s.EncontroIn, c: Ctx = Depends(ctx)):
    _validar(c, data)
    e = Encontro(**data.model_dump(), criado_por_id=c.user.id)
    _pode_registrar(c, e)
    c.db.add(e)
    c.db.commit()
    c.db.refresh(e)
    return _out(c, e)


@router.get("/{encontro_id:int}")
def detalhe(encontro_id: int, c: Ctx = Depends(ctx)):
    e = _obter(c, encontro_id)
    pres = c.db.query(Presenca, Pessoa).join(Pessoa, Pessoa.id == Presenca.pessoa_id).filter(
        Presenca.encontro_id == e.id).order_by(Pessoa.nome).all()
    vis = c.db.query(EncontroVisitante).filter_by(encontro_id=e.id).all()
    return _out(c, e) | {
        "presencas": [{"pessoa_id": p.id, "pessoa_nome": p.nome, "status": pr.status,
                       "observacao": pr.observacao} for pr, p in pres],
        "lista_visitantes": [{"id": v.id, "nome": v.nome, "telefone": v.telefone,
                              "observacao": v.observacao, "pessoa_id": v.pessoa_id} for v in vis],
    }


@router.put("/{encontro_id:int}", response_model=s.EncontroOut)
def atualizar(encontro_id: int, data: s.EncontroIn, c: Ctx = Depends(ctx)):
    e = _obter(c, encontro_id)
    _pode_registrar(c, e)
    _validar(c, data)
    for k, v in data.model_dump().items():
        setattr(e, k, v)
    _pode_registrar(c, e)   # a unidade nova também precisa ser dele
    c.db.commit()
    c.db.refresh(e)
    return _out(c, e)


@router.delete("/{encontro_id:int}", status_code=204)
def excluir(encontro_id: int, c: Ctx = Depends(ctx)):
    e = _obter(c, encontro_id)
    _pode_registrar(c, e)
    c.db.query(Presenca).filter_by(encontro_id=e.id).delete()
    c.db.query(EncontroVisitante).filter_by(encontro_id=e.id).delete()
    c.db.delete(e)
    c.db.commit()


@router.get("/{encontro_id:int}/sugestao-chamada")
def sugestao_chamada(encontro_id: int, c: Ctx = Depends(ctx)):
    """Quem deveria estar: pessoas ativas da unidade, membros do grupo ou matriculados da turma."""
    from atmos.pessoas.models import GrupoMembro, Matricula

    e = _obter(c, encontro_id)
    q = c.db.query(Pessoa).filter(Pessoa.excluido_em.is_(None), Pessoa.situacao == "ativo")
    if e.turma_id:
        q = q.filter(Pessoa.id.in_(c.db.query(Matricula.pessoa_id).filter(Matricula.turma_id == e.turma_id)))
    elif e.grupo_id:
        q = q.filter(Pessoa.id.in_(c.db.query(GrupoMembro.pessoa_id).filter(
            GrupoMembro.grupo_id == e.grupo_id, GrupoMembro.ativo.is_(True))))
    elif e.unidade_id:
        q = q.filter(Pessoa.unidade_id == e.unidade_id)
    else:
        return []
    return [{"pessoa_id": p.id, "pessoa_nome": p.nome} for p in q.order_by(Pessoa.nome).all()]


@router.put("/{encontro_id:int}/chamada")
def registrar_chamada(encontro_id: int, data: s.ChamadaIn, c: Ctx = Depends(ctx)):
    """Grava a lista inteira (substitui a anterior)."""
    e = _obter(c, encontro_id)
    _pode_registrar(c, e)
    ids = [p.pessoa_id for p in data.presencas]
    if len(ids) != len(set(ids)):
        raise HTTPException(400, "Pessoa repetida na chamada")
    existentes = {i for (i,) in c.db.query(Pessoa.id).filter(
        Pessoa.id.in_(ids), Pessoa.excluido_em.is_(None)).all()} if ids else set()
    faltando = set(ids) - existentes
    if faltando:
        raise HTTPException(400, f"Pessoas inexistentes: {sorted(faltando)}")
    c.db.query(Presenca).filter_by(encontro_id=e.id).delete()
    c.db.query(EncontroVisitante).filter_by(encontro_id=e.id, pessoa_id=None).delete()
    for p in data.presencas:
        c.db.add(Presenca(encontro_id=e.id, **p.model_dump()))
    for v in data.visitantes:
        c.db.add(EncontroVisitante(encontro_id=e.id, **v.model_dump()))
    c.db.commit()
    return detalhe(encontro_id, c)


@router.post("/visitantes/{visitante_id:int}/cadastrar", response_model=s.PessoaOut, status_code=201)
def cadastrar_visitante(visitante_id: int, c: Ctx = Depends(ctx)):
    c.exigir_edicao()
    v = c.db.get(EncontroVisitante, visitante_id)
    if v is None:
        raise HTTPException(404, "Visitante não encontrado")
    return service.converter_visitante(c.db, v, c.user.id)
