"""API do form builder, layout de tela e regras de negócio (FASES 46–48).

Configuração exige `manage_metadata`; ler a definição de um formulário, só
estar autenticado (a tela precisa dela para desenhar o documento).
"""
import re
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

import schemas as schemas_legado
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.documents.models import CampoFormulario, Documento, TipoDocumento, ValorCampo
from indoc.forms import service, validacao
from indoc.forms.models import LayoutCampo, RegraNegocio
from indoc.permissions.constants import Permission
from indoc.permissions.deps import exige, get_permissions
from indoc.permissions.service import PermissionService
from indoc.permissions.service import documento as rec_documento
from indoc.rules import engine

router = APIRouter(prefix="/formularios", tags=["formularios"])
_admin = exige(Permission.MANAGE_METADATA)


class CampoIn(BaseModel):
    nome: str = Field(min_length=1, max_length=200)
    tipo: str = "text"
    opcoes: Optional[list[str]] = None
    ordem: int = 0
    ajuda: Optional[str] = None
    secao: Optional[str] = Field(default=None, max_length=100)
    obrigatorio: bool = False
    regex: Optional[str] = Field(default=None, max_length=300)
    minimo: Optional[float] = None
    maximo: Optional[float] = None
    valor_padrao: Optional[str] = None
    visivel_se: Optional[dict] = None
    taxonomia_slug: Optional[str] = None
    ativo: bool = True


class LayoutIn(BaseModel):
    campo: str
    rotulo: Optional[str] = Field(default=None, max_length=200)
    visivel: bool = True
    obrigatorio: bool = False
    secao: Optional[str] = Field(default=None, max_length=100)
    ordem: int = 0


class RegraIn(BaseModel):
    nome: str = Field(min_length=2, max_length=200)
    tipo_documento_id: Optional[int] = None
    projeto_id: Optional[int] = None
    condicao_json: Optional[dict] = None
    efeito_json: dict
    ativo: bool = True


class ValidarIn(BaseModel):
    valores: dict[int, Optional[str]] = {}


def _tipo_ou_404(db: Session, tipo_id: int) -> TipoDocumento:
    t = db.query(TipoDocumento).filter(TipoDocumento.id == tipo_id).first()
    if t is None:
        raise HTTPException(404, "Tipo de documento não encontrado")
    return t


def _validar_campo(db: Session, data: CampoIn) -> None:
    if data.tipo not in validacao.TIPOS:
        raise HTTPException(400, f"Tipo inválido. Use um de {list(validacao.TIPOS)}")
    if data.tipo in validacao.TIPOS_COM_OPCOES and not data.opcoes:
        raise HTTPException(400, f"'{data.tipo}' exige opções")
    if data.tipo == "taxonomia":
        from indoc.taxonomy.models import Taxonomy
        if not data.taxonomia_slug or not db.query(Taxonomy.id).filter(
                Taxonomy.slug == data.taxonomia_slug).first():
            raise HTTPException(400, "'taxonomia' exige uma taxonomia existente")
    if data.regex:
        try:
            re.compile(data.regex)
        except re.error as e:
            raise HTTPException(400, f"Regex inválida: {e}") from None
    if data.minimo is not None and data.maximo is not None and data.minimo > data.maximo:
        raise HTTPException(400, "Mínimo maior que o máximo")
    try:
        engine.validar(data.visivel_se)
    except engine.RegraInvalida as e:
        raise HTTPException(400, f"Condição de visibilidade inválida: {e}") from None
    if data.valor_padrao:
        provisorio = CampoFormulario(**data.model_dump(exclude={"ativo"}))
        try:
            validacao.normalizar(db, provisorio, data.valor_padrao)
        except validacao.ValorInvalido as e:
            raise HTTPException(400, f"Valor padrão inválido: {e}") from None


# ────────────────────────── definição ──────────────────────────

@router.get("/tipos/{tipo_id}")
def definicao(tipo_id: int, db: Session = Depends(get_db),
              _: PermissionService = Depends(get_permissions)):
    _tipo_ou_404(db, tipo_id)
    return {**service.definicao(db, tipo_id), "tipos_de_campo": list(validacao.TIPOS)}


@router.put("/tipos/{tipo_id}/layout")
def salvar_layout(tipo_id: int, itens: list[LayoutIn], db: Session = Depends(get_db),
                  perms=Depends(_admin)):
    """Rótulo, visibilidade, obrigatoriedade, seção e ordem dos campos sistêmicos."""
    _tipo_ou_404(db, tipo_id)
    for item in itens:
        if item.campo not in Documento.CAMPOS_SISTEMICOS:
            raise HTTPException(400, f"Campo sistêmico desconhecido: {item.campo}")
        if item.campo in validacao.SISTEMICOS_FIXOS and not item.visivel:
            raise HTTPException(400, f"'{item.campo}' identifica o documento e não pode ser ocultado")
        if item.obrigatorio and not item.visivel:
            raise HTTPException(400, f"'{item.campo}': obrigatório e oculto ao mesmo tempo")
    existentes = {lc.campo: lc for lc in db.query(LayoutCampo).filter(
        LayoutCampo.tipo_documento_id == tipo_id)}
    for item in itens:
        lc = existentes.get(item.campo) or LayoutCampo(tipo_documento_id=tipo_id, campo=item.campo)
        for k, v in item.model_dump().items():
            setattr(lc, k, v)
        db.add(lc)
    db.commit()
    registrar(db, Action.EDICAO, user=perms.user, entity_type="layout_formulario",
              entity_id=tipo_id, after={i.campo: i.model_dump() for i in itens})
    return service.definicao(db, tipo_id)


# ────────────────────────── campos dinâmicos ──────────────────────────

@router.post("/tipos/{tipo_id}/campos", status_code=201)
def criar_campo(tipo_id: int, data: CampoIn, db: Session = Depends(get_db), perms=Depends(_admin)):
    _tipo_ou_404(db, tipo_id)
    _validar_campo(db, data)
    c = CampoFormulario(tipo_documento_id=tipo_id, **data.model_dump())
    db.add(c)
    db.commit()
    db.refresh(c)
    registrar(db, Action.CRIACAO, user=perms.user, entity_type="campo_formulario",
              entity_id=c.id, after=service.campo_out(c))
    return service.campo_out(c)


@router.put("/campos/{campo_id}")
def atualizar_campo(campo_id: int, data: CampoIn, db: Session = Depends(get_db),
                    perms=Depends(_admin)):
    c = db.query(CampoFormulario).filter(CampoFormulario.id == campo_id).first()
    if c is None:
        raise HTTPException(404, "Campo não encontrado")
    _validar_campo(db, data)
    if data.tipo != c.tipo and db.query(ValorCampo.id).filter(ValorCampo.campo_id == c.id).first():
        # Trocar o tipo de um campo com valores deixaria valores fora da forma
        # canônica do novo tipo. Crie outro campo e desative este.
        raise HTTPException(400, "Campo com valores não muda de tipo; crie outro e desative este")
    antes = service.campo_out(c)
    for k, v in data.model_dump().items():
        setattr(c, k, v)
    db.commit()
    db.refresh(c)
    registrar(db, Action.EDICAO, user=perms.user, entity_type="campo_formulario",
              entity_id=c.id, before=antes, after=service.campo_out(c))
    return service.campo_out(c)


@router.delete("/campos/{campo_id}")
def remover_campo(campo_id: int, db: Session = Depends(get_db), perms=Depends(_admin)):
    """Com valores gravados, o campo é DESATIVADO, não apagado — os valores são histórico."""
    c = db.query(CampoFormulario).filter(CampoFormulario.id == campo_id).first()
    if c is None:
        raise HTTPException(404, "Campo não encontrado")
    tem_valor = db.query(ValorCampo.id).filter(ValorCampo.campo_id == c.id).first() is not None
    antes = service.campo_out(c)
    if tem_valor:
        c.ativo = False
    else:
        db.delete(c)
    db.commit()
    registrar(db, Action.EDICAO if tem_valor else Action.EXCLUSAO, user=perms.user,
              entity_type="campo_formulario", entity_id=campo_id, before=antes,
              metadata={"operacao": "desativacao" if tem_valor else "exclusao"})
    return {"ok": True, "desativado": tem_valor}


# ────────────────────────── regras de negócio (FASE 48) ──────────────────────────

def _regra_out(r: RegraNegocio) -> dict:
    return {"id": r.id, "nome": r.nome, "tipo_documento_id": r.tipo_documento_id,
            "projeto_id": r.projeto_id, "condicao_json": r.condicao_json,
            "condicao_descrita": engine.descrever(r.condicao_json),
            "efeito_json": r.efeito_json, "ativo": r.ativo}


def _validar_regra(data: RegraIn) -> None:
    try:
        engine.validar(data.condicao_json)
        service.validar_efeito(data.efeito_json)
    except (engine.RegraInvalida, ValueError) as e:
        raise HTTPException(400, str(e)) from None


@router.get("/regras")
def listar_regras(db: Session = Depends(get_db), _=Depends(_admin)):
    return [_regra_out(r) for r in db.query(RegraNegocio).order_by(RegraNegocio.id)]


@router.post("/regras", status_code=201)
def criar_regra(data: RegraIn, db: Session = Depends(get_db), perms=Depends(_admin)):
    _validar_regra(data)
    r = RegraNegocio(**data.model_dump(), created_by_id=perms.user.id)
    db.add(r)
    db.commit()
    db.refresh(r)
    registrar(db, Action.CRIACAO, user=perms.user, entity_type="regra_negocio",
              entity_id=r.id, after=_regra_out(r))
    return _regra_out(r)


@router.put("/regras/{regra_id}")
def atualizar_regra(regra_id: int, data: RegraIn, db: Session = Depends(get_db),
                    perms=Depends(_admin)):
    r = db.query(RegraNegocio).filter(RegraNegocio.id == regra_id).first()
    if r is None:
        raise HTTPException(404, "Regra não encontrada")
    _validar_regra(data)
    antes = _regra_out(r)
    for k, v in data.model_dump().items():
        setattr(r, k, v)
    db.commit()
    db.refresh(r)
    registrar(db, Action.EDICAO, user=perms.user, entity_type="regra_negocio",
              entity_id=r.id, before=antes, after=_regra_out(r))
    return _regra_out(r)


@router.delete("/regras/{regra_id}", response_model=schemas_legado.OkOut)
def remover_regra(regra_id: int, db: Session = Depends(get_db), perms=Depends(_admin)):
    r = db.query(RegraNegocio).filter(RegraNegocio.id == regra_id).first()
    if r is None:
        raise HTTPException(404, "Regra não encontrada")
    antes = _regra_out(r)
    db.delete(r)
    db.commit()
    registrar(db, Action.EXCLUSAO, user=perms.user, entity_type="regra_negocio",
              entity_id=regra_id, before=antes)
    return {"ok": True}


# ────────────────────────── formulário de um documento ──────────────────────────

def _doc_legivel(db: Session, doc_id: int, perms: PermissionService) -> Documento:
    perms.exigir(Permission.READ, rec_documento(doc_id))
    doc = db.query(Documento).filter(Documento.id == doc_id).first()
    if doc is None:
        raise HTTPException(404, "Documento não encontrado")
    return doc


@router.get("/documentos/{doc_id}")
def formulario_do_documento(doc_id: int, db: Session = Depends(get_db),
                            perms: PermissionService = Depends(get_permissions)):
    """Definição + valores + visibilidade já avaliada no servidor."""
    doc = _doc_legivel(db, doc_id, perms)
    definicao_ = service.definicao(db, doc.tipo_documento_id)
    valores = {v.campo_id: v.valor for v in db.query(ValorCampo).filter(ValorCampo.documento_id == doc.id)}
    contexto = engine.contexto_do_documento(db, doc, perms.user)
    campos_obj = {c.id: c for c in db.query(CampoFormulario).filter(
        CampoFormulario.tipo_documento_id == doc.tipo_documento_id)}
    campos = []
    for c in definicao_["campos"]:
        if not c["ativo"] and c["id"] not in valores:
            continue
        valor = valores.get(c["id"])
        campos.append({**c, "valor": valor if valor is not None else c["valor_padrao"],
                       "preenchido": valor is not None,
                       "visivel": validacao.visivel(campos_obj[c["id"]], contexto)})
    sistemicos = [{**s, "valor": _serializar(getattr(doc, s["campo"], None))}
                  for s in definicao_["sistemicos"]]
    return {"documento_id": doc.id, "tipo_documento_id": doc.tipo_documento_id,
            "sistemicos": sistemicos, "campos": campos}


def _serializar(v: Any):
    return v.isoformat() if hasattr(v, "isoformat") else v


@router.post("/documentos/{doc_id}/validar")
def validar_documento(doc_id: int, data: ValidarIn, db: Session = Depends(get_db),
                      perms: PermissionService = Depends(get_permissions)):
    """Simula a gravação: erros e avisos sem salvar nada."""
    doc = _doc_legivel(db, doc_id, perms)
    res, _ = service.validar(db, doc, perms.user, data.valores)
    db.rollback()
    return {"ok": res.ok, "erros": res.erros, "avisos": res.avisos}


__all__ = ["router"]
