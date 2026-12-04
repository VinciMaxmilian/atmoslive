"""API de handover / as-built (FASE 53).

| operação | exige |
|---|---|
| listar / ver / avaliar | `read` no projeto (documentos só nomeados se legíveis) |
| criar / editar / requisitos / pendências | `manage_metadata` no projeto |
| resolver pendência | o responsável por ela, ou `manage_metadata` no projeto |
| concluir | `distribute` no projeto e `download` em TODOS os documentos entregues |

Concluir monta o pacote de entrega (emitido, revisões fixadas) e já enfileira
a geração do ZIP — é o "gerar pacote de entrega" do plano.
"""
from datetime import date
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.core.time import utcnow
from indoc.documents import ciclo
from indoc.engineering import ativos as svc_ativos
from indoc.engineering import handover as svc
from indoc.engineering import pacotes
from indoc.engineering.comum import doc_ou_404, projeto_ou_404
from indoc.engineering.models import (
    AssetTag,
    Handover,
    HandoverPendencia,
    HandoverRequisito,
    StatusHandover,
)
from indoc.engineering.router_pacotes import exigir_download_de_todos, solicitar_geracao
from indoc.permissions.constants import Permission
from indoc.permissions.deps import get_permissions
from indoc.permissions.service import PermissionService, filtrar_por_projetos
from indoc.permissions.service import documento as rec_documento
from indoc.permissions.service import projeto as rec_projeto

router = APIRouter(prefix="/engenharia", tags=["engenharia: handover"])


class HandoverIn(BaseModel):
    projeto_id: int
    nome: str = Field(min_length=1, max_length=300)
    descricao: Optional[str] = Field(default=None, max_length=5000)


class HandoverUpdate(BaseModel):
    nome: Optional[str] = Field(default=None, min_length=1, max_length=300)
    descricao: Optional[str] = Field(default=None, max_length=5000)


class RequisitoIn(BaseModel):
    descricao: str = Field(min_length=1, max_length=300)
    documento_id: Optional[int] = None
    tipo_documental_id: Optional[int] = None
    disciplina_id: Optional[int] = None
    ativo_id: Optional[int] = None
    papel: Optional[str] = None
    quantidade_minima: int = Field(default=1, ge=0, le=10000)
    exige_vigente: bool = True
    exige_revisao_aprovada: bool = True
    exige_as_built: bool = False
    secao: Optional[str] = Field(default=None, max_length=100)
    ordem: Optional[int] = Field(default=None, ge=0)


class PendenciaIn(BaseModel):
    descricao: str = Field(min_length=1, max_length=5000)
    documento_id: Optional[int] = None
    responsavel_id: Optional[int] = None
    prazo: Optional[date] = None


class ResolucaoIn(BaseModel):
    resolucao: Optional[str] = Field(default=None, max_length=5000)


# ────────────────────────── auxiliares ──────────────────────────

def _handover_ou_404(db: Session, handover_id: int, perms: PermissionService,
                     permissao: Permission = Permission.READ) -> Handover:
    h = db.query(Handover).filter(Handover.id == handover_id).first()
    if h is None or not perms.pode(Permission.READ, rec_projeto(h.projeto_id)):
        raise HTTPException(404, "Handover não encontrado")
    if permissao != Permission.READ:
        perms.exigir(permissao, rec_projeto(h.projeto_id))
    return h


def _aberto(h: Handover) -> None:
    try:
        svc.exigir_aberto(h)
    except svc.HandoverInvalido as e:
        raise HTTPException(400, str(e)) from None


def _taxonomia(db: Session, item_id: Optional[int], slug: str) -> Optional[dict]:
    from indoc.taxonomy.models import Taxonomy, TaxonomyItem

    if item_id is None:
        return None
    item = db.query(TaxonomyItem).join(Taxonomy, Taxonomy.id == TaxonomyItem.taxonomia_id) \
        .filter(TaxonomyItem.id == item_id, Taxonomy.slug == slug).first()
    return {"id": item.id, "codigo": item.codigo, "nome": item.nome} if item else None


def _validar_requisito(db: Session, h: Handover, data: dict, perms: PermissionService) -> None:
    from indoc.taxonomy.constants import SLUG_DISCIPLINA, SLUG_TIPO_DOCUMENTAL

    if data.get("documento_id") is not None:
        if not perms.pode(Permission.READ, rec_documento(data["documento_id"])):
            raise HTTPException(404, "Documento não encontrado")
        doc_ou_404(db, data["documento_id"])
    if data.get("tipo_documental_id") is not None and not _taxonomia(
            db, data["tipo_documental_id"], SLUG_TIPO_DOCUMENTAL):
        raise HTTPException(400, "Tipo documental inválido")
    if data.get("disciplina_id") is not None and not _taxonomia(
            db, data["disciplina_id"], SLUG_DISCIPLINA):
        raise HTTPException(400, "Disciplina inválida")
    if data.get("ativo_id") is not None:
        a = db.query(AssetTag).filter(AssetTag.id == data["ativo_id"]).first()
        if a is None or not perms.pode(Permission.READ, rec_projeto(a.projeto_id)):
            raise HTTPException(404, "Ativo não encontrado")
    if data.get("papel"):
        if not data.get("ativo_id"):
            raise HTTPException(400, "O papel só faz sentido junto com o ativo")
        try:
            data["papel"] = svc_ativos.validar_papel(data["papel"])
        except svc_ativos.AtivoInvalido as e:
            raise HTTPException(400, str(e)) from None
    if data.get("exige_as_built") and data.get("quantidade_minima", 1) == 0:
        raise HTTPException(400, "Exigir as-built com quantidade mínima zero não verifica nada")


def _requisito_out(db: Session, r: HandoverRequisito, perms: PermissionService) -> dict:
    from indoc.documents.models import Documento
    from indoc.taxonomy.constants import SLUG_DISCIPLINA, SLUG_TIPO_DOCUMENTAL

    doc = None
    if r.documento_id and perms.pode(Permission.READ, rec_documento(r.documento_id)):
        d = db.query(Documento).filter(Documento.id == r.documento_id).first()
        doc = {"id": d.id, "codigo": d.codigo, "titulo": d.nome} if d else None
    ativo = db.query(AssetTag).filter(AssetTag.id == r.ativo_id).first() if r.ativo_id else None
    # O ativo pode ser de outro projeto (o do fornecedor): a tag só aparece a
    # quem lê aquele projeto.
    if ativo is not None and not perms.pode(Permission.READ, rec_projeto(ativo.projeto_id)):
        ativo = None
    return {
        "id": r.id, "descricao": r.descricao, "ordem": r.ordem, "secao": r.secao,
        "documento_id": r.documento_id, "documento": doc,
        "tipo_documental": _taxonomia(db, r.tipo_documental_id, SLUG_TIPO_DOCUMENTAL),
        "disciplina": _taxonomia(db, r.disciplina_id, SLUG_DISCIPLINA),
        "ativo": {"id": ativo.id, "tag": ativo.tag} if ativo else None,
        "papel": r.papel, "quantidade_minima": r.quantidade_minima,
        "exige_vigente": r.exige_vigente, "exige_revisao_aprovada": r.exige_revisao_aprovada,
        "exige_as_built": r.exige_as_built,
    }


def _pendencia_out(p: HandoverPendencia, codigos: dict[int, str]) -> dict:
    """`codigos`: só os documentos legíveis. Documento ilegível: a pendência
    aparece, o código não."""
    return {
        "id": p.id, "descricao": p.descricao,
        "documento_id": p.documento_id if p.documento_id in codigos else None,
        "documento_codigo": codigos.get(p.documento_id),
        "responsavel_id": p.responsavel_id,
        "responsavel": p.responsavel.username if p.responsavel else None,
        "prazo": p.prazo, "resolvida": p.resolvida, "resolucao": p.resolucao,
        "criada_em": p.criada_em, "resolvida_em": p.resolvida_em,
    }


def _resumo(h: Handover) -> dict:
    return {
        "id": h.id, "projeto_id": h.projeto_id, "projeto": h.projeto.nome if h.projeto else None,
        "nome": h.nome, "descricao": h.descricao, "status": h.status,
        "pacote_id": h.pacote_id, "criado_em": h.criado_em, "concluido_em": h.concluido_em,
        "total_requisitos": len(h.requisitos),
        "pendencias_abertas": sum(1 for p in h.pendencias if not p.resolvida),
    }


def _detalhe(db: Session, h: Handover, perms: PermissionService) -> dict:
    from indoc.documents.models import Documento

    legiveis = perms.legiveis({p.documento_id for p in h.pendencias if p.documento_id})
    codigos = dict(db.query(Documento.id, Documento.codigo)
                   .filter(Documento.id.in_(legiveis)).all()) if legiveis else {}
    pode_editar = (h.status == StatusHandover.ABERTO.value
                   and perms.pode(Permission.MANAGE_METADATA, rec_projeto(h.projeto_id)))
    return {
        **_resumo(h),
        "requisitos": [_requisito_out(db, r, perms) for r in h.requisitos],
        "pendencias": [_pendencia_out(p, codigos) for p in h.pendencias],
        "situacao": svc.avaliar(db, h, perms),
        "pode_editar": pode_editar,
        "pode_concluir": h.status == StatusHandover.ABERTO.value
        and perms.pode(Permission.DISTRIBUTE, rec_projeto(h.projeto_id)),
    }


def _auditar(db, perms, h: Handover, acao: Action, **extra) -> None:
    registrar(db, acao, user=perms.user, entity_type="handover", entity_id=h.id,
              project_id=h.projeto_id, **extra)


# ────────────────────────── handover ──────────────────────────

@router.get("/handovers")
def listar(projeto_id: Optional[int] = None, status: Optional[str] = None,
           db: Session = Depends(get_db), perms: PermissionService = Depends(get_permissions)):
    consulta = filtrar_por_projetos(db.query(Handover), Handover.projeto_id, perms)
    if projeto_id:
        consulta = consulta.filter(Handover.projeto_id == projeto_id)
    if status:
        consulta = consulta.filter(Handover.status == status)
    return [_resumo(h) for h in consulta.order_by(Handover.criado_em.desc(),
                                                  Handover.id.desc()).limit(500).all()]


@router.post("/handovers", status_code=201)
def criar(data: HandoverIn, db: Session = Depends(get_db),
          perms: PermissionService = Depends(get_permissions)):
    perms.exigir(Permission.MANAGE_METADATA, rec_projeto(data.projeto_id))
    projeto_ou_404(db, data.projeto_id)
    h = Handover(projeto_id=data.projeto_id, nome=data.nome.strip(),
                 descricao=(data.descricao or "").strip() or None,
                 status=StatusHandover.ABERTO.value, criado_por_id=perms.user.id)
    db.add(h)
    db.commit()
    db.refresh(h)
    _auditar(db, perms, h, Action.CRIACAO, after={"nome": h.nome})
    return _detalhe(db, h, perms)


@router.get("/handovers/{handover_id}")
def detalhe(handover_id: int, db: Session = Depends(get_db),
            perms: PermissionService = Depends(get_permissions)):
    """Configuração, pendências e a avaliação calculada agora."""
    return _detalhe(db, _handover_ou_404(db, handover_id, perms), perms)


@router.put("/handovers/{handover_id}")
def atualizar(handover_id: int, data: HandoverUpdate, db: Session = Depends(get_db),
              perms: PermissionService = Depends(get_permissions)):
    h = _handover_ou_404(db, handover_id, perms, Permission.MANAGE_METADATA)
    _aberto(h)
    informados = {k: (v.strip() if isinstance(v, str) else v) or None
                  for k, v in data.model_dump(exclude_unset=True).items()}
    if "nome" in informados and not informados["nome"]:
        raise HTTPException(400, "Informe o nome")
    antes = {k: getattr(h, k) for k in informados}
    for k, v in informados.items():
        setattr(h, k, v)
    db.commit()
    _auditar(db, perms, h, Action.EDICAO, before=antes, after=informados)
    return _detalhe(db, h, perms)


# ────────────────────────── requisitos ──────────────────────────

@router.post("/handovers/{handover_id}/requisitos", status_code=201)
def criar_requisito(handover_id: int, data: RequisitoIn, db: Session = Depends(get_db),
                    perms: PermissionService = Depends(get_permissions)):
    h = _handover_ou_404(db, handover_id, perms, Permission.MANAGE_METADATA)
    _aberto(h)
    dados = data.model_dump()
    _validar_requisito(db, h, dados, perms)
    if dados["ordem"] is None:
        dados["ordem"] = max((r.ordem for r in h.requisitos), default=-1) + 1
    dados["descricao"] = dados["descricao"].strip()
    dados["secao"] = (dados["secao"] or "").strip() or None
    r = HandoverRequisito(handover_id=h.id, **dados)
    h.requisitos.append(r)
    db.commit()
    _auditar(db, perms, h, Action.EDICAO, after={"requisito": dados},
             metadata={"operacao": "incluir_requisito"})
    return _detalhe(db, h, perms)


def _requisito_ou_404(h: Handover, requisito_id: int) -> HandoverRequisito:
    r = next((r for r in h.requisitos if r.id == requisito_id), None)
    if r is None:
        raise HTTPException(404, "Requisito não encontrado neste handover")
    return r


@router.put("/handovers/{handover_id}/requisitos/{requisito_id}")
def atualizar_requisito(handover_id: int, requisito_id: int, data: RequisitoIn,
                        db: Session = Depends(get_db),
                        perms: PermissionService = Depends(get_permissions)):
    """Substitui a definição do requisito (PUT completo — o critério é um todo)."""
    h = _handover_ou_404(db, handover_id, perms, Permission.MANAGE_METADATA)
    _aberto(h)
    r = _requisito_ou_404(h, requisito_id)
    dados = data.model_dump()
    _validar_requisito(db, h, dados, perms)
    if dados["ordem"] is None:
        dados["ordem"] = r.ordem
    dados["descricao"] = dados["descricao"].strip()
    dados["secao"] = (dados["secao"] or "").strip() or None
    antes = {k: getattr(r, k) for k in dados}
    for k, v in dados.items():
        setattr(r, k, v)
    db.commit()
    _auditar(db, perms, h, Action.EDICAO, before={"requisito": antes},
             after={"requisito": dados}, metadata={"operacao": "alterar_requisito"})
    return _detalhe(db, h, perms)


@router.delete("/handovers/{handover_id}/requisitos/{requisito_id}")
def remover_requisito(handover_id: int, requisito_id: int, db: Session = Depends(get_db),
                      perms: PermissionService = Depends(get_permissions)):
    h = _handover_ou_404(db, handover_id, perms, Permission.MANAGE_METADATA)
    _aberto(h)
    r = _requisito_ou_404(h, requisito_id)
    antes = {"id": r.id, "descricao": r.descricao}
    h.requisitos.remove(r)
    db.delete(r)
    db.commit()
    _auditar(db, perms, h, Action.EDICAO, before={"requisito": antes},
             metadata={"operacao": "remover_requisito"})
    return _detalhe(db, h, perms)


# ────────────────────────── pendências (punch list) ──────────────────────────

@router.post("/handovers/{handover_id}/pendencias", status_code=201)
def criar_pendencia(handover_id: int, data: PendenciaIn, db: Session = Depends(get_db),
                    perms: PermissionService = Depends(get_permissions)):
    from indoc.users.models import User

    h = _handover_ou_404(db, handover_id, perms, Permission.MANAGE_METADATA)
    _aberto(h)
    if data.documento_id is not None:
        if not perms.pode(Permission.READ, rec_documento(data.documento_id)):
            raise HTTPException(404, "Documento não encontrado")
        doc_ou_404(db, data.documento_id)
    if data.responsavel_id is not None and not db.query(User.id).filter(
            User.id == data.responsavel_id).first():
        raise HTTPException(400, "Responsável não encontrado")
    p = HandoverPendencia(handover_id=h.id, descricao=data.descricao.strip(),
                          documento_id=data.documento_id, responsavel_id=data.responsavel_id,
                          prazo=data.prazo, criada_por_id=perms.user.id)
    h.pendencias.append(p)
    db.commit()
    _auditar(db, perms, h, Action.EDICAO, document_id=data.documento_id,
             after={"pendencia": p.id, "descricao": p.descricao,
                    "responsavel_id": p.responsavel_id},
             metadata={"operacao": "registrar_pendencia"})
    return _detalhe(db, h, perms)


def _pendencia_ou_404(h: Handover, pendencia_id: int) -> HandoverPendencia:
    p = next((p for p in h.pendencias if p.id == pendencia_id), None)
    if p is None:
        raise HTTPException(404, "Pendência não encontrada neste handover")
    return p


@router.post("/handovers/{handover_id}/pendencias/{pendencia_id}/resolver")
def resolver_pendencia(handover_id: int, pendencia_id: int, data: ResolucaoIn,
                       db: Session = Depends(get_db),
                       perms: PermissionService = Depends(get_permissions)):
    h = _handover_ou_404(db, handover_id, perms)
    _aberto(h)
    p = _pendencia_ou_404(h, pendencia_id)
    if p.responsavel_id != perms.user.id:
        perms.exigir(Permission.MANAGE_METADATA, rec_projeto(h.projeto_id))
    if p.resolvida:
        raise HTTPException(400, "Pendência já resolvida")
    p.resolvida, p.resolucao = True, (data.resolucao or "").strip() or None
    p.resolvida_em, p.resolvida_por_id = utcnow(), perms.user.id
    db.commit()
    _auditar(db, perms, h, Action.EDICAO, document_id=p.documento_id,
             before={"pendencia": p.id, "resolvida": False},
             after={"pendencia": p.id, "resolvida": True, "resolucao": p.resolucao},
             metadata={"operacao": "resolver_pendencia"})
    return _detalhe(db, h, perms)


@router.post("/handovers/{handover_id}/pendencias/{pendencia_id}/reabrir")
def reabrir_pendencia(handover_id: int, pendencia_id: int, data: ResolucaoIn,
                      db: Session = Depends(get_db),
                      perms: PermissionService = Depends(get_permissions)):
    h = _handover_ou_404(db, handover_id, perms, Permission.MANAGE_METADATA)
    _aberto(h)
    p = _pendencia_ou_404(h, pendencia_id)
    if not p.resolvida:
        raise HTTPException(400, "Pendência já está aberta")
    antes = {"pendencia": p.id, "resolvida": True, "resolucao": p.resolucao}
    p.resolvida, p.resolvida_em, p.resolvida_por_id = False, None, None
    p.resolucao = (data.resolucao or "").strip() or None
    db.commit()
    _auditar(db, perms, h, Action.EDICAO, document_id=p.documento_id, before=antes,
             after={"pendencia": p.id, "resolvida": False, "motivo": p.resolucao},
             metadata={"operacao": "reabrir_pendencia"})
    return _detalhe(db, h, perms)


# ────────────────────────── conclusão ──────────────────────────

@router.post("/handovers/{handover_id}/concluir")
def concluir(handover_id: int, background: BackgroundTasks, db: Session = Depends(get_db),
             perms: PermissionService = Depends(get_permissions)):
    """Sem pendências, cria o pacote de entrega (emitido) e enfileira o ZIP."""
    h = _handover_ou_404(db, handover_id, perms, Permission.DISTRIBUTE)
    _aberto(h)
    # A entrega leva os documentos inteiros: quem conclui precisa poder
    # baixar cada um — a mesma regra da geração do pacote.
    exigir_download_de_todos(perms, {d.id for _, d in svc.documentos_de_entrega(db, h)})
    try:
        pacote = svc.concluir(db, h, perms.user, perms)
    except (svc.HandoverInvalido, pacotes.PacoteInvalido, ciclo.MudancaRecusada) as e:
        db.rollback()
        raise HTTPException(400, str(e)) from None
    db.commit()
    _auditar(db, perms, h, Action.EDICAO, before={"status": StatusHandover.ABERTO.value},
             after={"status": h.status, "pacote_id": pacote.id,
                    "documentos": sorted(pacotes.documento_ids(pacote))},
             metadata={"operacao": "concluir"})
    registrar(db, Action.CRIACAO, user=perms.user, entity_type="pacote_documental",
              entity_id=pacote.id, project_id=pacote.projeto_id,
              after={"nome": pacote.nome, "tipo": pacote.tipo, "handover_id": h.id})
    solicitar_geracao(db, pacote, perms, background)
    db.refresh(h)
    return _detalhe(db, h, perms)


__all__ = ["router"]
