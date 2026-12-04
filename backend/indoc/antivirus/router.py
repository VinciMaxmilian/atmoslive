"""Administração do antivírus (FASE 60): estado, arquivos bloqueados e
reverificação."""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

import config
from database import get_db
from indoc import antivirus, storage
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.documents.models import DocumentoArquivo
from indoc.permissions.deps import exige_admin
from indoc.permissions.service import PermissionService

router = APIRouter(prefix="/antivirus", tags=["antivirus"])

# Filtro de listagem: os quatro estados mais "não verificado" (nulo).
NAO_VERIFICADO = "nao_verificado"
FILTROS = tuple(s.value for s in antivirus.StatusAntivirus) + (NAO_VERIFICADO,)


class EstadoOut(BaseModel):
    provedor: str
    ativo: bool
    responde: Optional[bool] = None
    falha_bloqueia: bool
    contagem: dict[str, int]


class ArquivoAvOut(BaseModel):
    id: int
    documento_id: int
    codigo: Optional[str] = None
    arquivo_nome: str
    status: Optional[str] = None
    assinatura: Optional[str] = None
    detalhe: Optional[str] = None
    verificado_em: Optional[datetime] = None
    bloqueado: bool


def _out(a: DocumentoArquivo) -> dict:
    return {"id": a.id, "documento_id": a.documento_id,
            "codigo": a.documento.codigo if a.documento else None,
            "arquivo_nome": a.arquivo_nome, "status": a.antivirus_status,
            "assinatura": a.antivirus_assinatura, "detalhe": a.antivirus_detalhe,
            "verificado_em": a.antivirus_em, "bloqueado": antivirus.bloqueado(a.antivirus_status)}


def _filtro(q, status: str):
    if status == NAO_VERIFICADO:
        return q.filter(DocumentoArquivo.antivirus_status.is_(None))
    return q.filter(DocumentoArquivo.antivirus_status == status)


@router.get("/estado", response_model=EstadoOut)
def estado(db: Session = Depends(get_db), _: PermissionService = Depends(exige_admin)):
    p = antivirus.provedor()
    linhas = db.query(DocumentoArquivo.antivirus_status, func.count()).group_by(
        DocumentoArquivo.antivirus_status).all()
    return {"provedor": config.ANTIVIRUS_PROVIDER, "ativo": p is not None,
            "responde": p.ping() if p else None,
            "falha_bloqueia": config.ANTIVIRUS_FALHA_BLOQUEIA,
            "contagem": {(s or NAO_VERIFICADO): n for s, n in linhas}}


@router.get("/arquivos", response_model=list[ArquivoAvOut])
def listar(status: str = Query("infectado"), limite: int = Query(200, ge=1, le=1000),
           db: Session = Depends(get_db), _: PermissionService = Depends(exige_admin)):
    if status not in FILTROS:
        raise HTTPException(400, f"status deve ser um de: {', '.join(FILTROS)}")
    q = db.query(DocumentoArquivo).options(joinedload(DocumentoArquivo.documento))
    return [_out(a) for a in _filtro(q, status).order_by(DocumentoArquivo.id.desc())
            .limit(limite).all()]


def _reverificar(db: Session, arq: DocumentoArquivo, admin) -> None:
    try:
        with storage.obter().caminho_local(arq.arquivo_path) as caminho:
            resultado = antivirus.verificar(caminho)
    except (storage.ArquivoAusente, storage.ChaveInvalida):
        resultado = antivirus.Resultado(antivirus.StatusAntivirus.ERRO,
                                        detalhe="arquivo ausente no storage")
    anterior = arq.antivirus_status
    antivirus.aplicar(arq, resultado)
    if anterior != arq.antivirus_status:
        registrar(db, Action.ANTIVIRUS, user=admin, entity_type="documento_arquivo",
                  entity_id=arq.id, document_id=arq.documento_id, commit=False,
                  metadata={"arquivo": arq.arquivo_nome, "antes": anterior,
                            "depois": arq.antivirus_status,
                            "assinatura": arq.antivirus_assinatura})


@router.post("/arquivos/{arquivo_id}/verificar", response_model=ArquivoAvOut)
def verificar_um(arquivo_id: int, db: Session = Depends(get_db),
                 perms: PermissionService = Depends(exige_admin)):
    if antivirus.provedor() is None:
        raise HTTPException(409, "Antivírus desligado (ANTIVIRUS_PROVIDER=nenhum)")
    arq = db.get(DocumentoArquivo, arquivo_id)
    if arq is None:
        raise HTTPException(404, "Arquivo não encontrado")
    _reverificar(db, arq, perms.user)
    db.commit()
    # Liberado agora: entra na busca, que tinha sido pulada.
    if not antivirus.bloqueado(arq.antivirus_status):
        from indoc.search import service as busca
        busca.agendar([arq.id])
    return _out(arq)


@router.post("/reverificar")
def reverificar(status: str = Query(NAO_VERIFICADO), limite: int = Query(100, ge=1, le=1000),
                db: Session = Depends(get_db), perms: PermissionService = Depends(exige_admin)):
    """Varre um lote — tipicamente o acervo anterior ao antivírus ou os `erro`
    de quando o clamd esteve fora. Chamar de novo continua de onde parou."""
    if antivirus.provedor() is None:
        raise HTTPException(409, "Antivírus desligado (ANTIVIRUS_PROVIDER=nenhum)")
    if status not in (NAO_VERIFICADO, antivirus.StatusAntivirus.ERRO,
                      antivirus.StatusAntivirus.PENDENTE):
        raise HTTPException(400, "Reverificação em lote só para nao_verificado, erro ou pendente")
    arquivos = _filtro(db.query(DocumentoArquivo), status).order_by(
        DocumentoArquivo.id).limit(limite).all()
    for a in arquivos:
        _reverificar(db, a, perms.user)
    db.commit()
    contagem: dict[str, int] = {}
    for a in arquivos:
        contagem[a.antivirus_status] = contagem.get(a.antivirus_status, 0) + 1
    restantes = _filtro(db.query(DocumentoArquivo), status).count()
    return {"verificados": len(arquivos), "resultado": contagem, "restantes": restantes}


__all__ = ["router"]
