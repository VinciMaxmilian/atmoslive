"""API de controle de cópia (FASE 37).

| operação | exige |
|---|---|
| baixar cópia não controlada | `download` no documento |
| listar cópias controladas | `read` no documento |
| emitir / atualizar / recolher cópia controlada | `distribute` no documento |
| baixar arquivo de cópia controlada | `download` no documento |
"""
from datetime import datetime
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from database import get_db
from indoc import antivirus, storage
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.auth.deps import get_session_id
from indoc.copies import marca
from indoc.copies.models import CopiaControlada, StatusCopia
from indoc.core.time import utcnow
from indoc.permissions.constants import Permission
from indoc.permissions.deps import get_permissions
from indoc.permissions.service import PermissionService, filtrar_por_projetos
from indoc.permissions.service import documento as rec_documento

router = APIRouter(tags=["copias"])


class CopiaIn(BaseModel):
    detentor: str = Field(min_length=2, max_length=200)
    detentor_usuario_id: Optional[int] = None
    observacao: Optional[str] = Field(default=None, max_length=2000)


class CopiaOut(BaseModel):
    id: int
    documento_id: int
    codigo: Optional[str] = None
    numero: int
    detentor: str
    detentor_usuario_id: Optional[int] = None
    revisao_id: int
    revisao: Optional[str] = None
    revisao_atual: Optional[str] = None
    desatualizada: bool
    status: str
    emitida_em: datetime
    emitida_por: Optional[str] = None
    atualizada_em: Optional[datetime] = None
    recolhida_em: Optional[datetime] = None
    observacao: Optional[str] = None


def _out(c: CopiaControlada) -> dict:
    doc = c.documento
    return {
        "id": c.id, "documento_id": c.documento_id, "codigo": doc.codigo if doc else None,
        "numero": c.numero, "detentor": c.detentor, "detentor_usuario_id": c.detentor_usuario_id,
        "revisao_id": c.revisao_id, "revisao": c.revisao.rotulo if c.revisao else None,
        "revisao_atual": doc.revisao_atual.rotulo if doc and doc.revisao_atual else None,
        # Só cópia ATIVA fica desatualizada: a recolhida não está mais com ninguém.
        "desatualizada": c.status == StatusCopia.ATIVA.value and doc is not None
        and c.revisao_id != doc.revisao_atual_id,
        "status": c.status, "emitida_em": c.emitida_em,
        "emitida_por": c.emitida_por.username if c.emitida_por else None,
        "atualizada_em": c.atualizada_em, "recolhida_em": c.recolhida_em,
        "observacao": c.observacao,
    }


def _carimbar(arq, titulo: str, rodape: str) -> bytes:
    """Carimba o arquivo do storage (FASE 59) — o original nunca é alterado."""
    antivirus.exigir_disponivel(arq)
    try:
        with storage.obter().caminho_local(arq.arquivo_path) as caminho:
            return marca.carimbar(caminho, arq.arquivo_nome, titulo, rodape)
    except storage.ChaveInvalida:
        raise HTTPException(404, "Arquivo não encontrado") from None
    except storage.ArquivoAusente:
        raise HTTPException(404, "Arquivo não encontrado no armazenamento") from None


def _resposta(conteudo: bytes, nome: str) -> Response:
    from indoc.documents.integridade import detectar_mime

    mime = detectar_mime(nome) or "application/octet-stream"
    return Response(conteudo, media_type=mime, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(nome)}",
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store",
    })


def carimbo_nao_controlada(user, revisao_rotulo: Optional[str],
                           doc=None) -> tuple[str, str]:
    from indoc.documents import ciclo

    agora = utcnow().strftime("%d/%m/%Y %H:%M UTC")
    titulo = "CÓPIA NÃO CONTROLADA"
    # FASE 38: documento fora de uso sai com o status estampado em destaque.
    if doc is not None and not ciclo.vigente(doc):
        titulo = f"DOCUMENTO {ciclo.ROTULOS[doc.status_documental].upper()}"
    return (titulo,
            f"CÓPIA NÃO CONTROLADA — baixada por {user.username} em {agora} — "
            f"Rev {revisao_rotulo or '?'} — verifique a revisão vigente no Indoc antes de usar.")


# ────────────────────────── não controlada ──────────────────────────

@router.get("/copias/arquivos/{arquivo_id}/nao-controlada")
def baixar_nao_controlada(arquivo_id: int, request: Request, db: Session = Depends(get_db),
                          perms: PermissionService = Depends(get_permissions)):
    from indoc.documents.models import DocumentoArquivo

    arq = db.query(DocumentoArquivo).options(joinedload(DocumentoArquivo.revisao)).filter(
        DocumentoArquivo.id == arquivo_id).first()
    if arq is None:
        raise HTTPException(404, "Arquivo não encontrado")
    perms.exigir(Permission.DOWNLOAD, rec_documento(arq.documento_id))
    if not marca.suporta(arq.arquivo_nome):
        raise HTTPException(415, "Este formato não recebe marca d'água; use o download normal")

    titulo, rodape = carimbo_nao_controlada(
        perms.user, arq.revisao.rotulo if arq.revisao else None, arq.documento)
    conteudo = _carimbar(arq, titulo, rodape)
    registrar(db, Action.DOWNLOAD, user=perms.user, session_id=get_session_id(request),
              entity_type="documento_arquivo", entity_id=arq.id, document_id=arq.documento_id,
              metadata={"arquivo": arq.arquivo_nome, "copia": "nao_controlada"})
    return _resposta(conteudo, arq.arquivo_nome)


# ────────────────────────── controladas ──────────────────────────

def _copia_ou_404(db: Session, copia_id: int) -> CopiaControlada:
    from indoc.documents.models import Documento

    c = db.query(CopiaControlada).options(
        joinedload(CopiaControlada.documento).joinedload(Documento.revisao_atual),
        joinedload(CopiaControlada.revisao), joinedload(CopiaControlada.emitida_por),
    ).filter(CopiaControlada.id == copia_id).first()
    if c is None:
        raise HTTPException(404, "Cópia controlada não encontrada")
    return c


@router.get("/documentos/{doc_id}/copias-controladas", response_model=list[CopiaOut])
def listar(doc_id: int, db: Session = Depends(get_db),
           perms: PermissionService = Depends(get_permissions)):
    perms.exigir(Permission.READ, rec_documento(doc_id))
    copias = db.query(CopiaControlada).filter(CopiaControlada.documento_id == doc_id) \
        .order_by(CopiaControlada.numero).all()
    return [_out(c) for c in copias]


@router.post("/documentos/{doc_id}/copias-controladas", response_model=CopiaOut, status_code=201)
def emitir(doc_id: int, data: CopiaIn, db: Session = Depends(get_db),
           perms: PermissionService = Depends(get_permissions)):
    """Registra uma cópia controlada da revisão ATUAL, com o próximo número."""
    from indoc.documents.models import Documento

    perms.exigir(Permission.DISTRIBUTE, rec_documento(doc_id))
    doc = db.query(Documento).filter(Documento.id == doc_id).first()
    if doc is None:
        raise HTTPException(404, "Documento não encontrado")
    if doc.revisao_atual_id is None:
        raise HTTPException(400, "Documento sem revisão para copiar")
    from indoc.documents import ciclo
    try:
        ciclo.exigir_vigente(doc, "gerar cópia controlada nova")
    except ciclo.MudancaRecusada as e:
        raise HTTPException(409, str(e)) from None

    # Número por documento. A UNIQUE é a garantia final; numa colisão rara
    # entre duas emissões simultâneas, tenta-se de novo com o número seguinte.
    for _ in range(3):
        proximo = (db.query(func.max(CopiaControlada.numero))
                   .filter(CopiaControlada.documento_id == doc_id).scalar() or 0) + 1
        copia = CopiaControlada(
            documento_id=doc_id, numero=proximo, revisao_id=doc.revisao_atual_id,
            detentor=data.detentor, detentor_usuario_id=data.detentor_usuario_id,
            observacao=data.observacao, emitida_por_id=perms.user.id,
        )
        db.add(copia)
        try:
            db.commit()
            break
        except IntegrityError:
            db.rollback()
    else:
        raise HTTPException(409, "Não foi possível numerar a cópia; tente de novo")

    registrar(db, Action.CRIACAO, user=perms.user, entity_type="copia_controlada",
              entity_id=copia.id, document_id=doc_id, project_id=doc.projeto_id,
              after={"numero": copia.numero, "detentor": copia.detentor})
    return _out(_copia_ou_404(db, copia.id))


@router.post("/copias-controladas/{copia_id}/atualizar", response_model=CopiaOut)
def atualizar(copia_id: int, db: Session = Depends(get_db),
              perms: PermissionService = Depends(get_permissions)):
    """Registra que o detentor recebeu a revisão atual (substituição da cópia)."""
    c = _copia_ou_404(db, copia_id)
    perms.exigir(Permission.DISTRIBUTE, rec_documento(c.documento_id))
    if c.status != StatusCopia.ATIVA.value:
        raise HTTPException(400, "Cópia recolhida não é atualizada")
    antes = c.revisao.rotulo if c.revisao else None
    c.revisao_id = c.documento.revisao_atual_id
    c.atualizada_em = utcnow()
    db.commit()
    c = _copia_ou_404(db, copia_id)
    registrar(db, Action.EDICAO, user=perms.user, entity_type="copia_controlada",
              entity_id=c.id, document_id=c.documento_id,
              before={"revisao": antes}, after={"revisao": c.revisao.rotulo if c.revisao else None},
              metadata={"operacao": "substituicao"})
    return _out(c)


@router.post("/copias-controladas/{copia_id}/recolher", response_model=CopiaOut)
def recolher(copia_id: int, db: Session = Depends(get_db),
             perms: PermissionService = Depends(get_permissions)):
    c = _copia_ou_404(db, copia_id)
    perms.exigir(Permission.DISTRIBUTE, rec_documento(c.documento_id))
    if c.status == StatusCopia.RECOLHIDA.value:
        raise HTTPException(400, "Cópia já recolhida")
    c.status = StatusCopia.RECOLHIDA.value
    c.recolhida_em = utcnow()
    c.recolhida_por_id = perms.user.id
    db.commit()
    registrar(db, Action.EDICAO, user=perms.user, entity_type="copia_controlada",
              entity_id=c.id, document_id=c.documento_id,
              after={"status": c.status}, metadata={"operacao": "recolhimento"})
    return _out(_copia_ou_404(db, copia_id))


@router.get("/copias-controladas/{copia_id}/arquivos/{arquivo_id}")
def baixar_controlada(copia_id: int, arquivo_id: int, request: Request,
                      db: Session = Depends(get_db),
                      perms: PermissionService = Depends(get_permissions)):
    """O arquivo da revisão DA CÓPIA, carimbado com número e detentor."""
    from indoc.documents.models import DocumentoArquivo

    c = _copia_ou_404(db, copia_id)
    perms.exigir(Permission.DOWNLOAD, rec_documento(c.documento_id))
    if c.status != StatusCopia.ATIVA.value:
        raise HTTPException(400, "Cópia recolhida")
    arq = db.query(DocumentoArquivo).filter(
        DocumentoArquivo.id == arquivo_id, DocumentoArquivo.revisao_id == c.revisao_id).first()
    if arq is None:
        raise HTTPException(404, "Arquivo não pertence à revisão desta cópia")
    if not marca.suporta(arq.arquivo_nome):
        raise HTTPException(415, "Este formato não recebe carimbo de cópia")

    rotulo = c.revisao.rotulo if c.revisao else "?"
    titulo = f"CÓPIA CONTROLADA Nº {c.numero:03d}"
    rodape = (f"CÓPIA CONTROLADA Nº {c.numero:03d} — {c.documento.codigo} Rev {rotulo} — "
              f"detentor: {c.detentor} — emitida em {c.emitida_em:%d/%m/%Y}")
    conteudo = _carimbar(arq, titulo, rodape)
    registrar(db, Action.DOWNLOAD, user=perms.user, session_id=get_session_id(request),
              entity_type="documento_arquivo", entity_id=arq.id, document_id=arq.documento_id,
              metadata={"copia": "controlada", "numero": c.numero, "detentor": c.detentor})
    return _resposta(conteudo, arq.arquivo_nome)


@router.get("/copias-controladas/desatualizadas", response_model=list[CopiaOut])
def desatualizadas(projeto_id: Optional[int] = None, db: Session = Depends(get_db),
                   perms: PermissionService = Depends(get_permissions)):
    """Cópias ativas cuja revisão não é mais a atual — a lista de substituição."""
    from indoc.documents.models import Documento

    q = db.query(CopiaControlada).join(Documento, Documento.id == CopiaControlada.documento_id) \
        .options(joinedload(CopiaControlada.documento).joinedload(Documento.revisao_atual),
                 joinedload(CopiaControlada.revisao), joinedload(CopiaControlada.emitida_por)) \
        .filter(CopiaControlada.status == StatusCopia.ATIVA.value,
                CopiaControlada.revisao_id != Documento.revisao_atual_id)
    if projeto_id:
        q = q.filter(Documento.projeto_id == projeto_id)
    q = filtrar_por_projetos(q, Documento.projeto_id, perms)
    return [_out(c) for c in q.order_by(CopiaControlada.documento_id, CopiaControlada.numero).all()
            if perms.pode(Permission.READ, rec_documento(c.documento_id))]


__all__ = ["carimbo_nao_controlada", "router"]
