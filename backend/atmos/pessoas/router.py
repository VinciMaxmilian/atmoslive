"""Agrega as rotas do módulo Pessoas. A ordem importa pouco porque os ids
usam o conversor `:int`, mas os literais vêm antes por clareza."""
from fastapi import APIRouter

from atmos.pessoas import router_cadastros, router_encontros, router_eu, router_financeiro, router_ia, router_pessoas

router = APIRouter()
router.include_router(router_eu.router)
router.include_router(router_encontros.router)
router.include_router(router_cadastros.router)
router.include_router(router_financeiro.router)
router.include_router(router_ia.router)
router.include_router(router_pessoas.router)
