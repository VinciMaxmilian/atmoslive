"""Caixa de entrada (FASE 14).

A tarefa não é uma tabela: é a interseção de "documento parado numa atividade"
com "esta atividade é sua". Materializar isso numa tabela criaria um segundo
estado a manter em sincronia com o workflow, e todo desencontro viraria tarefa
fantasma ou tarefa faltando.

A consulta é montada a partir de `Documento.atividade_atual_id` e das regras de
responsável da FASE 11, mais as delegações vigentes da FASE 15.
"""
from datetime import timedelta
from enum import StrEnum
from typing import Optional

from sqlalchemy import false, or_
from sqlalchemy.orm import Session, joinedload

from indoc.core.time import utcnow
from indoc.documents.models import Documento
from indoc.inbox.models import Delegacao
from indoc.permissions.models import UsuarioGrupo, UsuarioPerfil
from indoc.workflow.models import Atividade
from indoc.workflow.prazo import SituacaoPrazo, WorkflowDeadline
from indoc.workflow.tipos import ModoResponsavel, TipoNo


class Categoria(StrEnum):
    """Abas da caixa de entrada, conforme a FASE 14."""

    MINHAS = "aguardando_minha_analise"
    APROVACAO = "aguardando_aprovacao"
    REVISAO = "aguardando_revisao"
    VENCENDO = "vencendo"
    ATRASADOS = "atrasados"
    DELEGADOS = "delegados"
    MEUS_DOCUMENTOS = "meus_documentos"


CATEGORIAS = tuple(c.value for c in Categoria)


def _atividades_do_usuario(db: Session, user) -> tuple[set[int], bool]:
    """Ids de atividade que este usuário detém.

    O segundo item indica se ele pega também as atividades de modo `qualquer`
    — nesse caso a caixa seria a base inteira, o que não é uma caixa de
    entrada. Por isso `qualquer` só entra quando o documento é dele.
    """
    grupos = {g for (g,) in db.query(UsuarioGrupo.grupo_id).filter(
        UsuarioGrupo.usuario_id == user.id
    ).all()}
    perfis = {p for (p,) in db.query(UsuarioPerfil.perfil_id).filter(
        UsuarioPerfil.usuario_id == user.id
    ).all()}

    condicoes = [
        (Atividade.modo_responsavel == ModoResponsavel.USUARIO.value)
        & (Atividade.responsavel_id == user.id),
    ]
    if grupos:
        condicoes.append(
            (Atividade.modo_responsavel == ModoResponsavel.GRUPO.value)
            & (Atividade.grupo_id.in_(grupos))
        )
    if perfis:
        condicoes.append(
            (Atividade.modo_responsavel == ModoResponsavel.PERFIL.value)
            & (Atividade.perfil_id.in_(perfis))
        )
    if user.role:
        condicoes.append(Atividade.role_requerido == user.role)

    ids = {a for (a,) in db.query(Atividade.id).filter(or_(*condicoes)).all()}
    return ids, True


def _base(db: Session):
    return (
        db.query(Documento)
        .options(
            joinedload(Documento.atividade_atual),
            joinedload(Documento.responsavel),
            joinedload(Documento.projeto),
            joinedload(Documento.disciplina),
        )
        .filter(Documento.atividade_atual_id.isnot(None))
    )


def consultar(
    db: Session,
    user,
    categoria: str = Categoria.MINHAS,
    projeto_id: Optional[int] = None,
    disciplina_id: Optional[int] = None,
    atividade_id: Optional[int] = None,
    skip: int = 0,
    limit: int = 20,
    ctx: Optional[dict] = None,
) -> dict:
    """Uma página da caixa de entrada, já filtrada pela ACL do usuário.

    `ctx` (de `_contexto`) evita recalcular atividades e ACL quando a mesma
    requisição consulta várias categorias — caso das contagens.
    """
    ctx = ctx or _contexto(db, user)
    q = _base(db)
    atividades, por_documento = ctx["atividades"], ctx["por_documento"]

    meu = or_(
        Documento.atividade_atual_id.in_(atividades) if atividades else false(),
        (Documento.atividade_atual_id.in_(por_documento) if por_documento else false())
        & or_(Documento.responsavel_id == user.id, Documento.originador_id == user.id),
    )

    if categoria == Categoria.MEUS_DOCUMENTOS:
        q = q.filter(Documento.responsavel_id == user.id)
    elif categoria == Categoria.DELEGADOS:
        titulares = [d.titular_id for d in db.query(Delegacao).filter(
            Delegacao.delegado_id == user.id, Delegacao.ativa.is_(True)
        ).all() if d.vigente()]
        if not titulares:
            return _vazio(skip, limit)
        atividades_titulares = set()
        for titular_id in titulares:
            class _U:
                id = titular_id
                role = None
            ids, _ = _atividades_do_usuario(db, _U())
            atividades_titulares |= ids
        q = q.filter(or_(
            Documento.atividade_atual_id.in_(atividades_titulares)
            if atividades_titulares else false(),
            Documento.responsavel_id.in_(titulares),
        ))
    elif categoria == Categoria.APROVACAO:
        q = q.join(Atividade, Atividade.id == Documento.atividade_atual_id).filter(
            Atividade.tipo == TipoNo.APROVACAO.value, meu
        )
    elif categoria == Categoria.REVISAO:
        q = q.join(Atividade, Atividade.id == Documento.atividade_atual_id).filter(
            Atividade.tipo == TipoNo.REVISAO.value, meu
        )
    elif categoria in (Categoria.VENCENDO, Categoria.ATRASADOS):
        agora = utcnow()
        q = q.join(
            WorkflowDeadline,
            (WorkflowDeadline.documento_id == Documento.id)
            & (WorkflowDeadline.atividade_id == Documento.atividade_atual_id)
            & (WorkflowDeadline.concluido_em.is_(None)),
        ).filter(meu)
        if categoria == Categoria.ATRASADOS:
            q = q.filter(WorkflowDeadline.vence_em < agora)
        else:
            q = q.filter(
                WorkflowDeadline.vence_em >= agora,
                or_(
                    WorkflowDeadline.avisar_em <= agora,
                    WorkflowDeadline.vence_em <= agora + timedelta(hours=48),
                ),
            )
    else:  # MINHAS
        q = q.filter(meu)

    if projeto_id:
        q = q.filter(Documento.projeto_id == projeto_id)
    if disciplina_id:
        q = q.filter(Documento.disciplina_id == disciplina_id)
    if atividade_id:
        q = q.filter(Documento.atividade_atual_id == atividade_id)

    # A ACL vale aqui como em qualquer listagem: a caixa de entrada não pode
    # mostrar documento que o usuário não poderia abrir.
    projetos = ctx["projetos"]
    if projetos is not None:
        concedidos, negados = ctx["regras_proprias"]
        condicao = Documento.projeto_id.in_(projetos) if projetos else false()
        if negados:
            condicao = condicao & ~Documento.id.in_(negados)
        if concedidos:
            condicao = or_(condicao, Documento.id.in_(concedidos))
        q = q.filter(condicao)

    total = q.count()
    itens = q.order_by(Documento.created_at.desc()).offset(skip).limit(limit).all()
    prazos = _prazos_abertos(db, itens)
    return {
        "total": total, "skip": skip, "limit": limit,
        "itens": [_item(d, prazos.get((d.id, d.atividade_atual_id))) for d in itens],
    }


def _prazos_abertos(db: Session, docs: list) -> dict:
    """Prazos em aberto da página inteira numa consulta só (FASE 63) — antes
    era uma por documento."""
    if not docs:
        return {}
    registros = db.query(WorkflowDeadline).filter(
        WorkflowDeadline.documento_id.in_([d.id for d in docs]),
        WorkflowDeadline.concluido_em.is_(None),
    ).all()
    return {(r.documento_id, r.atividade_id): r for r in registros}


def _vazio(skip: int, limit: int) -> dict:
    return {"total": 0, "skip": skip, "limit": limit, "itens": []}


def _item(doc: Documento, registro) -> dict:
    return {
        "documento_id": doc.id,
        "codigo": doc.codigo,
        "nome": doc.nome,
        "projeto": doc.projeto.nome if doc.projeto else None,
        "projeto_id": doc.projeto_id,
        "disciplina": doc.disciplina.nome if doc.disciplina else None,
        "atividade_id": doc.atividade_atual_id,
        "atividade": doc.atividade_atual.nome if doc.atividade_atual else None,
        "tipo_atividade": doc.atividade_atual.tipo if doc.atividade_atual else None,
        "responsavel": doc.responsavel.username if doc.responsavel else None,
        "revisao_indice": doc.revisao_indice,
        "vence_em": registro.vence_em if registro else None,
        "situacao_prazo": (registro.situacao() if registro else SituacaoPrazo.SEM_PRAZO).value,
        "horas_restantes": registro.horas_restantes() if registro else None,
    }


def _contexto(db: Session, user) -> dict:
    from indoc.permissions.constants import Permission
    from indoc.permissions.service import PermissionService

    perms = PermissionService(db, user)
    projetos = perms.projetos_legiveis(Permission.READ)
    return {
        "atividades": _atividades_do_usuario(db, user)[0],
        # Atividades de modo `responsavel_documento` / `originador_documento`
        # dependem do documento, não só da atividade.
        "por_documento": {a for (a,) in db.query(Atividade.id).filter(
            Atividade.modo_responsavel.in_([
                ModoResponsavel.RESPONSAVEL_DOC.value,
                ModoResponsavel.ORIGINADOR_DOC.value,
            ])
        ).all()},
        "projetos": projetos,
        "regras_proprias": (perms.documentos_com_regra_propria(Permission.READ)
                            if projetos is not None else (set(), set())),
    }


def contagens(db: Session, user) -> dict[str, int]:
    """Quantidade por categoria — os badges das abas. O contexto (atividades
    e ACL) é calculado uma vez para as sete categorias."""
    ctx = _contexto(db, user)
    return {
        categoria: consultar(db, user, categoria, limit=1, ctx=ctx)["total"]
        for categoria in CATEGORIAS
    }


__all__ = ["consultar", "contagens", "Categoria", "CATEGORIAS"]
