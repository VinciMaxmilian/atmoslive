"""API de comentários e notificações (FASES 16, 17, 18 e 19)."""
import re
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session, joinedload

import config
import schemas as schemas_legado
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.auth.deps import get_current_user
from indoc.collab import notificacoes
from indoc.collab.models import (
    ESTADOS_NOTIFICACAO,
    STATUS_COMENTARIO,
    STATUS_PENDENTES,
    TIPOS_NOTIFICACAO,
    ComentarioMencao,
    DocumentComment,
    EstadoNotificacao,
    Notification,
    PreferenciaNotificacao,
    StatusComentario,
)
from indoc.core.time import utcnow
from indoc.documents.models import Documento
from indoc.documents.revisao import Revisao
from indoc.permissions.constants import Permission
from indoc.permissions.deps import get_permissions
from indoc.permissions.service import PermissionService
from indoc.permissions.service import documento as rec_documento
from indoc.users.models import User

router = APIRouter(tags=["colaboracao"])

# @usuario — o nome segue as mesmas regras do username.
MENCAO = re.compile(r"@([A-Za-z0-9._-]{3,100})")
TEXTO_REMOVIDO = "[comentário removido]"


# ────────────────────────── schemas ──────────────────────────

class ComentarioCreate(BaseModel):
    texto: str = Field(min_length=1, max_length=10000)
    revisao_id: Optional[int] = None
    parent_id: Optional[int] = None
    # ── FASE 17: folha técnica ──
    codigo: Optional[str] = Field(default=None, max_length=30)
    disciplina_id: Optional[int] = None
    pagina: Optional[int] = Field(default=None, ge=1)
    item: Optional[str] = Field(default=None, max_length=100)


class ComentarioUpdate(BaseModel):
    texto: Optional[str] = Field(default=None, min_length=1, max_length=10000)
    status: Optional[str] = None
    resolvido: Optional[bool] = None

    @field_validator("status")
    @classmethod
    def _status_valido(cls, v):
        if v is not None and v not in STATUS_COMENTARIO:
            raise ValueError(f"status inválido. Use um de {list(STATUS_COMENTARIO)}")
        return v


class AutorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str


class ComentarioOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    documento_id: int
    revisao_id: int
    revisao_rotulo: Optional[str] = None
    parent_id: Optional[int] = None
    usuario: Optional[AutorOut] = None
    texto: str
    created_at: datetime
    editado_em: Optional[datetime] = None
    excluido: bool = False
    codigo: Optional[str] = None
    disciplina_id: Optional[int] = None
    pagina: Optional[int] = None
    item: Optional[str] = None
    status: str
    tecnico: bool = False
    resolvido: bool = False
    resolvido_por: Optional[AutorOut] = None
    resolvido_em: Optional[datetime] = None
    mencionados: list[str] = []
    respostas: list["ComentarioOut"] = []


class NotificacaoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tipo: str
    titulo: str
    mensagem: Optional[str] = None
    documento_id: Optional[int] = None
    link: Optional[str] = None
    estado: str
    created_at: datetime
    lida_em: Optional[datetime] = None


class PaginaNotificacoesOut(BaseModel):
    total: int
    nao_lidas: int
    skip: int
    limit: int
    itens: list[NotificacaoOut]


class PreferenciaIn(BaseModel):
    tipo: str
    interna: bool = True
    email: bool = False
    digest_diario: bool = False

    @field_validator("tipo")
    @classmethod
    def _tipo_valido(cls, v):
        if v not in TIPOS_NOTIFICACAO:
            raise ValueError(f"tipo inválido. Use um de {list(TIPOS_NOTIFICACAO)}")
        return v


class PreferenciaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    tipo: str
    interna: bool
    email: bool
    digest_diario: bool


# ────────────────────────── helpers ──────────────────────────

def _doc_ou_404(db: Session, doc_id: int) -> Documento:
    doc = db.query(Documento).filter(Documento.id == doc_id).first()
    if not doc:
        raise HTTPException(404, "Documento não encontrado")
    return doc


def _extrair_mencoes(db: Session, texto: str) -> list[User]:
    """Usuários citados com @. Nome inexistente é ignorado em silêncio —
    escrever '@prazo' num comentário não deve virar erro."""
    nomes = set(MENCAO.findall(texto or ""))
    if not nomes:
        return []
    return db.query(User).filter(
        User.username.in_(nomes), User.is_active.is_(True)
    ).all()


def _comentario_out(c: DocumentComment, com_respostas: bool = True) -> dict:
    return {
        "id": c.id,
        "documento_id": c.documento_id,
        "revisao_id": c.revisao_id,
        "revisao_rotulo": c.revisao.rotulo if c.revisao else None,
        "parent_id": c.parent_id,
        "usuario": c.usuario,
        "texto": TEXTO_REMOVIDO if c.excluido else c.texto,
        "created_at": c.created_at,
        "editado_em": c.editado_em,
        "excluido": c.excluido,
        "codigo": c.codigo,
        "disciplina_id": c.disciplina_id,
        "pagina": c.pagina,
        "item": c.item,
        "status": c.status,
        "tecnico": c.tecnico,
        "resolvido": c.resolvido,
        "resolvido_por": c.resolvido_por,
        "resolvido_em": c.resolvido_em,
        "mencionados": [m.usuario.username for m in c.mencoes if m.usuario],
        "respostas": [_comentario_out(r, False) for r in c.respostas] if com_respostas else [],
    }


# ────────────────────────── comentários ──────────────────────────

@router.get("/documentos/{doc_id}/comentarios", response_model=list[ComentarioOut])
def listar_comentarios(
    doc_id: int,
    revisao_id: Optional[int] = None,
    apenas_pendentes: bool = False,
    apenas_tecnicos: bool = False,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Comentários do documento, em threads.

    Sem `revisao_id`, traz de todas as revisões — o histórico completo, que o
    plano exige preservar.
    """
    perms.exigir(Permission.READ, rec_documento(doc_id))
    _doc_ou_404(db, doc_id)

    q = (
        db.query(DocumentComment)
        .options(
            joinedload(DocumentComment.usuario),
            joinedload(DocumentComment.resolvido_por),
            joinedload(DocumentComment.revisao),
            joinedload(DocumentComment.mencoes).joinedload(ComentarioMencao.usuario),
            joinedload(DocumentComment.respostas).joinedload(DocumentComment.usuario),
        )
        .filter(
            DocumentComment.documento_id == doc_id,
            DocumentComment.parent_id.is_(None),  # só as raízes; respostas vêm aninhadas
        )
    )
    if revisao_id:
        q = q.filter(DocumentComment.revisao_id == revisao_id)
    if apenas_pendentes:
        q = q.filter(DocumentComment.status.in_([str(s) for s in STATUS_PENDENTES]))
    if apenas_tecnicos:
        q = q.filter(DocumentComment.codigo.isnot(None) | DocumentComment.pagina.isnot(None))

    return [
        _comentario_out(c)
        for c in q.order_by(DocumentComment.created_at.desc()).all()
    ]


@router.post("/documentos/{doc_id}/comentarios", response_model=ComentarioOut,
             status_code=201)
def comentar(
    doc_id: int,
    data: ComentarioCreate,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Comenta o documento.

    Sem `revisao_id`, o comentário vai para a revisão ATUAL — é o que quase
    sempre se quer, e evita que a interface precise descobrir isso sozinha.
    """
    perms.exigir(Permission.COMMENT, rec_documento(doc_id))
    doc = _doc_ou_404(db, doc_id)

    revisao_id = data.revisao_id or doc.revisao_atual_id
    if revisao_id is None:
        raise HTTPException(400, "O documento não tem revisão à qual anexar o comentário")
    revisao = db.query(Revisao).filter(
        Revisao.id == revisao_id, Revisao.documento_id == doc_id
    ).first()
    if revisao is None:
        raise HTTPException(400, "Revisão não pertence a este documento")

    if data.parent_id is not None:
        pai = db.query(DocumentComment).filter(
            DocumentComment.id == data.parent_id,
            DocumentComment.documento_id == doc_id,
        ).first()
        if pai is None:
            raise HTTPException(400, "Comentário respondido não encontrado neste documento")
        if pai.parent_id is not None:
            # Threads de um nível: responder a uma resposta vai para a mesma
            # thread, em vez de criar aninhamento sem fim.
            data.parent_id = pai.parent_id

    comentario = DocumentComment(
        documento_id=doc_id,
        revisao_id=revisao_id,
        parent_id=data.parent_id,
        usuario_id=perms.user.id,
        texto=data.texto,
        codigo=data.codigo,
        disciplina_id=data.disciplina_id,
        pagina=data.pagina,
        item=data.item,
        status=StatusComentario.ABERTO.value,
    )
    db.add(comentario)
    db.flush()

    mencionados = _extrair_mencoes(db, data.texto)
    for u in mencionados:
        db.add(ComentarioMencao(comentario_id=comentario.id, usuario_id=u.id))

    # Responder marca o comentário-pai como respondido — é o ciclo da FASE 17.
    if comentario.parent_id:
        pai = db.query(DocumentComment).filter(
            DocumentComment.id == comentario.parent_id
        ).first()
        if pai and pai.status == StatusComentario.ABERTO.value:
            pai.status = StatusComentario.RESPONDIDO.value

    db.commit()
    db.refresh(comentario)

    notificacoes.notificar_comentario(
        db, comentario, doc, [u.id for u in mencionados], perms.user
    )
    registrar(
        db, Action.COMENTARIO, user=perms.user,
        entity_type="comentario", entity_id=comentario.id,
        project_id=doc.projeto_id, document_id=doc.id,
        after={"revisao_id": revisao_id, "texto": data.texto[:500],
               "tecnico": comentario.tecnico},
    )
    return _comentario_out(comentario)


@router.put("/comentarios/{comentario_id}", response_model=ComentarioOut)
def atualizar_comentario(
    comentario_id: int,
    data: ComentarioUpdate,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Edita o texto (só o autor) ou muda o status (quem pode comentar).

    Editar carimba `editado_em`: o leitor precisa saber que o texto mudou
    depois de ter sido respondido.
    """
    comentario = db.query(DocumentComment).filter(
        DocumentComment.id == comentario_id
    ).first()
    if not comentario:
        raise HTTPException(404, "Comentário não encontrado")
    if comentario.excluido:
        raise HTTPException(400, "Comentário removido não pode ser alterado")

    perms.exigir(Permission.COMMENT, rec_documento(comentario.documento_id))
    antes = {"texto": comentario.texto, "status": comentario.status,
             "resolvido": comentario.resolvido}

    if data.texto is not None:
        if comentario.usuario_id != perms.user.id and not perms.is_admin:
            raise HTTPException(403, "Só o autor pode editar o texto do comentário")
        comentario.texto = data.texto
        comentario.editado_em = utcnow()

    if data.status is not None:
        comentario.status = data.status
    if data.resolvido is not None:
        comentario.resolvido = data.resolvido
        comentario.resolvido_por_id = perms.user.id if data.resolvido else None
        comentario.resolvido_em = utcnow() if data.resolvido else None
        if data.resolvido and data.status is None:
            comentario.status = StatusComentario.ENCERRADO.value

    db.commit()
    db.refresh(comentario)

    registrar(db, Action.COMENTARIO, user=perms.user, entity_type="comentario",
              entity_id=comentario.id, document_id=comentario.documento_id,
              before=antes,
              after={"texto": comentario.texto[:500], "status": comentario.status,
                     "resolvido": comentario.resolvido})
    return _comentario_out(comentario)


@router.delete("/comentarios/{comentario_id}", response_model=schemas_legado.OkOut)
def remover_comentario(
    comentario_id: int,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Remove o texto, preserva o registro.

    O plano é explícito: nunca perder histórico de comentários. A linha, o
    autor e a data permanecem, e as respostas continuam encadeadas.
    """
    comentario = db.query(DocumentComment).filter(
        DocumentComment.id == comentario_id
    ).first()
    if not comentario:
        raise HTTPException(404, "Comentário não encontrado")
    if comentario.usuario_id != perms.user.id and not perms.is_admin:
        raise HTTPException(403, "Só o autor ou um admin pode remover o comentário")

    antes = {"texto": comentario.texto}
    comentario.excluido_em = utcnow()
    comentario.texto = TEXTO_REMOVIDO
    db.commit()

    registrar(db, Action.COMENTARIO, user=perms.user, entity_type="comentario",
              entity_id=comentario_id, document_id=comentario.documento_id,
              before=antes, metadata={"operacao": "remocao"})
    return {"ok": True}


# ────────────────────────── notificações ──────────────────────────

@router.get("/notificacoes", response_model=PaginaNotificacoesOut)
def listar_notificacoes(
    estado: Optional[str] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(config.DEFAULT_PAGE_SIZE, ge=1, le=config.MAX_PAGE_SIZE),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if estado is not None and estado not in ESTADOS_NOTIFICACAO:
        raise HTTPException(400, f"Estado inválido. Use um de {list(ESTADOS_NOTIFICACAO)}")

    q = db.query(Notification).filter(Notification.usuario_id == user.id)
    if estado:
        q = q.filter(Notification.estado == estado)
    else:
        # Arquivadas só aparecem quando pedidas explicitamente.
        q = q.filter(Notification.estado != EstadoNotificacao.ARQUIVADA.value)

    total = q.count()
    itens = q.order_by(Notification.created_at.desc()).offset(skip).limit(limit).all()
    return {
        "total": total,
        "nao_lidas": notificacoes.nao_lidas(db, user.id),
        "skip": skip, "limit": limit, "itens": itens,
    }


@router.post("/notificacoes/marcar-lidas", response_model=schemas_legado.OkOut)
def marcar_lidas(
    ids: Optional[list[int]] = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Sem `ids`, marca todas as não lidas."""
    notificacoes.marcar_lidas(db, user.id, ids)
    return {"ok": True}


@router.put("/notificacoes/{notificacao_id}/arquivar", response_model=schemas_legado.OkOut)
def arquivar(
    notificacao_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    n = db.query(Notification).filter(
        Notification.id == notificacao_id, Notification.usuario_id == user.id
    ).first()
    if not n:
        raise HTTPException(404, "Notificação não encontrada")
    n.estado = EstadoNotificacao.ARQUIVADA.value
    db.commit()
    return {"ok": True}


# ────────────────────────── preferências (FASE 19) ──────────────────────────

@router.get("/notificacoes/preferencias", response_model=list[PreferenciaOut])
def listar_preferencias(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Todos os tipos, com o valor efetivo.

    Tipo sem linha gravada aparece com o padrão (interna ligada) — a interface
    não precisa saber que a ausência significa "sim".
    """
    gravadas = {
        p.tipo: p for p in db.query(PreferenciaNotificacao).filter(
            PreferenciaNotificacao.usuario_id == user.id
        ).all()
    }
    saida = []
    for tipo in TIPOS_NOTIFICACAO:
        p = gravadas.get(tipo)
        saida.append({
            "tipo": tipo,
            "interna": p.interna if p else True,
            "email": p.email if p else False,
            "digest_diario": p.digest_diario if p else False,
        })
    return saida


@router.put("/notificacoes/preferencias", response_model=PreferenciaOut)
def definir_preferencia(
    data: PreferenciaIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    pref = db.query(PreferenciaNotificacao).filter(
        PreferenciaNotificacao.usuario_id == user.id,
        PreferenciaNotificacao.tipo == data.tipo,
    ).first()
    if pref is None:
        pref = PreferenciaNotificacao(usuario_id=user.id, tipo=data.tipo)
        db.add(pref)

    pref.interna = data.interna
    pref.email = data.email
    pref.digest_diario = data.digest_diario
    db.commit()
    db.refresh(pref)
    return pref


@router.get("/documentos/{doc_id}/comentarios/folha")
def folha_de_comentarios(
    doc_id: int,
    revisao_id: Optional[int] = None,
    formato: str = Query("pdf", description="pdf | xlsx | csv"),
    apenas_pendentes: bool = False,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Folha de comentários técnicos impressa (FASES 17 e 44).

    É o documento que volta ao projetista com o que precisa ser corrigido.
    Diferente da tela, aqui a thread é **achatada**: cada resposta vira uma
    linha própria referida ao comentário pai. Uma folha impressa não tem como
    indentar recursivamente, e o que importa no papel é conseguir percorrer
    item a item.

    Sem `revisao_id`, traz todas as revisões — a folha de uma revisão
    específica é o caso comum, mas o histórico completo é o que permite
    conferir se um comentário antigo foi mesmo atendido.
    """
    from indoc.reports.base import Coluna, Tabela
    from indoc.reports.router import responder

    if formato not in ("pdf", "xlsx", "csv"):
        raise HTTPException(400, "Formato inválido. Use pdf, xlsx ou csv")

    perms.exigir(Permission.READ, rec_documento(doc_id))
    doc = _doc_ou_404(db, doc_id)

    q = db.query(DocumentComment).options(
        joinedload(DocumentComment.usuario),
        joinedload(DocumentComment.resolvido_por),
        joinedload(DocumentComment.revisao),
        joinedload(DocumentComment.disciplina),
    ).filter(
        DocumentComment.documento_id == doc_id,
        DocumentComment.excluido_em.is_(None),
    )
    if revisao_id:
        q = q.filter(DocumentComment.revisao_id == revisao_id)
    if apenas_pendentes:
        q = q.filter(DocumentComment.status.in_([str(s) for s in STATUS_PENDENTES]))

    comentarios = q.order_by(DocumentComment.created_at).all()
    por_id = {c.id: c for c in comentarios}

    linhas = []
    for indice, c in enumerate(comentarios, start=1):
        pai = por_id.get(c.parent_id) if c.parent_id else None
        linhas.append({
            "item": indice,
            "codigo": c.codigo,
            "revisao": c.revisao.rotulo if c.revisao else None,
            "disciplina": c.disciplina.nome if c.disciplina else None,
            "pagina": c.pagina,
            "referencia": c.item,
            # A resposta aponta para o item de que trata: sem isso, achatar a
            # thread perderia a ligação e a folha viraria uma lista solta.
            "responde_a": f"item de {pai.usuario.username}" if pai else None,
            "autor": c.usuario.username if c.usuario else None,
            "data": c.created_at,
            "comentario": c.texto,
            "status": c.status,
            "resolvido_por": c.resolvido_por.username if c.resolvido_por else None,
            "resolvido_em": c.resolvido_em,
        })

    contexto = [("Documento", f"{doc.codigo} — {doc.nome}")]
    if revisao_id:
        revisao = next((c.revisao for c in comentarios if c.revisao), None)
        contexto.append(("Revisão", revisao.rotulo if revisao else str(revisao_id)))
    contexto.append(("Comentários", str(len(linhas))))
    if apenas_pendentes:
        contexto.append(("Filtro", "somente pendentes"))

    tabela = Tabela(
        titulo="Folha de comentários técnicos",
        colunas=[
            Coluna("item", "Item", tipo="numero", largura=5),
            Coluna("codigo", "Código", largura=10),
            Coluna("revisao", "Rev", largura=6),
            Coluna("disciplina", "Disciplina", largura=14),
            Coluna("pagina", "Pág.", tipo="numero", largura=5),
            Coluna("referencia", "Ref.", largura=10),
            Coluna("responde_a", "Responde a", largura=14),
            Coluna("autor", "Autor", largura=12),
            Coluna("data", "Data", tipo="datahora", largura=16),
            Coluna("comentario", "Comentário", largura=60),
            Coluna("status", "Status", largura=10),
            Coluna("resolvido_por", "Resolvido por", largura=12),
        ],
        linhas=linhas, contexto=contexto,
    )

    registrar(db, Action.EXPORTACAO, user=perms.user, entity_type="documento",
              entity_id=doc.id, document_id=doc.id, project_id=doc.projeto_id,
              metadata={"relatorio": "folha_comentarios", "formato": formato,
                        "linhas": len(linhas)})

    return responder(tabela, formato, f"folha-comentarios-{doc.codigo}", paisagem=True)
