"""Rotas da transferência de acervo (FASES 57, 58 e 83) — um único
`include_router` no `main.py`."""
from fastapi import APIRouter

from indoc.transfer.router_exportacao import router as exportacao_router
from indoc.transfer.router_importacao import router as importacao_router

router = APIRouter()
router.include_router(importacao_router)
router.include_router(exportacao_router)

__all__ = ["router"]
