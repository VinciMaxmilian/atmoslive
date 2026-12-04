"""API da engenharia avançada (FASES 50–53), sob `/engenharia`.

Um `router` só para o `main.py` montar; cada fase tem o seu módulo:

| rotas | módulo |
|---|---|
| `/engenharia/relacoes…`, `/engenharia/documentos/{id}/relacoes`, `…/grafo` | `router_relacoes` |
| `/engenharia/ativos…`, `/engenharia/documentos/{id}/ativos` | `router_ativos` |
| `/engenharia/pacotes…` | `router_pacotes` |
| `/engenharia/handovers…` | `router_handover` |
"""
from fastapi import APIRouter

from indoc.engineering.router_ativos import router as ativos
from indoc.engineering.router_handover import router as handover
from indoc.engineering.router_pacotes import router as pacotes
from indoc.engineering.router_relacoes import router as relacoes

router = APIRouter()
for _sub in (relacoes, ativos, pacotes, handover):
    router.include_router(_sub)

__all__ = ["router"]
