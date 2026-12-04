"""API da GRD / Transmittal (FASES 23, 24 e 25)."""
from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session, joinedload

import config
import schemas as schemas_legado
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.auth.deps import get_current_user
from indoc.collab import notificacoes
from indoc.collab.models import TipoNotificacao
from indoc.core.request_context import get_origem
from indoc.core.time import utcnow
from indoc.permissions.constants import Permission
from indoc.permissions.deps import get_permissions
from indoc.permissions.service import PermissionService
from indoc.permissions.service import documento as rec_documento
from indoc.permissions.service import projeto as rec_projeto
from indoc.transmittal import service
from indoc.transmittal.models import (
    STATUS_GRD,
    StatusGRD,
    TemplateNumeroGRD,
    Transmittal,
    TransmittalDestinatario,
    TransmittalDocument,
)
from indoc.users.models import User

router = APIRouter(prefix="/grds", tags=["grd"])


# ────────────────────────── schemas ──────────────────────────

class GRDCreate(BaseModel):
    projeto_id: int
    destino: str = Field(min_length=1, max_length=200)
    origem: Optional[str] = Field(default=None, max_length=200)
    finalidade_id: Optional[int] = None
    motivo: Optional[str] = None
    observacao: Optional[str] = None
    prazo_resposta: Optional[date] = None
    destinatarios: list[int] = []


class GRDUpdate(BaseModel):
    destino: Optional[str] = Field(default=None, min_length=1, max_length=200)
    origem: Optional[str] = Field(default=None, max_length=200)
    finalidade_id: Optional[int] = None
    motivo: Optional[str] = None
    observacao: Optional[str] = None
    prazo_resposta: Optional[date] = None


class ItemIn(BaseModel):
    documento_id: int
    revisao_id: Optional[int] = None
    arquivo_id: Optional[int] = None
    observacao: Optional[str] = None


class ItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ordem: int
    documento_id: int
    revisao_id: int
    arquivo_id: Optional[int] = None
    codigo: Optional[str] = None
    titulo: Optional[str] = None
    revisao_rotulo: Optional[str] = None
    checksum_sha256: Optional[str] = None
    observacao: Optional[str] = None


class DestinatarioOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    usuario_id: int
    usuario: Optional[str] = None
    confirmado: bool = False
    confirmado_em: Optional[datetime] = None
    confirmado_ip: Optional[str] = None
    visualizado_em: Optional[datetime] = None


class GRDOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    numero: str
    projeto_id: int
    projeto: Optional[str] = None
    origem: Optional[str] = None
    destino: str
    finalidade: Optional[str] = None
    finalidade_id: Optional[int] = None
    motivo: Optional[str] = None
    observacao: Optional[str] = None
    status: str
    editavel: bool = False
    data_emissao: Optional[date] = None
    prazo_resposta: Optional[date] = None
    created_at: datetime
    emitida_em: Optional[datetime] = None
    emitida_por: Optional[str] = None
    total_itens: int = 0
    total_confirmacoes: int = 0


class GRDDetalheOut(GRDOut):
    itens: list[ItemOut] = []
    destinatarios: list[DestinatarioOut] = []


class PaginaGRDOut(BaseModel):
    total: int
    skip: int
    limit: int
    itens: list[GRDOut]


class TemplateGRDIn(BaseModel):
    nome: str = Field(min_length=1, max_length=200)
    template: str = Field(min_length=1, max_length=300)
    projeto_id: Optional[int] = None
    tamanho_sequencial: int = Field(default=4, ge=1, le=10)

    @field_validator("template")
    @classmethod
    def _valido(cls, v):
        try:
            service.validar_template(v)
        except service.TemplateGRDInvalido as e:
            raise ValueError(str(e)) from None
        return v


class TemplateGRDOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nome: str
    template: str
    projeto_id: Optional[int] = None
    tamanho_sequencial: int
    ativo: bool


# ────────────────────────── helpers ──────────────────────────

def _grd_ou_404(db: Session, grd_id: int) -> Transmittal:
    grd = (
        db.query(Transmittal)
        .options(
            joinedload(Transmittal.projeto),
            joinedload(Transmittal.finalidade),
            joinedload(Transmittal.emitida_por),
            joinedload(Transmittal.itens),
            joinedload(Transmittal.destinatarios).joinedload(TransmittalDestinatario.usuario),
        )
        .filter(Transmittal.id == grd_id)
        .first()
    )
    if not grd:
        raise HTTPException(404, "GRD não encontrada")
    return grd


def _grd_out(grd: Transmittal, detalhe: bool = False) -> dict:
    base = {
        "id": grd.id, "numero": grd.numero, "projeto_id": grd.projeto_id,
        "projeto": grd.projeto.nome if grd.projeto else None,
        "origem": grd.origem, "destino": grd.destino,
        "finalidade": grd.finalidade.nome if grd.finalidade else None,
        "finalidade_id": grd.finalidade_id,
        "motivo": grd.motivo, "observacao": grd.observacao,
        "status": grd.status, "editavel": grd.editavel,
        "data_emissao": grd.data_emissao, "prazo_resposta": grd.prazo_resposta,
        "created_at": grd.created_at, "emitida_em": grd.emitida_em,
        "emitida_por": grd.emitida_por.username if grd.emitida_por else None,
        "total_itens": len(grd.itens),
        "total_confirmacoes": sum(1 for d in grd.destinatarios if d.confirmado),
    }
    if not detalhe:
        return base
    return {
        **base,
        "itens": grd.itens,
        "destinatarios": [
            {
                "id": d.id, "usuario_id": d.usuario_id,
                "usuario": d.usuario.username if d.usuario else None,
                "confirmado": d.confirmado, "confirmado_em": d.confirmado_em,
                "confirmado_ip": d.confirmado_ip, "visualizado_em": d.visualizado_em,
            }
            for d in grd.destinatarios
        ],
    }


def _exigir_edicao(grd: Transmittal) -> None:
    if not grd.editavel:
        raise HTTPException(
            400,
            f"GRD '{grd.numero}' está {grd.status} e não pode mais ser alterada. "
            "Emita outra GRD para corrigir.",
        )


# ────────────────────────── GRD ──────────────────────────

@router.get("", response_model=PaginaGRDOut)
def listar(
    projeto_id: Optional[int] = None,
    status: Optional[str] = None,
    destino: Optional[str] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(config.DEFAULT_PAGE_SIZE, ge=1, le=config.MAX_PAGE_SIZE),
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """GRDs dos projetos que o usuário pode ler."""
    q = db.query(Transmittal).options(
        joinedload(Transmittal.projeto),
        joinedload(Transmittal.finalidade),
        joinedload(Transmittal.emitida_por),
        joinedload(Transmittal.itens),
        joinedload(Transmittal.destinatarios),
    )
    if projeto_id:
        q = q.filter(Transmittal.projeto_id == projeto_id)
    if status:
        if status not in STATUS_GRD:
            raise HTTPException(400, f"Status inválido. Use um de {list(STATUS_GRD)}")
        q = q.filter(Transmittal.status == status)
    if destino:
        q = q.filter(Transmittal.destino.ilike(f"%{destino}%"))

    projetos = perms.projetos_legiveis(Permission.READ)
    if projetos is not None:
        q = q.filter(Transmittal.projeto_id.in_(projetos) if projetos else False)

    total = q.count()
    itens = q.order_by(Transmittal.created_at.desc()).offset(skip).limit(limit).all()
    return {"total": total, "skip": skip, "limit": limit,
            "itens": [_grd_out(g) for g in itens]}


@router.post("", response_model=GRDDetalheOut, status_code=201)
def criar(
    data: GRDCreate,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Cria a GRD em rascunho, já com o número reservado.

    O número é gerado agora, não na emissão: a GRD precisa ser identificável
    enquanto está sendo montada.
    """
    perms.exigir(Permission.DISTRIBUTE, rec_projeto(data.projeto_id))

    grd = Transmittal(
        numero=service.gerar_numero(db, data.projeto_id),
        projeto_id=data.projeto_id,
        origem=data.origem, destino=data.destino,
        finalidade_id=data.finalidade_id, motivo=data.motivo,
        observacao=data.observacao, prazo_resposta=data.prazo_resposta,
        created_by_id=perms.user.id,
    )
    db.add(grd)
    db.flush()

    for usuario_id in set(data.destinatarios):
        if db.query(User.id).filter(User.id == usuario_id).first():
            db.add(TransmittalDestinatario(transmittal_id=grd.id, usuario_id=usuario_id))
    db.commit()

    grd = _grd_ou_404(db, grd.id)
    registrar(db, Action.GRD, user=perms.user, entity_type="transmittal",
              entity_id=grd.id, project_id=grd.projeto_id,
              after={"numero": grd.numero, "destino": grd.destino},
              metadata={"operacao": "criacao"})
    return _grd_out(grd, detalhe=True)


@router.get("/{grd_id}", response_model=GRDDetalheOut)
def detalhe(
    grd_id: int,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    grd = _grd_ou_404(db, grd_id)
    perms.exigir(Permission.READ, rec_projeto(grd.projeto_id))

    # Destinatário que abre a GRD tem a visualização registrada — é o primeiro
    # rastro da entrega, antes mesmo da confirmação formal.
    destinatario = next(
        (d for d in grd.destinatarios if d.usuario_id == perms.user.id), None
    )
    if destinatario and destinatario.visualizado_em is None:
        destinatario.visualizado_em = utcnow()
        db.commit()

    return _grd_out(grd, detalhe=True)


@router.put("/{grd_id}", response_model=GRDDetalheOut)
def atualizar(
    grd_id: int,
    data: GRDUpdate,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    grd = _grd_ou_404(db, grd_id)
    perms.exigir(Permission.DISTRIBUTE, rec_projeto(grd.projeto_id))
    _exigir_edicao(grd)

    informados = data.model_dump(exclude_unset=True)
    antes = {c: getattr(grd, c) for c in informados}
    for campo, valor in informados.items():
        setattr(grd, campo, valor)
    db.commit()

    registrar(db, Action.GRD, user=perms.user, entity_type="transmittal",
              entity_id=grd.id, project_id=grd.projeto_id,
              before=antes, after=informados)
    return _grd_out(_grd_ou_404(db, grd_id), detalhe=True)


@router.delete("/{grd_id}", response_model=schemas_legado.OkOut)
def excluir(
    grd_id: int,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Só rascunho é excluído. GRD emitida se cancela, preservando o registro."""
    grd = _grd_ou_404(db, grd_id)
    perms.exigir(Permission.DISTRIBUTE, rec_projeto(grd.projeto_id))
    if grd.emitida:
        raise HTTPException(
            400, "GRD emitida não pode ser excluída. Use o cancelamento."
        )

    numero = grd.numero
    projeto_id = grd.projeto_id
    db.delete(grd)
    db.commit()
    registrar(db, Action.GRD, user=perms.user, entity_type="transmittal",
              entity_id=grd_id, project_id=projeto_id,
              before={"numero": numero}, metadata={"operacao": "exclusao"})
    return {"ok": True}


# ────────────────────────── itens ──────────────────────────

@router.post("/{grd_id}/itens", response_model=ItemOut, status_code=201)
def adicionar(
    grd_id: int,
    data: ItemIn,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Inclui um documento, congelando qual revisão está saindo.

    Exige `distribute` na GRD **e** `read` no documento: não se distribui o que
    não se pode ver.
    """
    grd = _grd_ou_404(db, grd_id)
    perms.exigir(Permission.DISTRIBUTE, rec_projeto(grd.projeto_id))
    _exigir_edicao(grd)
    perms.exigir(Permission.READ, rec_documento(data.documento_id))

    try:
        item = service.adicionar_item(
            db, grd, data.documento_id, data.revisao_id,
            data.arquivo_id, data.observacao,
        )
    except ValueError as e:
        raise HTTPException(400, str(e)) from None

    db.commit()
    db.refresh(item)
    registrar(db, Action.GRD, user=perms.user, entity_type="transmittal",
              entity_id=grd.id, project_id=grd.projeto_id,
              document_id=data.documento_id,
              after={"codigo": item.codigo, "revisao": item.revisao_rotulo},
              metadata={"operacao": "inclusao_de_item"})
    return item


@router.delete("/{grd_id}/itens/{item_id}", response_model=schemas_legado.OkOut)
def remover_item(
    grd_id: int,
    item_id: int,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    grd = _grd_ou_404(db, grd_id)
    perms.exigir(Permission.DISTRIBUTE, rec_projeto(grd.projeto_id))
    _exigir_edicao(grd)

    item = db.query(TransmittalDocument).filter(
        TransmittalDocument.id == item_id,
        TransmittalDocument.transmittal_id == grd_id,
    ).first()
    if not item:
        raise HTTPException(404, "Item não encontrado nesta GRD")

    antes = {"codigo": item.codigo, "revisao": item.revisao_rotulo}
    db.delete(item)
    db.commit()
    registrar(db, Action.GRD, user=perms.user, entity_type="transmittal",
              entity_id=grd_id, project_id=grd.projeto_id,
              before=antes, metadata={"operacao": "remocao_de_item"})
    return {"ok": True}


# ────────────────────────── destinatários ──────────────────────────
# Até a FASE 11 os destinatários só podiam ser informados na criação. Com a
# matriz de distribuição (`indoc/distribution`) sugerindo nomes depois que os
# itens entram, o rascunho precisa aceitar inclusão e remoção avulsas.

class DestinatarioIn(BaseModel):
    usuario_id: int


@router.post("/{grd_id}/destinatarios", response_model=DestinatarioOut, status_code=201)
def adicionar_destinatario(
    grd_id: int,
    data: DestinatarioIn,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    grd = _grd_ou_404(db, grd_id)
    perms.exigir(Permission.DISTRIBUTE, rec_projeto(grd.projeto_id))
    _exigir_edicao(grd)

    usuario = db.query(User).filter(
        User.id == data.usuario_id, User.is_active.is_(True)
    ).first()
    if usuario is None:
        raise HTTPException(404, "Usuário não encontrado")
    if any(d.usuario_id == usuario.id for d in grd.destinatarios):
        raise HTTPException(409, f"{usuario.username} já é destinatário desta GRD")

    dest = TransmittalDestinatario(transmittal_id=grd.id, usuario_id=usuario.id)
    db.add(dest)
    db.commit()
    db.refresh(dest)
    registrar(db, Action.GRD, user=perms.user, entity_type="transmittal",
              entity_id=grd.id, project_id=grd.projeto_id,
              after={"destinatario": usuario.username},
              metadata={"operacao": "inclusao_de_destinatario"})
    return {"id": dest.id, "usuario_id": usuario.id, "usuario": usuario.username,
            "confirmado": False}


@router.delete("/{grd_id}/destinatarios/{dest_id}", response_model=schemas_legado.OkOut)
def remover_destinatario(
    grd_id: int,
    dest_id: int,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    grd = _grd_ou_404(db, grd_id)
    perms.exigir(Permission.DISTRIBUTE, rec_projeto(grd.projeto_id))
    _exigir_edicao(grd)

    dest = next((d for d in grd.destinatarios if d.id == dest_id), None)
    if dest is None:
        raise HTTPException(404, "Destinatário não encontrado nesta GRD")

    nome = dest.usuario.username if dest.usuario else dest.usuario_id
    db.delete(dest)
    db.commit()
    registrar(db, Action.GRD, user=perms.user, entity_type="transmittal",
              entity_id=grd.id, project_id=grd.projeto_id,
              before={"destinatario": nome},
              metadata={"operacao": "remocao_de_destinatario"})
    return {"ok": True}


# ────────────────────────── emissão ──────────────────────────

@router.post("/{grd_id}/emitir", response_model=GRDDetalheOut)
def emitir(
    grd_id: int,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Emite a GRD. A partir daqui a lista de itens está congelada."""
    grd = _grd_ou_404(db, grd_id)
    perms.exigir(Permission.DISTRIBUTE, rec_projeto(grd.projeto_id))

    try:
        service.emitir(db, grd, perms.user)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    db.commit()

    notificacoes.notificar(
        db, [d.usuario_id for d in grd.destinatarios], TipoNotificacao.NOVA_GRD,
        titulo=f"GRD {grd.numero} recebida",
        mensagem=f"{len(grd.itens)} documento(s) enviados por "
                 f"{grd.origem or 'controle documental'}.",
        link=f"/grds/{grd.id}",
        origem_usuario_id=perms.user.id,
    )
    registrar(db, Action.GRD, user=perms.user, entity_type="transmittal",
              entity_id=grd.id, project_id=grd.projeto_id,
              after={"numero": grd.numero, "status": grd.status,
                     "itens": len(grd.itens)},
              metadata={"operacao": "emissao"})
    from indoc.integrations import eventos
    eventos.publicar(db, "grd_emitida", {
        "grd_id": grd.id, "numero": grd.numero, "projeto_id": grd.projeto_id,
        "destino": grd.destino,
        "itens": [{"codigo": i.codigo, "revisao": i.revisao_rotulo} for i in grd.itens],
    })
    return _grd_out(_grd_ou_404(db, grd_id), detalhe=True)


@router.post("/{grd_id}/cancelar", response_model=GRDDetalheOut)
def cancelar(
    grd_id: int,
    motivo: Optional[str] = None,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Cancela a GRD, preservando o registro do que foi enviado."""
    grd = _grd_ou_404(db, grd_id)
    perms.exigir(Permission.DISTRIBUTE, rec_projeto(grd.projeto_id))
    if grd.status == StatusGRD.CANCELADA.value:
        raise HTTPException(400, "GRD já cancelada")

    anterior = grd.status
    grd.status = StatusGRD.CANCELADA.value
    grd.cancelada_em = utcnow()
    grd.motivo_cancelamento = motivo
    db.commit()

    registrar(db, Action.GRD, user=perms.user, entity_type="transmittal",
              entity_id=grd.id, project_id=grd.projeto_id,
              before={"status": anterior}, after={"status": grd.status},
              metadata={"operacao": "cancelamento", "motivo": motivo})
    return _grd_out(_grd_ou_404(db, grd_id), detalhe=True)


# ────────────────────────── recebimento (FASE 25) ──────────────────────────

@router.post("/{grd_id}/confirmar", response_model=DestinatarioOut)
def confirmar_recebimento(
    grd_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Confirma o recebimento. Registra quem, quando e de onde.

    Só um destinatário confirma — é a assinatura dele, não de terceiro.
    """
    grd = _grd_ou_404(db, grd_id)
    if not grd.emitida:
        raise HTTPException(400, "Só é possível confirmar GRD emitida")

    destinatario = next(
        (d for d in grd.destinatarios if d.usuario_id == user.id), None
    )
    if destinatario is None:
        raise HTTPException(403, "Você não é destinatário desta GRD")
    if destinatario.confirmado:
        raise HTTPException(400, "Recebimento já confirmado")

    agora = utcnow()
    destinatario.confirmado_em = agora
    destinatario.confirmado_ip = get_origem().ip
    if destinatario.visualizado_em is None:
        destinatario.visualizado_em = agora

    # A GRD só passa a 'recebida' quando TODOS confirmaram.
    if all(d.confirmado for d in grd.destinatarios):
        grd.status = StatusGRD.RECEBIDA.value
    db.commit()
    db.refresh(destinatario)

    registrar(db, Action.GRD, user=user, entity_type="transmittal",
              entity_id=grd.id, project_id=grd.projeto_id,
              after={"confirmado_em": agora, "ip": destinatario.confirmado_ip},
              metadata={"operacao": "confirmacao_de_recebimento",
                        "numero": grd.numero})
    return {
        "id": destinatario.id, "usuario_id": destinatario.usuario_id,
        "usuario": destinatario.usuario.username if destinatario.usuario else None,
        "confirmado": True, "confirmado_em": destinatario.confirmado_em,
        "confirmado_ip": destinatario.confirmado_ip,
        "visualizado_em": destinatario.visualizado_em,
    }


@router.get("/{grd_id}/comprovante")
def comprovante(
    grd_id: int,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Comprovante de entrega: o que saiu, para quem, quando e confirmado por quem."""
    grd = _grd_ou_404(db, grd_id)
    perms.exigir(Permission.READ, rec_projeto(grd.projeto_id))
    if not grd.emitida:
        raise HTTPException(400, "GRD ainda não emitida")
    return service.comprovante(db, grd)


# ────────────────────────── numeração (FASE 24) ──────────────────────────

@router.get("/config/templates", response_model=list[TemplateGRDOut])
def listar_templates(
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    perms.exigir(Permission.MANAGE_METADATA)
    return db.query(TemplateNumeroGRD).order_by(TemplateNumeroGRD.projeto_id).all()


@router.put("/config/templates", response_model=TemplateGRDOut)
def definir_template(
    data: TemplateGRDIn,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Um template por projeto; `projeto_id` nulo define o padrão global."""
    perms.exigir(Permission.MANAGE_METADATA)

    template = db.query(TemplateNumeroGRD).filter(
        TemplateNumeroGRD.projeto_id.is_(None) if data.projeto_id is None
        else TemplateNumeroGRD.projeto_id == data.projeto_id
    ).first()
    if template is None:
        template = TemplateNumeroGRD(projeto_id=data.projeto_id)
        db.add(template)

    template.nome = data.nome
    template.template = data.template
    template.tamanho_sequencial = data.tamanho_sequencial
    db.commit()
    db.refresh(template)

    registrar(db, Action.EDICAO, user=perms.user, entity_type="template_grd",
              entity_id=template.id, project_id=data.projeto_id,
              after={"template": template.template})
    return template


@router.get("/{grd_id}/pdf")
def pdf(
    grd_id: int,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """A GRD impressa (FASES 23 e 44).

    Monta a `Tabela` e entrega ao framework de relatórios em vez de gerar o
    PDF aqui: um segundo gerador de PDF no sistema acabaria divergindo do
    primeiro em margem, fonte e rodapé, e a GRD é o documento que sai da
    empresa.

    Os dados vêm do MESMO `service.comprovante` que alimenta o JSON — a
    revisão e o checksum impressos são os que ficaram congelados no item.
    """
    from indoc.reports.base import Coluna, Tabela
    from indoc.reports.router import responder

    grd = _grd_ou_404(db, grd_id)
    perms.exigir(Permission.READ, rec_projeto(grd.projeto_id))

    dados = service.comprovante(db, grd)
    contexto = [
        ("Projeto", dados["projeto"] or "—"),
        ("Destino", dados["destino"] or "—"),
        ("Finalidade", dados["finalidade"] or "—"),
        ("Status", grd.status),
    ]
    if dados["emitida_em"]:
        contexto.append(("Emitida em (UTC)", dados["emitida_em"].strftime("%d/%m/%Y %H:%M")))
    if dados["emitida_por"]:
        contexto.append(("Emitida por", dados["emitida_por"]))
    if grd.prazo_resposta:
        contexto.append(("Prazo de resposta", grd.prazo_resposta.strftime("%d/%m/%Y")))

    confirmadas = dados["confirmacoes"]
    if confirmadas:
        contexto.append((
            "Confirmado por",
            "; ".join(
                f"{c['usuario']} em {c['confirmado_em'].strftime('%d/%m/%Y %H:%M')}"
                f" ({c['ip'] or 'IP não registrado'})"
                for c in confirmadas
            ),
        ))

    tabela = Tabela(
        titulo=f"GRD {dados['numero']}",
        subtitulo=grd.motivo or None,
        colunas=[
            Coluna("ordem", "#", tipo="numero", largura=4),
            Coluna("codigo", "Código"),
            Coluna("titulo", "Título"),
            Coluna("revisao", "Rev", largura=6),
            Coluna("checksum", "SHA-256 do arquivo enviado"),
        ],
        linhas=[
            {"ordem": i, **doc}
            for i, doc in enumerate(dados["documentos"], start=1)
        ],
        contexto=contexto,
    )

    registrar(db, Action.EXPORTACAO, user=perms.user, entity_type="grd",
              entity_id=grd.id, project_id=grd.projeto_id,
              metadata={"formato": "pdf", "numero": grd.numero})

    return responder(tabela, "pdf", f"GRD-{grd.numero}", paisagem=True)
