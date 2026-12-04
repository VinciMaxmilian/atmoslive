"""API de templates de projeto (FASE 81).

Admin, como a criação de projeto (`POST /hierarquia/projetos`): aplicar um
template cria projeto, concede ACL e pode criar fluxo e item de taxonomia.

| Operação | |
|---|---|
| `GET /templates-projeto` | lista, com o resumo do conteúdo |
| `POST /templates-projeto` | salva a partir de um projeto existente |
| `GET /templates-projeto/{id}` | detalhe com o conteúdo |
| `PUT /templates-projeto/{id}` | nome, descrição, ativo |
| `POST /templates-projeto/{id}/atualizar` | fotografa de novo o projeto de origem |
| `POST /templates-projeto/{id}/aplicar` | cria projeto (ou aplica em um existente) |
| `GET /templates-projeto/{id}/aplicacoes` | onde foi aplicado |

Excluir não existe: um template aplicado é a origem documentada de projetos;
desativar o tira da lista de aplicação.
"""
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.core.time import utcnow
from indoc.hierarchy.models import Area, Projeto
from indoc.permissions.deps import exige_admin
from indoc.permissions.service import PermissionService
from indoc.projtemplates import service
from indoc.projtemplates.models import AplicacaoTemplateProjeto, TemplateProjeto
from indoc.users.models import User

router = APIRouter(prefix="/templates-projeto", tags=["templates-projeto"])


class TemplateIn(BaseModel):
    nome: str = Field(min_length=1, max_length=200)
    descricao: Optional[str] = Field(default=None, max_length=4000)
    projeto_id: int
    fluxo_ids: list[int] = Field(default_factory=list, max_length=20)
    incluir_acl: bool = True
    incluir_handover: bool = True
    incluir_listas: bool = True


class TemplateUpdate(BaseModel):
    nome: Optional[str] = Field(default=None, min_length=1, max_length=200)
    descricao: Optional[str] = Field(default=None, max_length=4000)
    ativo: Optional[bool] = None


class AtualizarIn(BaseModel):
    fluxo_ids: Optional[list[int]] = None
    incluir_acl: bool = True
    incluir_handover: bool = True
    incluir_listas: bool = True


class AplicarIn(BaseModel):
    """Projeto novo (`nome` + `area_id`) ou existente (`projeto_id`)."""

    projeto_id: Optional[int] = None
    nome: Optional[str] = Field(default=None, min_length=1, max_length=200)
    codigo: Optional[str] = Field(default=None, max_length=30)
    area_id: Optional[int] = None

    @model_validator(mode="after")
    def _um_dos_dois(self):
        if self.projeto_id is None and not (self.nome and self.area_id):
            raise ValueError("informe projeto_id, ou nome e area_id para criar o projeto")
        return self


class TemplateOut(BaseModel):
    id: int
    nome: str
    descricao: Optional[str] = None
    ativo: bool
    origem_projeto_id: Optional[int] = None
    origem_projeto: Optional[str] = None
    criado_em: datetime
    criado_por: Optional[str] = None
    atualizado_em: Optional[datetime] = None
    aplicacoes: int = 0
    resumo: dict[str, Any]


class TemplateDetalheOut(TemplateOut):
    conteudo: dict[str, Any]


class AplicacaoOut(BaseModel):
    template_id: int
    projeto_id: int
    projeto: Optional[str] = None
    ja_aplicado: bool = False
    aplicado_em: datetime
    aplicado_por: Optional[str] = None
    resumo: Optional[dict[str, Any]] = None


def _out(db: Session, t: TemplateProjeto) -> dict:
    origem = db.get(Projeto, t.origem_projeto_id) if t.origem_projeto_id else None
    autor = db.get(User, t.criado_por_id) if t.criado_por_id else None
    return {
        "id": t.id, "nome": t.nome, "descricao": t.descricao, "ativo": t.ativo,
        "origem_projeto_id": t.origem_projeto_id, "origem_projeto": origem.nome if origem else None,
        "criado_em": t.criado_em, "criado_por": autor.username if autor else None,
        "atualizado_em": t.atualizado_em,
        "aplicacoes": db.query(AplicacaoTemplateProjeto).filter(
            AplicacaoTemplateProjeto.template_id == t.id).count(),
        "resumo": service.resumo_conteudo(t.conteudo_json or {}),
    }


def _aplicacao_out(db: Session, a: AplicacaoTemplateProjeto, ja_aplicado: bool) -> dict:
    p = db.get(Projeto, a.projeto_id)
    autor = db.get(User, a.aplicado_por_id) if a.aplicado_por_id else None
    return {"template_id": a.template_id, "projeto_id": a.projeto_id,
            "projeto": p.nome if p else None, "ja_aplicado": ja_aplicado,
            "aplicado_em": a.aplicado_em, "aplicado_por": autor.username if autor else None,
            "resumo": a.resumo_json}


def _template_ou_404(db: Session, template_id: int) -> TemplateProjeto:
    t = db.get(TemplateProjeto, template_id)
    if t is None:
        raise HTTPException(404, "Template não encontrado")
    return t


def _projeto_ou_400(db: Session, projeto_id: int) -> Projeto:
    p = db.get(Projeto, projeto_id)
    if p is None:
        raise HTTPException(400, "Projeto não encontrado")
    return p


def _nome_livre(db: Session, nome: str, exceto: Optional[int] = None) -> None:
    q = db.query(TemplateProjeto.id).filter(TemplateProjeto.nome == nome)
    if exceto is not None:
        q = q.filter(TemplateProjeto.id != exceto)
    if q.first():
        raise HTTPException(409, "Já existe template com este nome")


@router.get("", response_model=list[TemplateOut])
def listar(incluir_inativos: bool = False, db: Session = Depends(get_db),
           _: PermissionService = Depends(exige_admin)):
    q = db.query(TemplateProjeto)
    if not incluir_inativos:
        q = q.filter(TemplateProjeto.ativo.is_(True))
    return [_out(db, t) for t in q.order_by(TemplateProjeto.nome).all()]


@router.post("", response_model=TemplateOut, status_code=201)
def salvar(data: TemplateIn, db: Session = Depends(get_db),
           perms: PermissionService = Depends(exige_admin)):
    projeto = _projeto_ou_400(db, data.projeto_id)
    _nome_livre(db, data.nome)
    try:
        conteudo = service.montar(db, projeto, fluxo_ids=data.fluxo_ids, incluir_acl=data.incluir_acl,
                                  incluir_handover=data.incluir_handover,
                                  incluir_listas=data.incluir_listas)
    except service.TemplateInvalido as e:
        raise HTTPException(400, str(e)) from None
    t = TemplateProjeto(nome=data.nome, descricao=data.descricao, conteudo_json=conteudo,
                        origem_projeto_id=projeto.id, criado_por_id=perms.user.id)
    db.add(t)
    db.flush()
    registrar(db, Action.CONFIGURACAO, user=perms.user, entity_type="template_projeto",
              entity_id=t.id, project_id=projeto.id,
              after={"nome": t.nome, "resumo": service.resumo_conteudo(conteudo)},
              metadata={"operacao": "salvar"}, commit=False)
    db.commit()
    db.refresh(t)
    return _out(db, t)


@router.get("/{template_id}", response_model=TemplateDetalheOut)
def detalhe(template_id: int, db: Session = Depends(get_db),
            _: PermissionService = Depends(exige_admin)):
    t = _template_ou_404(db, template_id)
    return {**_out(db, t), "conteudo": t.conteudo_json}


@router.put("/{template_id}", response_model=TemplateOut)
def editar(template_id: int, data: TemplateUpdate, db: Session = Depends(get_db),
           perms: PermissionService = Depends(exige_admin)):
    t = _template_ou_404(db, template_id)
    antes = {"nome": t.nome, "descricao": t.descricao, "ativo": t.ativo}
    if data.nome is not None:
        _nome_livre(db, data.nome, exceto=t.id)
        t.nome = data.nome
    if data.descricao is not None:
        t.descricao = data.descricao
    if data.ativo is not None:
        t.ativo = data.ativo
    t.atualizado_em = utcnow()
    registrar(db, Action.CONFIGURACAO, user=perms.user, entity_type="template_projeto",
              entity_id=t.id, before=antes,
              after={"nome": t.nome, "descricao": t.descricao, "ativo": t.ativo},
              metadata={"operacao": "editar"}, commit=False)
    db.commit()
    return _out(db, t)


@router.post("/{template_id}/atualizar", response_model=TemplateOut)
def atualizar(template_id: int, data: AtualizarIn, db: Session = Depends(get_db),
              perms: PermissionService = Depends(exige_admin)):
    """Fotografa de novo o projeto de origem (o template não acompanha sozinho)."""
    t = _template_ou_404(db, template_id)
    if t.origem_projeto_id is None:
        raise HTTPException(409, "O projeto de origem não existe mais")
    projeto = _projeto_ou_400(db, t.origem_projeto_id)
    fluxos_atuais = [f["nome"] for f in (t.conteudo_json or {}).get("fluxos") or []]
    if data.fluxo_ids is None:
        from indoc.workflow.models import Fluxo

        ids = [i for (i,) in db.query(Fluxo.id).filter(Fluxo.nome.in_(fluxos_atuais)).all()] \
            if fluxos_atuais else []
    else:
        ids = data.fluxo_ids
    antes = service.resumo_conteudo(t.conteudo_json or {})
    try:
        t.conteudo_json = service.montar(db, projeto, fluxo_ids=ids, incluir_acl=data.incluir_acl,
                                         incluir_handover=data.incluir_handover,
                                         incluir_listas=data.incluir_listas)
    except service.TemplateInvalido as e:
        raise HTTPException(400, str(e)) from None
    t.atualizado_em = utcnow()
    registrar(db, Action.CONFIGURACAO, user=perms.user, entity_type="template_projeto",
              entity_id=t.id, project_id=projeto.id, before={"resumo": antes},
              after={"resumo": service.resumo_conteudo(t.conteudo_json)},
              metadata={"operacao": "atualizar"}, commit=False)
    db.commit()
    return _out(db, t)


@router.post("/{template_id}/aplicar", response_model=AplicacaoOut)
def aplicar(template_id: int, data: AplicarIn, db: Session = Depends(get_db),
            perms: PermissionService = Depends(exige_admin)):
    """Idempotente: repetir a chamada (mesmo projeto, ou mesmo nome na mesma
    área) devolve a aplicação já feita com `ja_aplicado=true`, sem duplicar."""
    t = _template_ou_404(db, template_id)
    if data.projeto_id is not None:
        projeto = _projeto_ou_400(db, data.projeto_id)
    else:
        if db.get(Area, data.area_id) is None:
            raise HTTPException(400, "Área não encontrada")
        projeto = db.query(Projeto).filter(Projeto.area_id == data.area_id,
                                           Projeto.nome == data.nome).first()
        if projeto is not None and service.aplicacao(db, t.id, projeto.id) is None:
            raise HTTPException(409, f"Já existe o projeto '{data.nome}' nesta área. Para aplicar o "
                                     "template nele, informe projeto_id.")

    if projeto is not None:
        feita = service.aplicacao(db, t.id, projeto.id)
        if feita is not None:
            return _aplicacao_out(db, feita, ja_aplicado=True)
    if not t.ativo:
        raise HTTPException(409, "Template desativado")

    novo = projeto is None
    if novo:
        projeto = Projeto(nome=data.nome, codigo=data.codigo, area_id=data.area_id)
        db.add(projeto)
        db.flush()
    try:
        resumo = service.aplicar(db, t, projeto, perms.user)
        registrar(db, Action.CONFIGURACAO, user=perms.user, entity_type="template_projeto",
                  entity_id=t.id, project_id=projeto.id,
                  after={"projeto": projeto.nome, "projeto_criado": novo, "resumo": resumo},
                  metadata={"operacao": "aplicar"}, commit=False)
        db.commit()
    except service.TemplateInvalido as e:
        db.rollback()
        raise HTTPException(409, str(e)) from None
    except IntegrityError:
        # Duas aplicações simultâneas: a unique (template, projeto) segura a
        # segunda, que devolve a primeira.
        db.rollback()
        alvo = data.projeto_id or (db.query(Projeto.id).filter(
            Projeto.area_id == data.area_id, Projeto.nome == data.nome).scalar())
        feita = service.aplicacao(db, t.id, alvo) if alvo else None
        if feita is None:
            raise HTTPException(409, "Não foi possível aplicar o template (conflito no banco)") from None
        return _aplicacao_out(db, feita, ja_aplicado=True)
    return _aplicacao_out(db, service.aplicacao(db, t.id, projeto.id), ja_aplicado=False)


@router.get("/{template_id}/aplicacoes", response_model=list[AplicacaoOut])
def aplicacoes(template_id: int, db: Session = Depends(get_db),
               _: PermissionService = Depends(exige_admin)):
    _template_ou_404(db, template_id)
    itens = (db.query(AplicacaoTemplateProjeto)
             .filter(AplicacaoTemplateProjeto.template_id == template_id)
             .order_by(AplicacaoTemplateProjeto.aplicado_em.desc()).all())
    return [_aplicacao_out(db, a, ja_aplicado=False) for a in itens]


__all__ = ["router"]
