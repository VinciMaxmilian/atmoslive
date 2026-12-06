"""Guard de módulo: rota de módulo desligado responde 402.

Não depende de usuário autenticado de propósito: os webhooks do Atendimento
também precisam ser barrados quando o módulo não está contratado.
"""
from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from atmos.plataforma import service
from database import get_db


def exige_modulo(chave: str):
    def _guard(db: Session = Depends(get_db)) -> None:
        try:
            service.exigir_modulo(db, chave)
        except service.ModuloInativo as e:
            raise HTTPException(402, str(e)) from None

    return _guard


def exige_integracao(chave: str):
    def _guard(db: Session = Depends(get_db)) -> None:
        if not service.integracao_ativa(db, chave):
            raise HTTPException(402, f"Integração indisponível nesta instalação: {chave}")

    return _guard


def exige_recurso(recurso: str):
    """Recurso de plano que não é módulo (hoje: a IA, só no Premium)."""
    def _guard(db: Session = Depends(get_db)) -> None:
        try:
            service.exigir_recurso(db, recurso)
        except service.RecursoInativo as e:
            raise HTTPException(402, str(e)) from None

    return _guard


def exige_ia():
    from atmos.plataforma.catalogo import RECURSO_IA
    return exige_recurso(RECURSO_IA)
