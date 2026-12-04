"""Rotas que só existem com mais de um módulo: painel, busca única, pasta da
pessoa e o atendimento visto da ficha da pessoa."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from atmos.integracoes import busca, painel, pasta
from atmos.pessoas.deps import Ctx, ctx
from atmos.pessoas.service import obter_pessoa
from atmos.plataforma import service as plataforma
from atmos.plataforma.acesso import pode
from atmos.plataforma.catalogo import PESSOAS
from atmos.plataforma.permissoes import ATENDIMENTO_LER, PESSOAS_DOCUMENTOS
from auth import get_current_user
from database import get_db
from indoc.users.models import User

router = APIRouter(tags=["integracoes"])


@router.get("/painel")
def ver_painel(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return painel.montar(db, user)


@router.get("/busca-unica")
def busca_unica(q: str = Query(min_length=2, max_length=200), db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    return busca.buscar(db, user, q)


def _modulo_pessoas(db: Session) -> None:
    if not plataforma.modulo_ativo(db, PESSOAS):
        raise HTTPException(402, "Módulo Pessoas não está ativo nesta instalação")


@router.post("/pessoas/{pessoa_id:int}/pasta")
def criar_pasta(pessoa_id: int, c: Ctx = Depends(ctx)):
    """Cria (ou devolve) a pasta da pessoa no Documentos — os ids servem para o
    upload normal do Documentos (`POST /documentos/upload`)."""
    _modulo_pessoas(c.db)
    if not pode(c.db, c.user, PESSOAS_DOCUMENTOS):
        raise HTTPException(403, "Sem permissão: pessoas:documentos")
    c.exigir_ver(pessoa_id)
    return pasta.garantir_pasta(c.db, obter_pessoa(c.db, pessoa_id))


@router.get("/pessoas/{pessoa_id:int}/pasta")
def ver_pasta(pessoa_id: int, c: Ctx = Depends(ctx)):
    _modulo_pessoas(c.db)
    pasta.exigir_ativa(c.db)
    if not pode(c.db, c.user, PESSOAS_DOCUMENTOS):
        raise HTTPException(403, "Sem permissão: pessoas:documentos")
    c.exigir_ver(pessoa_id)
    p = obter_pessoa(c.db, pessoa_id)
    return {"projeto_id": p.pasta_projeto_id, "documentos": pasta.documentos_da_pasta(c.db, p)}


@router.get("/pessoas/{pessoa_id:int}/atendimento")
def atendimento_da_pessoa(pessoa_id: int, c: Ctx = Depends(ctx)):
    """Conversas e pedidos da pessoa no Atendimento."""
    _modulo_pessoas(c.db)
    if not plataforma.integracao_ativa(c.db, "atendimento_pessoas"):
        raise HTTPException(402, "Integração indisponível nesta instalação: atendimento_pessoas")
    if not pode(c.db, c.user, ATENDIMENTO_LER):
        raise HTTPException(403, "Sem permissão: atendimento:ler")
    c.exigir_ver(pessoa_id)
    from atmos.atendimento.models import Conversa, PedidoAtendimento

    conversas = c.db.query(Conversa).filter_by(pessoa_id=pessoa_id).order_by(Conversa.id.desc()).limit(50).all()
    pedidos = c.db.query(PedidoAtendimento).filter_by(pessoa_id=pessoa_id).order_by(
        PedidoAtendimento.id.desc()).limit(50).all()
    return {
        "conversas": [{"id": x.id, "canal": x.canal, "status": x.status, "criado_em": x.criado_em,
                       "avaliacao": x.avaliacao} for x in conversas],
        "pedidos": [{"id": x.id, "tipo": x.tipo, "descricao": x.descricao, "status": x.status,
                     "criado_em": x.criado_em, "conversa_id": x.conversa_id} for x in pedidos],
    }
