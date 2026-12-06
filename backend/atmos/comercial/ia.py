"""IA no Comercial (plano Premium): sugestão de CNAEs e leitura dos resultados."""
import json
import re
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, or_

import config
from atmos.comercial import service
from atmos.comercial.models import Cnae, Representante
from atmos.comercial.router import Ctx, ctx
from atmos.plataforma.deps import exige_ia
from indoc.ai import provedores
from indoc.audit.actions import Action
from indoc.audit.service import registrar

router = APIRouter(prefix="/comercial/ia", tags=["comercial-ia"], dependencies=[Depends(exige_ia())])


def _gerar(sistema: str, pergunta: str, max_tokens: int = 1200) -> provedores.Resposta:
    llm = provedores.provedor()
    if not llm.disponivel() or llm.deterministico:
        raise HTTPException(503, llm.motivo_indisponivel() or "Provedor de IA sem geração de texto")
    try:
        return llm.gerar(sistema, [{"role": "user", "content": pergunta}],
                         max_tokens=min(config.IA_MAX_TOKENS_RESPOSTA, max_tokens))
    except provedores.ErroProvedor as e:
        raise HTTPException(502, str(e)) from None


class SugestaoIn(BaseModel):
    descricao: str = Field(min_length=3, max_length=500)


@router.post("/sugerir-cnaes")
def sugerir_cnaes(data: SugestaoIn, c: Ctx = Depends(ctx)):
    """'Vendo produtos de limpeza para supermercados' → CNAEs dos clientes-alvo.

    A IA propõe; só volta o que existe na tabela oficial de CNAE importada.
    Os candidatos vêm da própria tabela (busca por palavras), então o modelo
    escolhe entre códigos reais em vez de inventar.
    """
    palavras = [p for p in re.findall(r"\w{4,}", data.descricao.lower())][:12]
    candidatos = []
    if palavras:
        candidatos = c.db.query(Cnae).filter(or_(*[func.lower(Cnae.descricao).like(f"%{p[:6]}%") for p in palavras])).limit(150).all()
    if len(candidatos) < 30:
        candidatos += c.db.query(Cnae).filter(Cnae.codigo.like("47%") | Cnae.codigo.like("56%")).limit(150).all()
    tabela = "\n".join(f"{x.codigo} {x.descricao}" for x in {x.codigo: x for x in candidatos}.values())
    r = _gerar(
        "Você ajuda representantes comerciais a escolher que tipo de empresa visitar. "
        "Responda SÓ com JSON: {\"cnaes\": [{\"codigo\": \"0000000\", \"motivo\": \"...\"}]}, no máximo 8 itens, "
        "escolhendo apenas códigos da lista fornecida.",
        f"O representante vende: {data.descricao}\nQuais tipos de estabelecimento são clientes em potencial?\n\nCNAES:\n{tabela}")
    try:
        bruto = re.search(r"\{.*\}", r.texto or "", re.S).group(0)
        itens = json.loads(bruto).get("cnaes", [])
    except (AttributeError, ValueError):
        itens = []
    codigos = [str(i.get("codigo", "")).replace("-", "").replace("/", "").zfill(7) for i in itens]
    validos = {x.codigo: x.descricao for x in c.db.query(Cnae).filter(Cnae.codigo.in_(codigos)).all()}
    motivos = {str(i.get("codigo", "")).replace("-", "").replace("/", "").zfill(7): i.get("motivo") for i in itens}
    registrar(c.db, Action.IA, user=c.user, entity_type="comercial", metadata={"operacao": "sugerir_cnaes"})
    return {"cnaes": [{"codigo": k, "descricao": validos[k], "motivo": motivos.get(k)} for k in codigos if k in validos],
            "provedor": r.provedor, "modelo": r.modelo}


class AnaliseIn(BaseModel):
    de: date
    ate: date
    representante_id: int | None = None


@router.post("/analise")
def analise(data: AnaliseIn, c: Ctx = Depends(ctx)):
    if c.gerir:
        reps = [c.representante(data.representante_id)] if data.representante_id else \
            c.db.query(Representante).filter_by(ativo=True).all()
    else:
        reps = [c.representante()]
    rel = service.relatorio(c.db, reps, data.de, data.ate)
    r = _gerar(
        "Você é um gerente comercial experiente. Analise os números de representantes e responda em português, "
        "em tópicos curtos: o que está bom, o que preocupa (custo alto, conversão baixa, comissão pendente) e "
        "3 ações práticas. Use só os números fornecidos.",
        json.dumps(rel, default=str, ensure_ascii=False), max_tokens=1500)
    registrar(c.db, Action.IA, user=c.user, entity_type="comercial", metadata={"operacao": "analise"})
    return {"resposta": (r.texto or "").strip(), "provedor": r.provedor, "modelo": r.modelo}
