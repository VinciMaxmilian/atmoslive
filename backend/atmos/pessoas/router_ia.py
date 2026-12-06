"""Rotas de IA do Pessoas — só no plano Premium (guard `exige_ia`)."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from atmos.pessoas import ia
from atmos.pessoas.deps import Ctx, ctx
from atmos.pessoas.service import obter_pessoa
from atmos.plataforma.deps import exige_ia
from indoc.audit.actions import Action
from indoc.audit.service import registrar

router = APIRouter(prefix="/pessoas", tags=["pessoas-ia"], dependencies=[Depends(exige_ia())])


class PerguntaIn(BaseModel):
    pergunta: str = Field(min_length=1, max_length=2000)


@router.post("/{pessoa_id:int}/ia/resumo")
def resumo(pessoa_id: int, c: Ctx = Depends(ctx)):
    c.exigir_ver(pessoa_id)
    r = ia.resumir(c.db, obter_pessoa(c.db, pessoa_id))
    registrar(c.db, Action.IA, user=c.user, entity_type="pessoa", entity_id=pessoa_id,
              metadata={"operacao": "resumo_pessoa", "provedor": r["provedor"]})
    return r


@router.post("/ia/perguntar")
def perguntar(data: PerguntaIn, c: Ctx = Depends(ctx)):
    c.exigir_leitura()
    r = ia.perguntar(c.db, c.escopo, data.pergunta)
    registrar(c.db, Action.IA, user=c.user, entity_type="pessoa",
              metadata={"operacao": "pergunta_cadastro", "tamanho": len(data.pergunta),
                        "provedor": r["provedor"]})
    return r
