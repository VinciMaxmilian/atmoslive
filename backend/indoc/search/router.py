"""API de busca e conteúdo (FASES 28–31).

Tudo sob `/busca` para não disputar caminho com `/documentos/{doc_id}`.
"""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.auth.deps import get_session_id
from indoc.permissions.constants import Permission
from indoc.permissions.deps import exige, get_permissions
from indoc.permissions.service import PermissionService
from indoc.permissions.service import documento as rec_documento
from indoc.search import service
from indoc.search.models import ConteudoArquivo, StatusConteudo

router = APIRouter(prefix="/busca", tags=["busca"])


class ConteudoOut(BaseModel):
    arquivo_id: int
    arquivo: str
    revisao_id: Optional[int] = None
    status: str
    metodo: Optional[str] = None
    caracteres: Optional[int] = None
    paginas: Optional[int] = None
    erro: Optional[str] = None
    extraido_em: Optional[datetime] = None
    indexado_em: Optional[datetime] = None


class TextoOut(BaseModel):
    arquivo_id: int
    arquivo: str
    status: str
    texto: str
    truncado: bool = False


@router.get("")
def buscar(
    q: str = Query(..., min_length=1, max_length=200),
    secoes: Optional[list[str]] = Query(None),
    projeto_id: Optional[int] = None,
    limite: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Busca global. Toda seção respeita a ACL por documento — ver o service."""
    invalidas = [s for s in (secoes or []) if s not in service.SECOES]
    if invalidas:
        raise HTTPException(400, f"Seções inválidas: {invalidas}. Use {list(service.SECOES)}")
    return service.busca_global(db, perms, q, secoes, projeto_id, limite)


def _arquivo_legivel(db: Session, arquivo_id: int, perms: PermissionService):
    from indoc.documents.models import DocumentoArquivo

    arq = db.query(DocumentoArquivo).filter(DocumentoArquivo.id == arquivo_id).first()
    if arq is None:
        raise HTTPException(404, "Arquivo não encontrado")
    perms.exigir(Permission.READ, rec_documento(arq.documento_id))
    return arq


@router.get("/documentos/{doc_id}/conteudo", response_model=list[ConteudoOut])
def conteudo_do_documento(
    doc_id: int,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Situação da extração de cada arquivo do documento.

    Arquivo anterior à FASE 30 aparece como `pendente` até ser reprocessado.
    """
    from indoc.documents.models import DocumentoArquivo

    perms.exigir(Permission.READ, rec_documento(doc_id))
    arquivos = db.query(DocumentoArquivo).filter(
        DocumentoArquivo.documento_id == doc_id
    ).order_by(DocumentoArquivo.id).all()
    conteudos = {c.arquivo_id: c for c in db.query(ConteudoArquivo).filter(
        ConteudoArquivo.arquivo_id.in_([a.id for a in arquivos])
    ).all()} if arquivos else {}
    saida = []
    for a in arquivos:
        c = conteudos.get(a.id)
        saida.append({
            "arquivo_id": a.id, "arquivo": a.arquivo_nome, "revisao_id": a.revisao_id,
            "status": c.status if c else StatusConteudo.PENDENTE.value,
            "metodo": c.metodo if c else None, "caracteres": c.caracteres if c else None,
            "paginas": c.paginas if c else None, "erro": c.erro if c else None,
            "extraido_em": c.extraido_em if c else None,
            "indexado_em": c.indexado_em if c else None,
        })
    return saida


@router.get("/arquivos/{arquivo_id}/texto", response_model=TextoOut)
def texto_do_arquivo(
    arquivo_id: int,
    request: Request,
    limite: int = Query(200_000, ge=1_000, le=2_000_000),
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """O texto extraído. Ler o conteúdo é visualizar o documento — é auditado."""
    arq = _arquivo_legivel(db, arquivo_id, perms)
    c = db.query(ConteudoArquivo).filter(ConteudoArquivo.arquivo_id == arquivo_id).first()
    texto = (c.texto or "") if c else ""
    registrar(db, Action.VISUALIZACAO, user=perms.user, session_id=get_session_id(request),
              entity_type="arquivo", entity_id=arq.id, document_id=arq.documento_id,
              metadata={"via": "texto_extraido"})
    return {
        "arquivo_id": arq.id, "arquivo": arq.arquivo_nome,
        "status": c.status if c else StatusConteudo.PENDENTE.value,
        "texto": texto[:limite], "truncado": len(texto) > limite,
    }


@router.post("/arquivos/{arquivo_id}/reprocessar", response_model=ConteudoOut)
def reprocessar_arquivo(
    arquivo_id: int,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Refaz a extração de um arquivo, na hora. Exige `update` no documento."""
    from indoc.documents.models import DocumentoArquivo

    arq = db.query(DocumentoArquivo).filter(DocumentoArquivo.id == arquivo_id).first()
    if arq is None:
        raise HTTPException(404, "Arquivo não encontrado")
    perms.exigir(Permission.UPDATE, rec_documento(arq.documento_id))
    c = service.processar_arquivo(db, arquivo_id)
    return {
        "arquivo_id": arq.id, "arquivo": arq.arquivo_nome, "revisao_id": arq.revisao_id,
        "status": c.status, "metodo": c.metodo, "caracteres": c.caracteres,
        "paginas": c.paginas, "erro": c.erro, "extraido_em": c.extraido_em,
        "indexado_em": c.indexado_em,
    }


STATUS_REPROCESSAVEIS = ("pendentes", "ocr_indisponivel", "erro", "todos")


@router.post("/reprocessar")
def reprocessar_em_massa(
    status: str = Query("pendentes", description=f"Um de {STATUS_REPROCESSAVEIS}"),
    limite: int = Query(1000, ge=1, le=10_000),
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(exige(Permission.MANAGE_METADATA)),
):
    """Enfileira a extração em lote.

    - `pendentes`: arquivos sem linha de conteúdo (enviados antes da FASE 30);
    - `ocr_indisponivel`: depois de instalar o Tesseract;
    - `erro`: depois de corrigir o que falhou;
    - `todos`: recomeça do zero.
    """
    from indoc.documents.models import DocumentoArquivo

    if status not in STATUS_REPROCESSAVEIS:
        raise HTTPException(400, f"Status inválido. Use um de {list(STATUS_REPROCESSAVEIS)}")

    if status == "todos":
        ids = [i for (i,) in db.query(DocumentoArquivo.id).order_by(DocumentoArquivo.id)
               .limit(limite)]
    elif status == "pendentes":
        com_linha = db.query(ConteudoArquivo.arquivo_id)
        ids = [i for (i,) in db.query(DocumentoArquivo.id).filter(
            ~DocumentoArquivo.id.in_(com_linha)
        ).order_by(DocumentoArquivo.id).limit(limite)]
        ids += [i for (i,) in db.query(ConteudoArquivo.arquivo_id).filter(
            ConteudoArquivo.status == StatusConteudo.PENDENTE.value
        ).limit(max(0, limite - len(ids)))]
    else:
        ids = [i for (i,) in db.query(ConteudoArquivo.arquivo_id).filter(
            ConteudoArquivo.status == status
        ).limit(limite)]

    service.agendar(ids)
    registrar(db, Action.EDICAO, user=perms.user, entity_type="conteudo_arquivo",
              metadata={"operacao": "reprocessamento", "status": status, "arquivos": len(ids)})
    return {"enfileirados": len(ids)}


@router.post("/reindexar")
def reindexar(
    limite: int = Query(10_000, ge=1, le=100_000),
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(exige(Permission.MANAGE_METADATA)),
):
    """Reconstrói o índice a partir do texto guardado — sem reextrair nada.

    É o que se roda ao ligar o OpenSearch ou depois de perder o cluster: o
    índice é derivado, o MySQL é a fonte.
    """
    from tasks import reindexar_conteudo

    reindexar_conteudo.delay(limite)
    registrar(db, Action.EDICAO, user=perms.user, entity_type="conteudo_arquivo",
              metadata={"operacao": "reindexacao", "limite": limite})
    return {"agendado": True}


@router.get("/estatisticas")
def estatisticas(
    db: Session = Depends(get_db),
    _=Depends(exige(Permission.MANAGE_METADATA)),
):
    return service.estatisticas(db)


__all__ = ["router"]
