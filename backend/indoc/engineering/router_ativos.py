"""API de tags de equipamento / ativos (FASE 51).

| operação | exige |
|---|---|
| listar / ver ativo | `read` no projeto do ativo |
| cadastrar / editar / arquivar ativo | `manage_metadata` no projeto |
| ver ativos de um documento | `read` no documento |
| vincular / desvincular documento | `manage_metadata` no documento e `read` no projeto do ativo |

Ativo não é excluído: arquivar (`ativo=false`) tira das listas e preserva os
vínculos e a auditoria — um equipamento desativado continua tendo histórico.
"""
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.core.time import utcnow
from indoc.engineering import ativos as svc
from indoc.engineering.comum import doc_ou_404, projeto_ou_404
from indoc.engineering.models import AssetTag, DocumentoAtivo, PapelDocumento, StatusAtivo
from indoc.permissions.constants import Permission
from indoc.permissions.deps import get_permissions
from indoc.permissions.service import PermissionService, filtrar_por_projetos
from indoc.permissions.service import documento as rec_documento
from indoc.permissions.service import projeto as rec_projeto

router = APIRouter(prefix="/engenharia", tags=["engenharia: ativos"])

CAMPOS_EDITAVEIS = ("tag", "descricao", "classe", "pai_id", "status", "fabricante", "modelo",
                    "numero_serie", "atributos")


class AtivoIn(BaseModel):
    projeto_id: int
    tag: str = Field(min_length=1, max_length=60)
    descricao: Optional[str] = Field(default=None, max_length=500)
    classe: Optional[str] = Field(default=None, max_length=60)
    pai_id: Optional[int] = None
    status: str = StatusAtivo.PROJETADO.value
    fabricante: Optional[str] = Field(default=None, max_length=200)
    modelo: Optional[str] = Field(default=None, max_length=200)
    numero_serie: Optional[str] = Field(default=None, max_length=100)
    atributos: Optional[dict[str, Any]] = None


class AtivoUpdate(BaseModel):
    tag: Optional[str] = Field(default=None, min_length=1, max_length=60)
    descricao: Optional[str] = Field(default=None, max_length=500)
    classe: Optional[str] = Field(default=None, max_length=60)
    pai_id: Optional[int] = None
    status: Optional[str] = None
    fabricante: Optional[str] = Field(default=None, max_length=200)
    modelo: Optional[str] = Field(default=None, max_length=200)
    numero_serie: Optional[str] = Field(default=None, max_length=100)
    atributos: Optional[dict[str, Any]] = None
    ativo: Optional[bool] = None


class VinculoIn(BaseModel):
    ativo_id: int
    papel: str = PapelDocumento.OUTRO.value
    observacao: Optional[str] = Field(default=None, max_length=2000)


class AtivoOut(BaseModel):
    id: int
    projeto_id: int
    projeto: Optional[str] = None
    tag: str
    descricao: Optional[str] = None
    classe: Optional[str] = None
    pai_id: Optional[int] = None
    caminho: list[str] = []
    status: str
    fabricante: Optional[str] = None
    modelo: Optional[str] = None
    numero_serie: Optional[str] = None
    atributos: Optional[dict[str, Any]] = None
    ativo: bool
    criado_em: datetime
    atualizado_em: Optional[datetime] = None
    total_documentos: Optional[int] = None


def _out(a: AssetTag, total: Optional[int] = None) -> dict:
    return {
        "id": a.id, "projeto_id": a.projeto_id, "projeto": a.projeto.nome if a.projeto else None,
        "tag": a.tag, "descricao": a.descricao, "classe": a.classe, "pai_id": a.pai_id,
        "caminho": svc.caminho(a), "status": a.status, "fabricante": a.fabricante,
        "modelo": a.modelo, "numero_serie": a.numero_serie, "atributos": a.atributos,
        "ativo": a.ativo, "criado_em": a.criado_em, "atualizado_em": a.atualizado_em,
        "total_documentos": total,
    }


def _vinculo_out(v: DocumentoAtivo) -> dict:
    d, a = v.documento, v.ativo
    return {
        "id": v.id, "papel": v.papel,
        "papel_rotulo": svc.ROTULOS_PAPEL.get(PapelDocumento(v.papel), v.papel),
        "observacao": v.observacao, "criado_em": v.criado_em,
        "ativo": {"id": a.id, "tag": a.tag, "descricao": a.descricao, "status": a.status,
                  "projeto_id": a.projeto_id},
        "documento": {"id": d.id, "codigo": d.codigo, "titulo": d.nome,
                      "status_documental": d.status_documental,
                      "revisao": d.revisao_atual.rotulo if d.revisao_atual else None} if d else None,
    }


def _ativo_ou_404(db: Session, ativo_id: int, perms: PermissionService,
                  permissao: Permission = Permission.READ) -> AssetTag:
    a = db.query(AssetTag).filter(AssetTag.id == ativo_id).first()
    # Sem leitura no projeto, o ativo "não existe" para o usuário.
    if a is None or not perms.pode(Permission.READ, rec_projeto(a.projeto_id)):
        raise HTTPException(404, "Ativo não encontrado")
    if permissao != Permission.READ:
        perms.exigir(permissao, rec_projeto(a.projeto_id))
    return a


def _contar_documentos(db: Session, ids: list[int], perms: PermissionService) -> dict[int, int]:
    """Documentos LEGÍVEIS por ativo — uma consulta e um filtro de ACL em lote."""
    if not ids:
        return {}
    pares = db.query(DocumentoAtivo.ativo_id, DocumentoAtivo.documento_id).filter(
        DocumentoAtivo.ativo_id.in_(ids)).all()
    legiveis = perms.legiveis({d for _, d in pares})
    contagem: dict[int, set[int]] = {}
    for a, d in pares:
        if d in legiveis:
            contagem.setdefault(a, set()).add(d)
    return {a: len(ds) for a, ds in contagem.items()}


@router.get("/ativos/catalogo")
def catalogo():
    """Papéis de documento e status de ativo, com rótulos."""
    return {
        "papeis": [{"valor": p.value, "rotulo": svc.ROTULOS_PAPEL[p]} for p in PapelDocumento],
        "status": [{"valor": s.value, "rotulo": svc.ROTULOS_STATUS[s]} for s in StatusAtivo],
    }


@router.get("/ativos", response_model=list[AtivoOut])
def listar(projeto_id: Optional[int] = None, q: Optional[str] = None,
           classe: Optional[str] = None, status: Optional[str] = None,
           pai_id: Optional[int] = None, incluir_arquivados: bool = False,
           limite: int = 500, db: Session = Depends(get_db),
           perms: PermissionService = Depends(get_permissions)):
    consulta = filtrar_por_projetos(db.query(AssetTag), AssetTag.projeto_id, perms)
    if projeto_id:
        consulta = consulta.filter(AssetTag.projeto_id == projeto_id)
    if not incluir_arquivados:
        consulta = consulta.filter(AssetTag.ativo.is_(True))
    if classe:
        consulta = consulta.filter(func.lower(AssetTag.classe) == classe.lower())
    if status:
        consulta = consulta.filter(AssetTag.status == status)
    if pai_id:
        consulta = consulta.filter(AssetTag.pai_id == pai_id)
    if q:
        termo = f"%{q.strip()}%"
        consulta = consulta.filter(or_(AssetTag.tag.ilike(termo), AssetTag.descricao.ilike(termo)))
    lista = consulta.order_by(AssetTag.tag).limit(max(1, min(limite, 2000))).all()
    totais = _contar_documentos(db, [a.id for a in lista], perms)
    return [_out(a, totais.get(a.id, 0)) for a in lista]


@router.post("/ativos", response_model=AtivoOut, status_code=201)
def criar(data: AtivoIn, db: Session = Depends(get_db),
          perms: PermissionService = Depends(get_permissions)):
    perms.exigir(Permission.MANAGE_METADATA, rec_projeto(data.projeto_id))
    projeto_ou_404(db, data.projeto_id)
    try:
        tag = svc.normalizar_tag(data.tag)
        status = svc.validar_status(data.status)
        svc.validar_pai(db, None, data.projeto_id, data.pai_id)
    except svc.AtivoInvalido as e:
        raise HTTPException(400, str(e)) from None
    a = AssetTag(**{**data.model_dump(), "tag": tag, "status": status},
                 criado_por_id=perms.user.id)
    db.add(a)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, f"Já existe o ativo {tag} neste projeto") from None
    db.refresh(a)
    registrar(db, Action.CRIACAO, user=perms.user, entity_type="ativo", entity_id=a.id,
              project_id=a.projeto_id, after={"tag": a.tag, "status": a.status})
    return _out(a, 0)


@router.get("/ativos/{ativo_id}")
def detalhe(ativo_id: int, db: Session = Depends(get_db),
            perms: PermissionService = Depends(get_permissions)):
    """O ativo, os filhos e os documentos (legíveis) agrupados por papel."""
    a = _ativo_ou_404(db, ativo_id, perms)
    vinculos = svc.documentos_do_ativo(db, a.id, perms)
    filhos = db.query(AssetTag).filter(AssetTag.pai_id == a.id).order_by(AssetTag.tag).all()
    por_papel: dict[str, list] = {}
    for v in sorted(vinculos, key=lambda v: (v.papel, v.documento.codigo)):
        por_papel.setdefault(v.papel, []).append(_vinculo_out(v))
    return {
        **_out(a, len({v.documento_id for v in vinculos})),
        "filhos": [{"id": f.id, "tag": f.tag, "descricao": f.descricao, "status": f.status,
                    "ativo": f.ativo} for f in filhos],
        "documentos": [{"papel": p, "rotulo": svc.ROTULOS_PAPEL.get(PapelDocumento(p), p),
                        "itens": itens} for p, itens in por_papel.items()],
    }


@router.put("/ativos/{ativo_id}", response_model=AtivoOut)
def atualizar(ativo_id: int, data: AtivoUpdate, db: Session = Depends(get_db),
              perms: PermissionService = Depends(get_permissions)):
    a = _ativo_ou_404(db, ativo_id, perms, Permission.MANAGE_METADATA)
    informados = data.model_dump(exclude_unset=True)
    try:
        if "tag" in informados:
            informados["tag"] = svc.normalizar_tag(informados["tag"])
        if "status" in informados:
            informados["status"] = svc.validar_status(informados["status"])
        if "pai_id" in informados:
            svc.validar_pai(db, a, a.projeto_id, informados["pai_id"])
    except svc.AtivoInvalido as e:
        raise HTTPException(400, str(e)) from None
    antes = {k: getattr(a, k) for k in informados}
    for k, v in informados.items():
        setattr(a, k, v)
    a.atualizado_em = utcnow()
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Já existe um ativo com esta tag neste projeto") from None
    db.refresh(a)
    registrar(db, Action.EDICAO, user=perms.user, entity_type="ativo", entity_id=a.id,
              project_id=a.projeto_id, before=antes, after=informados)
    return _out(a)


@router.delete("/ativos/{ativo_id}", response_model=AtivoOut)
def arquivar(ativo_id: int, db: Session = Depends(get_db),
             perms: PermissionService = Depends(get_permissions)):
    """Arquiva (não exclui): vínculos e histórico permanecem."""
    a = _ativo_ou_404(db, ativo_id, perms, Permission.MANAGE_METADATA)
    a.ativo = False
    a.atualizado_em = utcnow()
    db.commit()
    db.refresh(a)
    registrar(db, Action.EDICAO, user=perms.user, entity_type="ativo", entity_id=a.id,
              project_id=a.projeto_id, before={"ativo": True}, after={"ativo": False},
              metadata={"operacao": "arquivar"})
    return _out(a)


# ────────────────────────── vínculos com documentos ──────────────────────────

@router.get("/documentos/{doc_id}/ativos")
def ativos_do_documento(doc_id: int, db: Session = Depends(get_db),
                        perms: PermissionService = Depends(get_permissions)):
    perms.exigir(Permission.READ, rec_documento(doc_id))
    doc_ou_404(db, doc_id)
    vinculos = svc.ativos_do_documento(db, doc_id, perms)
    return [_vinculo_out(v) for v in sorted(vinculos, key=lambda v: (v.ativo.tag, v.papel))]


@router.post("/documentos/{doc_id}/ativos", status_code=201)
def vincular(doc_id: int, data: VinculoIn, db: Session = Depends(get_db),
             perms: PermissionService = Depends(get_permissions)):
    perms.exigir(Permission.MANAGE_METADATA, rec_documento(doc_id))
    doc = doc_ou_404(db, doc_id)
    a = _ativo_ou_404(db, data.ativo_id, perms)
    try:
        papel = svc.validar_papel(data.papel)
    except svc.AtivoInvalido as e:
        raise HTTPException(400, str(e)) from None
    v = DocumentoAtivo(documento_id=doc.id, ativo_id=a.id, papel=papel,
                       observacao=(data.observacao or "").strip() or None,
                       criado_por_id=perms.user.id)
    db.add(v)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, f"{doc.codigo} já está vinculado a {a.tag} como {papel}") \
            from None
    db.refresh(v)
    registrar(db, Action.ALTERACAO_METADATA, user=perms.user, entity_type="documento_ativo",
              entity_id=v.id, project_id=doc.projeto_id, document_id=doc.id,
              after={"ativo": a.tag, "ativo_id": a.id, "papel": papel},
              metadata={"operacao": "vincular_ativo"})
    return _vinculo_out(v)


@router.delete("/vinculos-ativo/{vinculo_id}")
def desvincular(vinculo_id: int, db: Session = Depends(get_db),
                perms: PermissionService = Depends(get_permissions)):
    v = db.query(DocumentoAtivo).filter(DocumentoAtivo.id == vinculo_id).first()
    if v is None:
        raise HTTPException(404, "Vínculo não encontrado")
    perms.exigir(Permission.MANAGE_METADATA, rec_documento(v.documento_id))
    antes = {"ativo": v.ativo.tag, "ativo_id": v.ativo_id, "papel": v.papel}
    doc_id = v.documento_id
    projeto_id = v.documento.projeto_id if v.documento else None
    db.delete(v)
    db.commit()
    registrar(db, Action.ALTERACAO_METADATA, user=perms.user, entity_type="documento_ativo",
              entity_id=vinculo_id, project_id=projeto_id, document_id=doc_id, before=antes,
              metadata={"operacao": "desvincular_ativo"})
    return {"ok": True}


__all__ = ["router"]
