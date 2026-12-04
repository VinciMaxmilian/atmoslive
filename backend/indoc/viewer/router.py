"""API de visualização (FASES 32–34).

Visualizar exige `read`, não `download`: o plano é explícito — "nunca exigir
download para simples consulta". Quem só pode consultar vê a prévia mas não
leva o arquivo. Toda abertura é auditada como `visualizacao`.

## Cabeçalhos

O conteúdo vem do usuário, então nada é servido com tipo que o navegador
execute: `nosniff` sempre, e o SVG gerado do DXF sai com CSP sem script — ele
é desenhado num `<img>`, que já não executa nada, e o CSP cobre quem abrir o
endereço direto. O PDF não recebe `sandbox` porque o visualizador de PDF do
Chrome não abre com ele.
"""
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database import get_db
from indoc import antivirus, storage
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.auth.deps import get_session_id
from indoc.permissions.constants import Permission
from indoc.permissions.deps import get_permissions
from indoc.permissions.service import PermissionService
from indoc.permissions.service import documento as rec_documento
from indoc.viewer import providers

logger = logging.getLogger("indoc.viewer")

router = APIRouter(prefix="/visualizador", tags=["visualizador"])


class VisualizacaoOut(BaseModel):
    arquivo_id: int
    arquivo: str
    modo: str | None = None
    provedor: str
    disponivel: bool
    mime: str | None = None
    motivo: str | None = None
    aviso: str | None = None
    pode_baixar: bool = False


def _arquivo(db: Session, arquivo_id: int, perms: PermissionService):
    from indoc.documents.models import DocumentoArquivo

    arq = db.query(DocumentoArquivo).filter(DocumentoArquivo.id == arquivo_id).first()
    if arq is None:
        raise HTTPException(404, "Arquivo não encontrado")
    perms.exigir(Permission.READ, rec_documento(arq.documento_id))
    return arq


# FASE 96: modos que a flag `cad` desliga. O arquivo continua baixável — só a
# prévia some, como se o formato não tivesse visualizador.
MODOS_CAD = ("cad2d", "modelo3d")


def _descrever(db: Session, arq, perms: PermissionService) -> providers.Visualizacao:
    v = providers.descrever(arq)
    if v.modo in MODOS_CAD:
        from indoc.flags import service as flags

        if not flags.ativa(db, "cad", perms.user):
            return providers.Visualizacao(
                None, v.provedor, False,
                motivo="Visualização CAD desabilitada nesta instalação. Baixe o arquivo para abri-lo.")
    return v


@router.get("/arquivos/{arquivo_id}", response_model=VisualizacaoOut)
def descrever(arquivo_id: int, db: Session = Depends(get_db),
              perms: PermissionService = Depends(get_permissions)):
    """Como este arquivo pode ser visto — antes de carregar qualquer byte."""
    arq = _arquivo(db, arquivo_id, perms)
    v = _descrever(db, arq, perms)
    return {
        "arquivo_id": arq.id, "arquivo": arq.arquivo_nome, "modo": v.modo,
        "provedor": v.provedor, "disponivel": v.disponivel, "mime": v.mime,
        "motivo": v.motivo, "aviso": v.aviso,
        "pode_baixar": perms.pode(Permission.DOWNLOAD, rec_documento(arq.documento_id)),
    }


@router.get("/arquivos/{arquivo_id}/conteudo")
def conteudo(arquivo_id: int, request: Request, db: Session = Depends(get_db),
             perms: PermissionService = Depends(get_permissions)):
    arq = _arquivo(db, arquivo_id, perms)
    provedor = providers.provedor_para(arq.arquivo_nome)
    descricao = _descrever(db, arq, perms)
    if provedor is None or not descricao.disponivel:
        raise HTTPException(415, descricao.motivo or "Sem prévia para este formato")

    antivirus.exigir_disponivel(arq)
    acervo = storage.obter()
    try:
        presente = acervo.existe(arq.arquivo_path)
    except storage.ChaveInvalida:
        logger.error("arquivo_path inválido (id=%s)", arq.id)
        raise HTTPException(404, "Arquivo não encontrado") from None
    if not presente:
        raise HTTPException(404, "Arquivo não encontrado no armazenamento")

    try:
        if provedor.original:
            corpo, mime = None, provedor.descrever(arq).mime
        else:
            with acervo.caminho_local(arq.arquivo_path) as caminho:
                corpo, mime = provedor.conteudo(db, arq, caminho)
    except providers.ConversaoIndisponivel as e:
        raise HTTPException(415, str(e)) from None
    except Exception:
        logger.exception("Falha ao preparar a prévia do arquivo %s", arq.id)
        raise HTTPException(422, "Não foi possível gerar a prévia deste arquivo") from None

    registrar(db, Action.VISUALIZACAO, user=perms.user, session_id=get_session_id(request),
              entity_type="documento_arquivo", entity_id=arq.id, document_id=arq.documento_id,
              metadata={"via": "visualizador", "provedor": provedor.nome})

    cabecalhos = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"}
    if mime.startswith("image/svg") or mime.startswith("text/"):
        cabecalhos["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'"
    if corpo is None:
        return acervo.resposta(arq.arquivo_path, arq.arquivo_nome, mime,
                               headers=cabecalhos, inline=True)
    if isinstance(corpo, bytes):
        return Response(corpo, media_type=mime, headers={
            **cabecalhos, "Content-Disposition": "inline"})
    return FileResponse(corpo, media_type=mime, headers=cabecalhos,
                        content_disposition_type="inline", filename=arq.arquivo_nome)


__all__ = ["router"]
