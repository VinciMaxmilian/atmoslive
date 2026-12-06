"""Cadastros de apoio: categorias, unidades, grupos, tipos de documento,
cursos/turmas/matrículas e materiais/entregas."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func

from atmos.pessoas import schemas as s
from atmos.pessoas import service
from atmos.pessoas.deps import Ctx, ctx
from atmos.pessoas.escopo import descendentes
from atmos.pessoas.models import (
    Categoria,
    Curso,
    EntregaMaterial,
    GrupoMembro,
    GrupoPessoas,
    Material,
    Matricula,
    Pessoa,
    PessoaDocumento,
    TipoDocumentoPessoa,
    Turma,
    Unidade,
)
from atmos.plataforma.acesso import pode
from atmos.plataforma.permissoes import PESSOAS_CONFIGURAR
from indoc.audit.actions import Action
from indoc.audit.service import registrar

router = APIRouter(prefix="/pessoas", tags=["pessoas-cadastros"])


def _config(c: Ctx) -> None:
    if not pode(c.db, c.user, PESSOAS_CONFIGURAR):
        raise HTTPException(403, "Sem permissão: pessoas:configurar")


def _obter(c: Ctx, modelo, id_: int, nome: str):
    obj = c.db.get(modelo, id_)
    if obj is None:
        raise HTTPException(404, f"{nome} não encontrado(a)")
    return obj


def _nome_pessoa(c: Ctx, pid):
    return c.db.query(Pessoa.nome).filter(Pessoa.id == pid).scalar() if pid else None


def _pessoa_ok(c: Ctx, pid):
    if pid is not None:
        service.obter_pessoa(c.db, pid)


def _crud_simples(prefixo: str, modelo, entrada, saida, nome: str, ordem):
    @router.get(f"/{prefixo}", response_model=list[saida], name=f"listar_{prefixo}")
    def listar(c: Ctx = Depends(ctx), incluir_inativos: bool = False):
        c.exigir_leitura()
        q = c.db.query(modelo)
        if not incluir_inativos:
            q = q.filter(modelo.ativo.is_(True))
        return q.order_by(ordem).all()

    @router.post(f"/{prefixo}", response_model=saida, status_code=201, name=f"criar_{prefixo}")
    def criar(data: entrada, c: Ctx = Depends(ctx)):
        _config(c)
        obj = modelo(**data.model_dump())
        c.db.add(obj)
        try:
            c.db.commit()
        except Exception:
            c.db.rollback()
            raise HTTPException(409, f"{nome} já existe") from None
        c.db.refresh(obj)
        registrar(c.db, Action.CONFIGURACAO, user=c.user, entity_type=prefixo, entity_id=obj.id,
                  after=data.model_dump(mode="json"))
        return obj

    @router.put(f"/{prefixo}/{{item_id:int}}", response_model=saida, name=f"atualizar_{prefixo}")
    def atualizar(item_id: int, data: entrada, c: Ctx = Depends(ctx)):
        _config(c)
        obj = _obter(c, modelo, item_id, nome)
        for k, v in data.model_dump().items():
            setattr(obj, k, v)
        try:
            c.db.commit()
        except Exception:
            c.db.rollback()
            raise HTTPException(409, f"{nome} já existe") from None
        c.db.refresh(obj)
        return obj


_crud_simples("categorias", Categoria, s.CategoriaIn, s.CategoriaOut, "Categoria", Categoria.nome)
_crud_simples("tipos-documento", TipoDocumentoPessoa, s.TipoDocumentoIn, s.TipoDocumentoOut,
              "Tipo de documento", TipoDocumentoPessoa.nome)
_crud_simples("cursos", Curso, s.CursoIn, s.CursoOut, "Curso", Curso.nome)
_crud_simples("materiais", Material, s.MaterialIn, s.MaterialOut, "Material", Material.nome)


# ── unidades ────────────────────────────────────────────────────────────

def _unidade_out(c: Ctx, u: Unidade) -> dict:
    total = c.db.query(func.count(Pessoa.id)).filter(
        Pessoa.unidade_id == u.id, Pessoa.excluido_em.is_(None), Pessoa.situacao == "ativo").scalar()
    return {col.name: getattr(u, col.name) for col in Unidade.__table__.columns} | {
        "responsavel_nome": _nome_pessoa(c, u.responsavel_id), "total_pessoas": total}


def _validar_unidade(c: Ctx, data: s.UnidadeIn, unidade_id: int | None = None) -> None:
    _pessoa_ok(c, data.responsavel_id)
    _pessoa_ok(c, data.anfitriao_id)
    if data.unidade_pai_id is not None:
        _obter(c, Unidade, data.unidade_pai_id, "Unidade pai")
        if unidade_id is not None and data.unidade_pai_id in descendentes(c.db, {unidade_id}):
            raise HTTPException(400, "A unidade pai não pode estar abaixo da própria unidade")


@router.get("/unidades", response_model=list[s.UnidadeOut])
def listar_unidades(c: Ctx = Depends(ctx), incluir_inativas: bool = False):
    c.exigir_leitura()
    q = c.db.query(Unidade)
    if not incluir_inativas:
        q = q.filter(Unidade.ativo.is_(True))
    if not c.escopo.total:
        q = q.filter(Unidade.id.in_(c.escopo.unidades or {-1}))
    return [_unidade_out(c, u) for u in q.order_by(Unidade.nome).all()]


@router.post("/unidades", response_model=s.UnidadeOut, status_code=201)
def criar_unidade(data: s.UnidadeIn, c: Ctx = Depends(ctx)):
    _config(c)
    _validar_unidade(c, data)
    u = Unidade(**data.model_dump())
    c.db.add(u)
    c.db.commit()
    c.db.refresh(u)
    registrar(c.db, Action.CONFIGURACAO, user=c.user, entity_type="unidade", entity_id=u.id,
              after=data.model_dump(mode="json"))
    return _unidade_out(c, u)


@router.get("/unidades/{unidade_id:int}", response_model=s.UnidadeOut)
def ver_unidade(unidade_id: int, c: Ctx = Depends(ctx)):
    c.exigir_leitura()
    if not c.escopo.total and unidade_id not in c.escopo.unidades:
        raise HTTPException(404, "Unidade não encontrada")
    return _unidade_out(c, _obter(c, Unidade, unidade_id, "Unidade"))


@router.put("/unidades/{unidade_id:int}", response_model=s.UnidadeOut)
def atualizar_unidade(unidade_id: int, data: s.UnidadeIn, c: Ctx = Depends(ctx)):
    _config(c)
    u = _obter(c, Unidade, unidade_id, "Unidade")
    _validar_unidade(c, data, unidade_id)
    for k, v in data.model_dump().items():
        setattr(u, k, v)
    c.db.commit()
    c.db.refresh(u)
    return _unidade_out(c, u)


# ── grupos ──────────────────────────────────────────────────────────────

def _grupo_out(c: Ctx, g: GrupoPessoas) -> dict:
    total = c.db.query(func.count(GrupoMembro.id)).filter(
        GrupoMembro.grupo_id == g.id, GrupoMembro.ativo.is_(True)).scalar()
    return {col.name: getattr(g, col.name) for col in GrupoPessoas.__table__.columns} | {
        "responsavel_nome": _nome_pessoa(c, g.responsavel_id), "total_membros": total}


@router.get("/grupos", response_model=list[s.GrupoOut])
def listar_grupos(c: Ctx = Depends(ctx), incluir_inativos: bool = False):
    c.exigir_leitura()
    q = c.db.query(GrupoPessoas)
    if not incluir_inativos:
        q = q.filter(GrupoPessoas.ativo.is_(True))
    if not c.escopo.total:
        q = q.filter(GrupoPessoas.id.in_(c.escopo.grupos or {-1}))
    return [_grupo_out(c, g) for g in q.order_by(GrupoPessoas.nome).all()]


@router.post("/grupos", response_model=s.GrupoOut, status_code=201)
def criar_grupo(data: s.GrupoIn, c: Ctx = Depends(ctx)):
    _config(c)
    _pessoa_ok(c, data.responsavel_id)
    if data.unidade_id:
        _obter(c, Unidade, data.unidade_id, "Unidade")
    g = GrupoPessoas(**data.model_dump())
    c.db.add(g)
    c.db.commit()
    c.db.refresh(g)
    return _grupo_out(c, g)


@router.put("/grupos/{grupo_id:int}", response_model=s.GrupoOut)
def atualizar_grupo(grupo_id: int, data: s.GrupoIn, c: Ctx = Depends(ctx)):
    _config(c)
    g = _obter(c, GrupoPessoas, grupo_id, "Grupo")
    _pessoa_ok(c, data.responsavel_id)
    for k, v in data.model_dump().items():
        setattr(g, k, v)
    c.db.commit()
    c.db.refresh(g)
    return _grupo_out(c, g)


@router.get("/grupos/{grupo_id:int}/membros", response_model=list[s.GrupoMembroOut])
def listar_membros(grupo_id: int, c: Ctx = Depends(ctx)):
    c.exigir_leitura()
    if not c.escopo.total and grupo_id not in c.escopo.grupos:
        raise HTTPException(404, "Grupo não encontrado")
    linhas = c.db.query(GrupoMembro, Pessoa).join(Pessoa, Pessoa.id == GrupoMembro.pessoa_id).filter(
        GrupoMembro.grupo_id == grupo_id, Pessoa.excluido_em.is_(None)).order_by(Pessoa.nome).all()
    return [{"id": m.id, "grupo_id": m.grupo_id, "pessoa_id": p.id, "pessoa_nome": p.nome,
             "funcao": m.funcao, "desde": m.desde, "ativo": m.ativo} for m, p in linhas]


@router.post("/grupos/{grupo_id:int}/membros", response_model=s.GrupoMembroOut, status_code=201)
def adicionar_membro(grupo_id: int, data: s.GrupoMembroIn, c: Ctx = Depends(ctx)):
    c.exigir_edicao()
    _obter(c, GrupoPessoas, grupo_id, "Grupo")
    p = service.obter_pessoa(c.db, data.pessoa_id)
    m = c.db.query(GrupoMembro).filter_by(grupo_id=grupo_id, pessoa_id=p.id).first()
    if m is None:
        m = GrupoMembro(grupo_id=grupo_id, **data.model_dump())
        c.db.add(m)
    else:
        for k, v in data.model_dump().items():
            setattr(m, k, v)
    c.db.commit()
    c.db.refresh(m)
    return {"id": m.id, "grupo_id": grupo_id, "pessoa_id": p.id, "pessoa_nome": p.nome,
            "funcao": m.funcao, "desde": m.desde, "ativo": m.ativo}


@router.delete("/grupos/{grupo_id:int}/membros/{pessoa_id:int}", status_code=204)
def remover_membro(grupo_id: int, pessoa_id: int, c: Ctx = Depends(ctx)):
    c.exigir_edicao()
    n = c.db.query(GrupoMembro).filter_by(grupo_id=grupo_id, pessoa_id=pessoa_id).delete()
    if not n:
        raise HTTPException(404, "Membro não encontrado")
    c.db.commit()


# ── turmas e matrículas ─────────────────────────────────────────────────

def _turma_out(c: Ctx, t: Turma) -> dict:
    total = c.db.query(func.count(Matricula.id)).filter(Matricula.turma_id == t.id).scalar()
    return {col.name: getattr(t, col.name) for col in Turma.__table__.columns} | {
        "curso_nome": t.curso.nome if t.curso else None, "total_matriculas": total}


@router.get("/turmas", response_model=list[s.TurmaOut])
def listar_turmas(c: Ctx = Depends(ctx), curso_id: int | None = None, incluir_inativas: bool = False):
    c.exigir_leitura()
    q = c.db.query(Turma)
    if curso_id:
        q = q.filter(Turma.curso_id == curso_id)
    if not incluir_inativas:
        q = q.filter(Turma.ativo.is_(True))
    return [_turma_out(c, t) for t in q.order_by(Turma.inicio.desc(), Turma.nome).all()]


@router.post("/turmas", response_model=s.TurmaOut, status_code=201)
def criar_turma(data: s.TurmaIn, c: Ctx = Depends(ctx)):
    _config(c)
    _obter(c, Curso, data.curso_id, "Curso")
    _pessoa_ok(c, data.instrutor_id)
    t = Turma(**data.model_dump())
    c.db.add(t)
    c.db.commit()
    c.db.refresh(t)
    return _turma_out(c, t)


@router.put("/turmas/{turma_id:int}", response_model=s.TurmaOut)
def atualizar_turma(turma_id: int, data: s.TurmaIn, c: Ctx = Depends(ctx)):
    _config(c)
    t = _obter(c, Turma, turma_id, "Turma")
    _obter(c, Curso, data.curso_id, "Curso")
    for k, v in data.model_dump().items():
        setattr(t, k, v)
    c.db.commit()
    c.db.refresh(t)
    return _turma_out(c, t)


def _matricula_out(c: Ctx, m: Matricula) -> dict:
    return {col.name: getattr(m, col.name) for col in Matricula.__table__.columns} | {
        "pessoa_nome": _nome_pessoa(c, m.pessoa_id)}


@router.get("/turmas/{turma_id:int}/matriculas", response_model=list[s.MatriculaOut])
def listar_matriculas(turma_id: int, c: Ctx = Depends(ctx)):
    c.exigir_leitura()
    return [_matricula_out(c, m) for m in c.db.query(Matricula).filter_by(turma_id=turma_id).all()]


@router.post("/turmas/{turma_id:int}/matriculas", response_model=s.MatriculaOut, status_code=201)
def matricular(turma_id: int, data: s.MatriculaIn, c: Ctx = Depends(ctx)):
    c.exigir_edicao()
    _obter(c, Turma, turma_id, "Turma")
    service.obter_pessoa(c.db, data.pessoa_id)
    if c.db.query(Matricula).filter_by(turma_id=turma_id, pessoa_id=data.pessoa_id).first():
        raise HTTPException(409, "Pessoa já matriculada nesta turma")
    m = Matricula(turma_id=turma_id, pessoa_id=data.pessoa_id)
    c.db.add(m)
    c.db.commit()
    c.db.refresh(m)
    return _matricula_out(c, m)


@router.put("/matriculas/{matricula_id:int}", response_model=s.MatriculaOut)
def atualizar_matricula(matricula_id: int, data: s.MatriculaUpdate, c: Ctx = Depends(ctx)):
    """Concluir um curso com validade gera o certificado com vencimento na ficha."""
    c.exigir_edicao()
    m = _obter(c, Matricula, matricula_id, "Matrícula")
    m.situacao, m.nota = data.situacao, data.nota
    if data.situacao == "concluido":
        m.concluido_em = data.concluido_em or m.concluido_em or date.today()
        turma = c.db.get(Turma, m.turma_id)
        curso = turma.curso
        if m.documento_gerado_id is None:
            tipo = c.db.query(TipoDocumentoPessoa).filter_by(nome=curso.nome).first()
            doc = PessoaDocumento(
                pessoa_id=m.pessoa_id, tipo_id=tipo.id if tipo else None,
                tipo=tipo.nome if tipo else f"Certificado: {curso.nome}"[:80],
                emitido_em=m.concluido_em, criado_por_id=c.user.id,
                valido_ate=service.somar_meses(m.concluido_em, curso.validade_meses)
                if curso.validade_meses else None,
                observacao=f"Gerado pela conclusão da turma {turma.nome}")
            c.db.add(doc)
            c.db.flush()
            m.documento_gerado_id = doc.id
    else:
        m.concluido_em = None
    c.db.commit()
    c.db.refresh(m)
    return _matricula_out(c, m)


@router.delete("/matriculas/{matricula_id:int}", status_code=204)
def cancelar_matricula(matricula_id: int, c: Ctx = Depends(ctx)):
    c.exigir_edicao()
    m = _obter(c, Matricula, matricula_id, "Matrícula")
    c.db.delete(m)
    c.db.commit()


# ── entregas de material ────────────────────────────────────────────────

def _entrega_out(c: Ctx, e: EntregaMaterial) -> dict:
    return {col.name: getattr(e, col.name) for col in EntregaMaterial.__table__.columns} | {
        "material_nome": e.material.nome if e.material else None,
        "pessoa_nome": _nome_pessoa(c, e.pessoa_id)}


@router.get("/entregas", response_model=list[s.EntregaOut])
def listar_entregas(c: Ctx = Depends(ctx), pessoa_id: int | None = None,
                    material_id: int | None = None, pendentes_devolucao: bool = False):
    c.exigir_leitura()
    q = c.db.query(EntregaMaterial)
    if pessoa_id:
        c.exigir_ver(pessoa_id)
        q = q.filter(EntregaMaterial.pessoa_id == pessoa_id)
    elif not c.escopo.total:
        raise HTTPException(403, "Informe a pessoa")
    if material_id:
        q = q.filter(EntregaMaterial.material_id == material_id)
    if pendentes_devolucao:
        q = q.filter(EntregaMaterial.devolvido_em.is_(None))
    return [_entrega_out(c, e) for e in q.order_by(EntregaMaterial.entregue_em.desc()).limit(1000).all()]


@router.post("/entregas", response_model=s.EntregaOut, status_code=201)
def registrar_entrega(data: s.EntregaIn, c: Ctx = Depends(ctx)):
    c.exigir_edicao()
    _obter(c, Material, data.material_id, "Material")
    service.obter_pessoa(c.db, data.pessoa_id)
    e = EntregaMaterial(**data.model_dump(), registrado_por_id=c.user.id)
    c.db.add(e)
    c.db.commit()
    c.db.refresh(e)
    return _entrega_out(c, e)


@router.post("/entregas/{entrega_id:int}/devolucao", response_model=s.EntregaOut)
def registrar_devolucao(entrega_id: int, c: Ctx = Depends(ctx), devolvido_em: date | None = None):
    c.exigir_edicao()
    e = _obter(c, EntregaMaterial, entrega_id, "Entrega")
    e.devolvido_em = devolvido_em or date.today()
    c.db.commit()
    c.db.refresh(e)
    return _entrega_out(c, e)


# ── documentos exigidos por vínculo (CLT, estagiário, consultor…) ───────

@router.get("/categorias/{categoria_id:int}/documentos-exigidos")
def exigidos_da_categoria(categoria_id: int, c: Ctx = Depends(ctx)):
    c.exigir_leitura()
    _obter(c, Categoria, categoria_id, "Categoria")
    return {"categoria_id": categoria_id, "tipo_ids": service.exigidos_da_categoria(c.db, categoria_id)}


@router.put("/categorias/{categoria_id:int}/documentos-exigidos")
def definir_exigidos_da_categoria(categoria_id: int, data: s.ExigidosIn, c: Ctx = Depends(ctx)):
    """A empresa marca o que cada vínculo precisa entregar."""
    _config(c)
    ids = service.definir_exigidos_da_categoria(c.db, categoria_id, data.tipo_ids)
    registrar(c.db, Action.CONFIGURACAO, user=c.user, entity_type="categoria_documentos",
              entity_id=categoria_id, metadata={"tipo_ids": ids})
    return {"categoria_id": categoria_id, "tipo_ids": ids}
