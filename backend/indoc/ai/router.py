"""API da IA (FASES 71–79). Tudo sob `/ia`.

O router só traduz HTTP: valida o corpo, monta o `AIService` com a ACL de
quem chama e converte as exceções do serviço em status:

| exceção | status |
|---|---|
| `IAIndisponivel` (sem provedor/chave) | 503 |
| `ErroProvedor` (provedor respondeu erro, recusou, não respondeu) | 502 |
| `LimiteExcedido` | 429 |
| `EntradaInvalida` | 400 / 413 |
| `NaoEncontrado` (inexistente OU sem leitura) | 404 |
| `ErroSugestao` / `ErroFerramenta` | 400 |
"""
from contextlib import contextmanager

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from indoc.ai import ferramentas, indexacao, service, sugestoes
from indoc.ai.provedores import ErroProvedor, IAIndisponivel
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.auth.deps import get_session_id
from indoc.permissions.deps import exige_admin, get_permissions
from indoc.permissions.service import PermissionService

router = APIRouter(prefix="/ia", tags=["ia"])


class TurnoIn(BaseModel):
    papel: str = Field(pattern="^(usuario|assistente)$")
    texto: str = Field(max_length=20_000)


class PerguntaIn(BaseModel):
    pergunta: str = Field(max_length=20_000)
    documento_id: int | None = None
    projeto_id: int | None = None
    historico: list[TurnoIn] = Field(default_factory=list, max_length=20)


class IndicadoresIn(BaseModel):
    pergunta: str = Field(max_length=20_000)
    projeto_id: int | None = None


class ComparacaoIn(BaseModel):
    revisao_a: int = Field(ge=0)
    revisao_b: int = Field(ge=0)


class DecisaoIn(BaseModel):
    aceitar: bool
    observacao: str | None = Field(default=None, max_length=500)


class ReindexarIn(BaseModel):
    apenas_pendentes: bool = True
    limite: int = Field(default=10_000, ge=1, le=100_000)


@contextmanager
def _traduzir():
    try:
        yield
    except IAIndisponivel as e:
        raise HTTPException(503, str(e)) from None
    except ErroProvedor as e:
        raise HTTPException(502, str(e)) from None
    except service.LimiteExcedido as e:
        raise HTTPException(429, str(e)) from None
    except service.EntradaInvalida as e:
        raise HTTPException(e.status, str(e)) from None
    except service.NaoEncontrado as e:
        raise HTTPException(404, str(e)) from None
    except (sugestoes.ErroSugestao, ferramentas.ErroFerramenta) as e:
        raise HTTPException(400, str(e)) from None


def _servico(request: Request, db: Session, perms: PermissionService) -> service.AIService:
    return service.AIService(db, perms, session_id=get_session_id(request))


@router.get("/status")
def status(_: PermissionService = Depends(get_permissions)):
    """Provedor, modelo, modo de recuperação e limites. Sem segredo."""
    return service.status()


@router.get("/ferramentas")
def listar_ferramentas(_: PermissionService = Depends(get_permissions)):
    """Catálogo das consultas estruturadas (as mesmas do servidor MCP)."""
    return [f.como_dict() for f in ferramentas.catalogo().values()]


@router.post("/chat")
def chat(data: PerguntaIn, request: Request, db: Session = Depends(get_db),
         perms: PermissionService = Depends(get_permissions)):
    """Pergunta em linguagem natural (FASES 74 e 75). Responde com fontes."""
    with _traduzir():
        return _servico(request, db, perms).perguntar(
            data.pergunta, data.documento_id, data.projeto_id,
            [t.model_dump() for t in data.historico])


@router.post("/indicadores")
def indicadores(data: IndicadoresIn, request: Request, db: Session = Depends(get_db),
                perms: PermissionService = Depends(get_permissions)):
    """KPIs em linguagem natural (FASE 79): pergunta → ferramenta → leitura."""
    with _traduzir():
        return _servico(request, db, perms).indicadores(data.pergunta, data.projeto_id)


@router.post("/documentos/{doc_id}/resumo")
def resumo(doc_id: int, request: Request, db: Session = Depends(get_db),
           perms: PermissionService = Depends(get_permissions)):
    with _traduzir():
        return _servico(request, db, perms).resumir(doc_id)


@router.post("/documentos/{doc_id}/comparar")
def comparar(doc_id: int, data: ComparacaoIn, request: Request, db: Session = Depends(get_db),
             perms: PermissionService = Depends(get_permissions)):
    """O que mudou entre duas revisões (FASE 76), citando cada mudança [M#]."""
    with _traduzir():
        return _servico(request, db, perms).comparar(doc_id, data.revisao_a, data.revisao_b)


@router.get("/documentos/{doc_id}/sugestoes")
def listar_sugestoes(doc_id: int, request: Request, todas: bool = False,
                     db: Session = Depends(get_db),
                     perms: PermissionService = Depends(get_permissions)):
    with _traduzir():
        return _servico(request, db, perms).listar_sugestoes(doc_id, todas)


@router.post("/documentos/{doc_id}/sugestoes", status_code=201)
def gerar_sugestoes(doc_id: int, request: Request, db: Session = Depends(get_db),
                    perms: PermissionService = Depends(get_permissions)):
    """Sugere metadados e classificação (FASES 77 e 78). Não grava nada no documento."""
    with _traduzir():
        return _servico(request, db, perms).sugerir(doc_id)


@router.post("/sugestoes/{sugestao_id}/decisao")
def decidir(sugestao_id: int, data: DecisaoIn, request: Request, db: Session = Depends(get_db),
            perms: PermissionService = Depends(get_permissions)):
    """Aceita ou rejeita. Aceitar disciplina/tipo grava, com as validações de metadados."""
    with _traduzir():
        return _servico(request, db, perms).decidir(sugestao_id, data.aceitar, data.observacao)


# ────────────────────────── administração ──────────────────────────

@router.get("/admin/indice")
def estatisticas(db: Session = Depends(get_db), _: PermissionService = Depends(exige_admin)):
    """Tamanho do índice do RAG e arquivos com texto ainda sem trecho."""
    return {**indexacao.estatisticas(db), "status": service.status()}


@router.post("/admin/reindexar", status_code=202)
def reindexar(data: ReindexarIn, db: Session = Depends(get_db),
              perms: PermissionService = Depends(exige_admin)):
    """Reprocessamento em lote na fila `ai` (ex.: depois de trocar o embedding)."""
    from tasks import reindexar_ia

    reindexar_ia.delay(data.apenas_pendentes, data.limite)
    registrar(db, Action.IA, user=perms.user, entity_type="indice_ia",
              metadata={"operacao": "reindexar", "apenas_pendentes": data.apenas_pendentes,
                        "limite": data.limite})
    return {"enfileirado": True, "apenas_pendentes": data.apenas_pendentes}


__all__ = ["router"]
