"""API de assinatura (FASE 36).

| operação | exige |
|---|---|
| listar / verificar | `read` no documento |
| assinar | `sign` no documento + senha reconfirmada |
| revogar | ser o signatário, ou `manage_metadata` no documento |
"""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload

import config
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.auth.password import verify_password
from indoc.collab import notificacoes
from indoc.collab.models import TipoNotificacao
from indoc.permissions.constants import Permission
from indoc.permissions.deps import get_permissions
from indoc.permissions.service import PermissionService
from indoc.permissions.service import documento as rec_documento
from indoc.signature import service
from indoc.signature.models import AssinaturaDocumento
from indoc.signature.providers import PROVEDORES

router = APIRouter(tags=["assinatura"])


class AssinarIn(BaseModel):
    papel: str
    revisao_id: Optional[int] = None
    comentario: Optional[str] = Field(default=None, max_length=2000)
    senha: Optional[str] = None
    provedor: str = "interna"


class RevogarIn(BaseModel):
    motivo: str = Field(min_length=3, max_length=2000)


class AssinaturaOut(BaseModel):
    id: int
    documento_id: int
    revisao_id: int
    revisao: Optional[str] = None
    signatario_id: int
    signatario: str
    papel: str
    comentario: Optional[str] = None
    provedor: str
    assinado_em: datetime
    ip: Optional[str] = None
    status: str
    revogada_em: Optional[datetime] = None
    revogada_por: Optional[str] = None
    motivo_revogacao: Optional[str] = None
    checksum_manifesto: str
    arquivos: list[dict] = []


def _out(a: AssinaturaDocumento) -> dict:
    return {
        "id": a.id, "documento_id": a.documento_id, "revisao_id": a.revisao_id,
        "revisao": a.manifesto_json.get("revisao"), "signatario_id": a.signatario_id,
        "signatario": a.signatario_nome, "papel": a.papel, "comentario": a.comentario,
        "provedor": a.provedor, "assinado_em": a.assinado_em, "ip": a.ip, "status": a.status,
        "revogada_em": a.revogada_em,
        "revogada_por": a.revogada_por.username if a.revogada_por else None,
        "motivo_revogacao": a.motivo_revogacao, "checksum_manifesto": a.checksum_manifesto,
        "arquivos": a.manifesto_json.get("arquivos", []),
    }


def _assinatura_ou_404(db: Session, assinatura_id: int) -> AssinaturaDocumento:
    a = db.query(AssinaturaDocumento).options(joinedload(AssinaturaDocumento.revogada_por)) \
        .filter(AssinaturaDocumento.id == assinatura_id).first()
    if a is None:
        raise HTTPException(404, "Assinatura não encontrada")
    return a


@router.get("/assinaturas/provedores")
def provedores(_=Depends(get_permissions)):
    """Provedores conhecidos e se estão disponíveis — a tela mostra o que falta."""
    return [
        {"nome": p.nome, "rotulo": p.rotulo, "descricao": p.descricao,
         "disponivel": p.disponivel(), "validade_juridica_externa": p.validade_juridica_externa}
        for p in PROVEDORES.values()
    ]


@router.get("/documentos/{doc_id}/assinaturas", response_model=list[AssinaturaOut])
def listar(doc_id: int, db: Session = Depends(get_db),
           perms: PermissionService = Depends(get_permissions)):
    perms.exigir(Permission.READ, rec_documento(doc_id))
    linhas = db.query(AssinaturaDocumento).options(
        joinedload(AssinaturaDocumento.revogada_por)
    ).filter(AssinaturaDocumento.documento_id == doc_id) \
        .order_by(AssinaturaDocumento.assinado_em.desc(), AssinaturaDocumento.id.desc()).all()
    return [_out(a) for a in linhas]


@router.post("/documentos/{doc_id}/assinaturas", response_model=AssinaturaOut, status_code=201)
def assinar(doc_id: int, data: AssinarIn, db: Session = Depends(get_db),
            perms: PermissionService = Depends(get_permissions)):
    """Assina a revisão (a atual, se nenhuma for indicada).

    A senha é pedida de novo: a sessão aberta numa máquina esquecida destravada
    não pode bastar para assinar em nome de alguém.
    """
    from indoc.documents.models import Documento
    from indoc.documents.revisao import Revisao

    perms.exigir(Permission.SIGN, rec_documento(doc_id))
    doc = db.query(Documento).filter(Documento.id == doc_id).first()
    if doc is None:
        raise HTTPException(404, "Documento não encontrado")

    if config.ASSINATURA_EXIGE_SENHA and not (
        data.senha and verify_password(data.senha, perms.user.hashed_password)
    ):
        registrar(db, Action.ASSINATURA, user=perms.user, entity_type="documento",
                  entity_id=doc.id, document_id=doc.id, project_id=doc.projeto_id,
                  metadata={"operacao": "assinatura_recusada", "motivo": "senha"})
        raise HTTPException(403, "Senha incorreta — a assinatura exige reconfirmar a senha")

    revisao_id = data.revisao_id or doc.revisao_atual_id
    revisao = db.query(Revisao).options(joinedload(Revisao.arquivos)).filter(
        Revisao.id == revisao_id, Revisao.documento_id == doc.id).first()
    if revisao is None:
        raise HTTPException(404, "Revisão não encontrada neste documento")

    try:
        assinatura = service.assinar(db, doc, revisao, perms.user, data.papel,
                                     data.comentario, data.provedor)
    except service.AssinaturaRecusada as e:
        raise HTTPException(400, str(e)) from None
    db.commit()
    db.refresh(assinatura)

    registrar(db, Action.ASSINATURA, user=perms.user, entity_type="assinatura",
              entity_id=assinatura.id, document_id=doc.id, project_id=doc.projeto_id,
              after={"revisao": revisao.rotulo, "papel": assinatura.papel,
                     "checksum_manifesto": assinatura.checksum_manifesto,
                     "provedor": assinatura.provedor})
    if doc.responsavel_id:
        notificacoes.notificar(
            db, [doc.responsavel_id], TipoNotificacao.ASSINATURA,
            titulo=f"{perms.user.username} assinou {doc.codigo} rev {revisao.rotulo}",
            mensagem=f"Papel: {assinatura.papel}", documento_id=doc.id,
            link=f"/documentos/{doc.id}", origem_usuario_id=perms.user.id,
        )
    return _out(assinatura)


@router.get("/assinaturas/{assinatura_id}/verificar")
def verificar(assinatura_id: int, db: Session = Depends(get_db),
              perms: PermissionService = Depends(get_permissions)):
    a = _assinatura_ou_404(db, assinatura_id)
    perms.exigir(Permission.READ, rec_documento(a.documento_id))
    return service.verificar(db, a)


@router.post("/assinaturas/{assinatura_id}/revogar", response_model=AssinaturaOut)
def revogar(assinatura_id: int, data: RevogarIn, db: Session = Depends(get_db),
            perms: PermissionService = Depends(get_permissions)):
    """Revoga sem apagar. O próprio signatário, ou quem administra metadados."""
    a = _assinatura_ou_404(db, assinatura_id)
    if a.signatario_id != perms.user.id:
        perms.exigir(Permission.MANAGE_METADATA, rec_documento(a.documento_id))
    try:
        service.revogar(a, perms.user, data.motivo)
    except service.AssinaturaRecusada as e:
        raise HTTPException(400, str(e)) from None
    db.commit()
    db.refresh(a)
    registrar(db, Action.ASSINATURA, user=perms.user, entity_type="assinatura",
              entity_id=a.id, document_id=a.documento_id,
              before={"status": "valida"}, after={"status": a.status},
              metadata={"operacao": "revogacao", "motivo": data.motivo})
    return _out(a)


__all__ = ["router"]
