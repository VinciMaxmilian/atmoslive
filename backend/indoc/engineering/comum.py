"""Auxiliares comuns dos routers da engenharia."""
from fastapi import HTTPException
from sqlalchemy.orm import Session

from indoc.documents.models import Documento
from indoc.hierarchy.models import Projeto


def doc_ou_404(db: Session, doc_id: int) -> Documento:
    # A lixeira (FASE 40) já esconde o documento excluído desta consulta.
    doc = db.query(Documento).filter(Documento.id == doc_id).first()
    if doc is None:
        raise HTTPException(404, "Documento não encontrado")
    return doc


def projeto_ou_404(db: Session, projeto_id: int) -> Projeto:
    p = db.query(Projeto).filter(Projeto.id == projeto_id).first()
    if p is None:
        raise HTTPException(404, "Projeto não encontrado")
    return p


__all__ = ["doc_ou_404", "projeto_ou_404"]
