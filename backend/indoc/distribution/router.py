"""API da matriz de distribuição (FASE 11).

| Operação | Exige |
|---|---|
| consultar matriz / sugestão | `distribute` no projeto — quem monta GRD |
| configurar matriz | `manage_metadata` no projeto (ou global) |
| aplicar numa GRD | `distribute` no projeto da GRD, GRD em rascunho |
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload

import schemas as schemas_legado
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.distribution import service
from indoc.distribution.models import TIPOS_DESTINATARIO, RegraDistribuicao
from indoc.documents.models import Documento
from indoc.permissions.constants import Permission
from indoc.permissions.deps import get_permissions
from indoc.permissions.service import PermissionService
from indoc.permissions.service import documento as rec_documento
from indoc.permissions.service import projeto as rec_projeto
from indoc.taxonomy import service as taxonomia
from indoc.taxonomy.constants import SLUG_DISCIPLINA, SLUG_FINALIDADE, SLUG_TIPO_DOCUMENTAL

router = APIRouter(tags=["distribuicao"])


# ────────────────────────── schemas ──────────────────────────

class RegraIn(BaseModel):
    projeto_id: Optional[int] = None
    disciplina_id: Optional[int] = None
    tipo_documental_id: Optional[int] = None
    destinatario_tipo: str
    destinatario_id: int
    finalidade_id: Optional[int] = None
    observacao: Optional[str] = Field(default=None, max_length=2000)


class RegraUpdate(BaseModel):
    """Projeto e destinatário não mudam: trocar um deles é outra linha da matriz."""

    disciplina_id: Optional[int] = None
    tipo_documental_id: Optional[int] = None
    finalidade_id: Optional[int] = None
    observacao: Optional[str] = Field(default=None, max_length=2000)
    ativo: Optional[bool] = None


class RegraOut(BaseModel):
    id: int
    projeto_id: Optional[int] = None
    projeto: Optional[str] = None
    disciplina_id: Optional[int] = None
    disciplina: Optional[str] = None
    tipo_documental_id: Optional[int] = None
    tipo_documental: Optional[str] = None
    destinatario_tipo: str
    destinatario_id: int
    destinatario: Optional[str] = None
    finalidade_id: Optional[int] = None
    finalidade: Optional[str] = None
    observacao: Optional[str] = None
    ativo: bool
    total_usuarios: int = 0


class MatrizOut(BaseModel):
    """`herdada` diz se o projeto está usando a matriz global por não ter a sua."""

    projeto_id: Optional[int] = None
    herdada: bool = False
    regras: list[RegraOut]


class MotivoOut(BaseModel):
    regra_id: int
    destinatario: Optional[str] = None
    finalidade: Optional[str] = None


class SugestaoOut(BaseModel):
    usuario_id: int
    usuario: str
    externo: bool = False
    documentos: list[int]
    sem_acesso: list[int]
    tem_acesso: bool
    ja_destinatario: bool = False
    motivos: list[MotivoOut]


class AplicacaoOut(BaseModel):
    adicionados: list[str]
    ignorados: list[SugestaoOut]


# ────────────────────────── apoio ──────────────────────────

def _exigir_leitura(perms: PermissionService, projeto_id: Optional[int]) -> None:
    if projeto_id is not None:
        perms.exigir(Permission.DISTRIBUTE, rec_projeto(projeto_id))
    else:
        perms.exigir(Permission.DISTRIBUTE)


def _exigir_configuracao(perms: PermissionService, projeto_id: Optional[int]) -> None:
    if projeto_id is not None:
        perms.exigir(Permission.MANAGE_METADATA, rec_projeto(projeto_id))
    else:
        perms.exigir(Permission.MANAGE_METADATA)


def _validar_taxonomias(db: Session, dados: dict) -> None:
    """Confere que cada id é da taxonomia certa — a FK sozinha não impede."""
    try:
        for campo, slug in (
            ("disciplina_id", SLUG_DISCIPLINA),
            ("tipo_documental_id", SLUG_TIPO_DOCUMENTAL),
            ("finalidade_id", SLUG_FINALIDADE),
        ):
            if dados.get(campo) is not None:
                taxonomia.validar_item(db, dados[campo], slug)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


def _regra_out(db: Session, r: RegraDistribuicao) -> dict:
    return {
        "id": r.id, "projeto_id": r.projeto_id,
        "projeto": r.projeto.nome if r.projeto else None,
        "disciplina_id": r.disciplina_id,
        "disciplina": r.disciplina.caminho if r.disciplina else None,
        "tipo_documental_id": r.tipo_documental_id,
        "tipo_documental": r.tipo_documental.caminho if r.tipo_documental else None,
        "destinatario_tipo": r.destinatario_tipo, "destinatario_id": r.destinatario_id,
        "destinatario": service.nome_do_destinatario(db, r.destinatario_tipo, r.destinatario_id),
        "finalidade_id": r.finalidade_id,
        "finalidade": r.finalidade.nome if r.finalidade else None,
        "observacao": r.observacao, "ativo": r.ativo,
        # Resolvido agora: mostra na tela que um grupo vazio não entrega a ninguém.
        "total_usuarios": len(service.usuarios_da_regra(db, r)),
    }


def _sugestao_out(db: Session, s: service.Sugestao, atuais: set[int] = frozenset()) -> dict:
    return {
        "usuario_id": s.usuario.id, "usuario": s.usuario.username,
        "externo": s.usuario.organizacao_externa_id is not None,
        "documentos": s.documentos, "sem_acesso": s.sem_acesso,
        "tem_acesso": s.tem_acesso, "ja_destinatario": s.usuario.id in atuais,
        "motivos": [
            {"regra_id": r.id,
             "destinatario": service.nome_do_destinatario(
                 db, r.destinatario_tipo, r.destinatario_id),
             "finalidade": r.finalidade.nome if r.finalidade else None}
            for r in s.regras
        ],
    }


def _regra_ou_404(db: Session, regra_id: int) -> RegraDistribuicao:
    r = db.query(RegraDistribuicao).filter(RegraDistribuicao.id == regra_id).first()
    if r is None:
        raise HTTPException(404, "Regra de distribuição não encontrada")
    return r


def _instantaneo(r: RegraDistribuicao) -> dict:
    return {
        "projeto_id": r.projeto_id, "disciplina_id": r.disciplina_id,
        "tipo_documental_id": r.tipo_documental_id,
        "destinatario_tipo": r.destinatario_tipo, "destinatario_id": r.destinatario_id,
        "finalidade_id": r.finalidade_id, "ativo": r.ativo,
    }


# ────────────────────────── matriz ──────────────────────────

@router.get("/distribuicao/regras", response_model=MatrizOut)
def listar(
    projeto_id: Optional[int] = None,
    efetiva: bool = Query(False, description="Sem matriz própria, devolve a global"),
    incluir_inativas: bool = False,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Matriz do projeto (ou a global, com `projeto_id` vazio).

    Com `efetiva=true`, um projeto sem matriz própria recebe a global com
    `herdada=true` — é a pergunta "para quem este projeto distribui hoje".
    """
    _exigir_leitura(perms, projeto_id)

    herdada = (
        efetiva and projeto_id is not None
        and not service.usa_matriz_propria(db, projeto_id)
    )

    def consulta(alvo: Optional[int], so_ativas: bool):
        q = db.query(RegraDistribuicao).options(
            joinedload(RegraDistribuicao.projeto),
            joinedload(RegraDistribuicao.disciplina),
            joinedload(RegraDistribuicao.tipo_documental),
            joinedload(RegraDistribuicao.finalidade),
        ).filter(
            RegraDistribuicao.projeto_id == alvo if alvo is not None
            else RegraDistribuicao.projeto_id.is_(None)
        )
        if so_ativas:
            q = q.filter(RegraDistribuicao.ativo.is_(True))
        return q.order_by(RegraDistribuicao.id).all()

    regras = consulta(projeto_id, not incluir_inativas)
    if herdada:
        # A global vem na frente, só as ativas — são as que valem. As linhas
        # próprias inativas continuam na lista para poderem ser reativadas;
        # `projeto_id` distingue umas das outras.
        regras = consulta(None, True) + regras

    return {
        "projeto_id": projeto_id, "herdada": herdada,
        "regras": [_regra_out(db, r) for r in regras],
    }


@router.post("/distribuicao/regras", response_model=RegraOut, status_code=201)
def criar(
    data: RegraIn,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    _exigir_configuracao(perms, data.projeto_id)

    if data.projeto_id is not None:
        from indoc.hierarchy.models import Projeto
        if not db.query(Projeto.id).filter(Projeto.id == data.projeto_id).first():
            raise HTTPException(404, "Projeto não encontrado")
    if data.destinatario_tipo not in TIPOS_DESTINATARIO:
        raise HTTPException(400, f"Tipo de destinatário inválido. Use um de {list(TIPOS_DESTINATARIO)}")
    if service.nome_do_destinatario(db, data.destinatario_tipo, data.destinatario_id) is None:
        raise HTTPException(400, "Destinatário não encontrado")
    _validar_taxonomias(db, data.model_dump())

    duplicada = db.query(RegraDistribuicao.id).filter(
        RegraDistribuicao.projeto_id == data.projeto_id if data.projeto_id is not None
        else RegraDistribuicao.projeto_id.is_(None),
        RegraDistribuicao.disciplina_id == data.disciplina_id if data.disciplina_id is not None
        else RegraDistribuicao.disciplina_id.is_(None),
        RegraDistribuicao.tipo_documental_id == data.tipo_documental_id
        if data.tipo_documental_id is not None
        else RegraDistribuicao.tipo_documental_id.is_(None),
        RegraDistribuicao.destinatario_tipo == data.destinatario_tipo,
        RegraDistribuicao.destinatario_id == data.destinatario_id,
        RegraDistribuicao.ativo.is_(True),
    ).first()
    if duplicada:
        raise HTTPException(409, "Esta linha já existe na matriz")

    regra = RegraDistribuicao(**data.model_dump(), created_by_id=perms.user.id)
    db.add(regra)
    db.commit()
    db.refresh(regra)

    registrar(db, Action.CRIACAO, user=perms.user, entity_type="regra_distribuicao",
              entity_id=regra.id, project_id=regra.projeto_id, after=_instantaneo(regra))
    return _regra_out(db, regra)


@router.put("/distribuicao/regras/{regra_id}", response_model=RegraOut)
def atualizar(
    regra_id: int,
    data: RegraUpdate,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    regra = _regra_ou_404(db, regra_id)
    _exigir_configuracao(perms, regra.projeto_id)

    mudancas = data.model_dump(exclude_unset=True)
    if mudancas.get("ativo") is None:
        mudancas.pop("ativo", None)
    _validar_taxonomias(db, mudancas)

    antes = _instantaneo(regra)
    for campo, valor in mudancas.items():
        setattr(regra, campo, valor)
    db.commit()
    db.refresh(regra)

    registrar(db, Action.EDICAO, user=perms.user, entity_type="regra_distribuicao",
              entity_id=regra.id, project_id=regra.projeto_id,
              before=antes, after=_instantaneo(regra))
    return _regra_out(db, regra)


@router.delete("/distribuicao/regras/{regra_id}", response_model=schemas_legado.OkOut)
def excluir(
    regra_id: int,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Exclusão física: a matriz é configuração. O que foi enviado a quem está na GRD."""
    regra = _regra_ou_404(db, regra_id)
    _exigir_configuracao(perms, regra.projeto_id)

    antes, projeto_id = _instantaneo(regra), regra.projeto_id
    db.delete(regra)
    db.commit()
    registrar(db, Action.EXCLUSAO, user=perms.user, entity_type="regra_distribuicao",
              entity_id=regra_id, project_id=projeto_id, before=antes)
    return {"ok": True}


# ────────────────────────── sugestão ──────────────────────────

@router.get("/distribuicao/sugestao", response_model=list[SugestaoOut])
def sugestao(
    projeto_id: int,
    documento_id: list[int] = Query(default=[]),
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Quem a matriz manda incluir para estes documentos, sem gravar nada.

    Documento de outro projeto ou que o solicitante não lê é ignorado em
    silêncio — a sugestão não pode virar um jeito de sondar documentos alheios.
    """
    _exigir_leitura(perms, projeto_id)
    documentos = [
        d for d in db.query(Documento).options(
            joinedload(Documento.disciplina), joinedload(Documento.tipo_documental)
        ).filter(Documento.id.in_(documento_id), Documento.projeto_id == projeto_id).all()
        if perms.pode(Permission.READ, rec_documento(d.id))
    ] if documento_id else []
    return [_sugestao_out(db, s) for s in service.sugerir(db, projeto_id, documentos)]


# ────────────────────────── GRD ──────────────────────────

def _grd_para_distribuir(db: Session, grd_id: int, perms: PermissionService):
    from indoc.transmittal.models import Transmittal, TransmittalDestinatario

    grd = db.query(Transmittal).options(
        joinedload(Transmittal.itens),
        joinedload(Transmittal.destinatarios).joinedload(TransmittalDestinatario.usuario),
    ).filter(Transmittal.id == grd_id).first()
    if grd is None:
        raise HTTPException(404, "GRD não encontrada")
    perms.exigir(Permission.DISTRIBUTE, rec_projeto(grd.projeto_id))
    return grd


@router.get("/grds/{grd_id}/distribuicao", response_model=list[SugestaoOut])
def sugestao_da_grd(
    grd_id: int,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Destinatários que a matriz sugere para os itens desta GRD."""
    grd = _grd_para_distribuir(db, grd_id, perms)
    atuais = {d.usuario_id for d in grd.destinatarios}
    sugestoes = service.sugerir(db, grd.projeto_id, service.documentos_da_grd(db, grd))
    return [_sugestao_out(db, s, atuais) for s in sugestoes]


@router.post("/grds/{grd_id}/distribuicao", response_model=AplicacaoOut)
def aplicar_na_grd(
    grd_id: int,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Inclui os sugeridos como destinatários. Só em rascunho.

    Não remove ninguém: quem o controle documental incluiu à mão continua.
    """
    grd = _grd_para_distribuir(db, grd_id, perms)
    if not grd.editavel:
        raise HTTPException(
            400, f"GRD '{grd.numero}' está {grd.status} e não pode mais ser alterada."
        )

    sugestoes = service.sugerir(db, grd.projeto_id, service.documentos_da_grd(db, grd))
    adicionados, ignorados = service.aplicar_em_grd(db, grd, sugestoes)
    db.commit()

    if adicionados or ignorados:
        registrar(db, Action.GRD, user=perms.user, entity_type="transmittal",
                  entity_id=grd.id, project_id=grd.projeto_id,
                  after={"destinatarios_adicionados": [u.username for u in adicionados]},
                  metadata={"operacao": "aplicacao_da_matriz",
                            "ignorados_sem_acesso": [s.usuario.username for s in ignorados]})
    return {
        "adicionados": [u.username for u in adicionados],
        "ignorados": [_sugestao_out(db, s) for s in ignorados],
    }


__all__ = ["router"]
