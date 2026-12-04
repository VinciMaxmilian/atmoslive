"""API da Lista de Documentos e visões salvas (FASES 20, 21, 22 e 45)."""
from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

import config
import schemas as schemas_legado
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.auth.deps import get_current_user, is_admin
from indoc.ld import service
from indoc.ld.models import LDItem, ListaDocumentos, PesoAvanco, SavedView
from indoc.permissions.constants import Permission
from indoc.permissions.deps import exige
from indoc.permissions.service import PermissionService
from indoc.users.models import User

router = APIRouter(tags=["ld"])


# ────────────────────────── schemas ──────────────────────────

class LinhaLDOut(BaseModel):
    documento_id: Optional[int] = None
    codigo: Optional[str] = None
    titulo: Optional[str] = None
    disciplina: Optional[str] = None
    tipo_documental: Optional[str] = None
    originador: Optional[str] = None
    responsavel: Optional[str] = None
    revisao: Optional[str] = None
    status_documental: Optional[str] = None
    atividade: Optional[str] = None
    data_prevista: Optional[date] = None
    data_real: Optional[date] = None
    avanco: Optional[int] = None
    dias_atraso: Optional[int] = None


class PaginaLDOut(BaseModel):
    total: int
    skip: int
    limit: int
    colunas: list[str] = list(service.COLUNAS)
    colunas_padrao: list[str] = list(service.COLUNAS_PADRAO)
    itens: list[LinhaLDOut]


class LDCreate(BaseModel):
    nome: str = Field(min_length=1, max_length=200)
    descricao: Optional[str] = None
    projeto_id: Optional[int] = None
    filtros_json: Optional[dict] = None
    colunas_json: Optional[list[str]] = None


class LDOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nome: str
    descricao: Optional[str] = None
    projeto_id: Optional[int] = None
    status: str
    versao: int
    origem_id: Optional[int] = None
    congelada: bool = False
    total_itens: int = 0
    created_at: datetime
    congelada_em: Optional[datetime] = None


class PesoIn(BaseModel):
    chave: str = Field(min_length=1, max_length=100)
    peso: int = Field(ge=0, le=100)
    projeto_id: Optional[int] = None


class PesoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    projeto_id: Optional[int] = None
    chave: str
    peso: int


class VisaoIn(BaseModel):
    nome: str = Field(min_length=1, max_length=200)
    recurso: str = "documentos"
    filtros_json: Optional[dict] = None
    colunas_json: Optional[list[str]] = None
    ordenacao: Optional[str] = None
    compartilhada: bool = False


class VisaoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nome: str
    recurso: str
    filtros_json: Optional[dict] = None
    colunas_json: Optional[list[str]] = None
    ordenacao: Optional[str] = None
    compartilhada: bool
    usuario_id: int


# ────────────────────────── LD viva ──────────────────────────

def _filtros_da_query(**kwargs) -> dict:
    return {k: v for k, v in kwargs.items() if v is not None}


@router.get("/ld", response_model=PaginaLDOut)
def lista_de_documentos(
    projeto_id: Optional[int] = None,
    area_id: Optional[int] = None,
    ambiente_id: Optional[int] = None,
    disciplina_id: Optional[int] = None,
    tipo_documental_id: Optional[int] = None,
    status_documental: Optional[str] = None,
    responsavel_id: Optional[int] = None,
    atividade_id: Optional[int] = None,
    nome: Optional[str] = None,
    prevista_de: Optional[date] = None,
    prevista_ate: Optional[date] = None,
    apenas_atrasados: bool = False,
    ordenar_por: str = "codigo",
    descendente: bool = False,
    skip: int = Query(0, ge=0),
    limit: int = Query(config.MAX_PAGE_SIZE, ge=1, le=config.MAX_PAGE_SIZE),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """A LD como está agora. Respeita a ACL como qualquer listagem."""
    filtros = _filtros_da_query(
        projeto_id=projeto_id, area_id=area_id, ambiente_id=ambiente_id,
        disciplina_id=disciplina_id, tipo_documental_id=tipo_documental_id,
        status_documental=status_documental, responsavel_id=responsavel_id,
        atividade_id=atividade_id, nome=nome,
        prevista_de=prevista_de, prevista_ate=prevista_ate,
        apenas_atrasados=apenas_atrasados or None,
    )
    return service.consultar(db, user, filtros, ordenar_por, descendente, skip, limit)


# Rótulo exibido de cada coluna da LD. Usado no XLSX e no PDF; o CSV mantém a
# chave do campo no cabeçalho — ver a nota em `exportar`.
ROTULOS_LD = {
    "codigo": "Código", "titulo": "Título", "disciplina": "Disciplina",
    "tipo_documental": "Tipo", "originador": "Originador", "revisao": "Rev",
    "status_documental": "Status", "atividade": "Atividade",
    "responsavel": "Responsável", "data_prevista": "Prevista",
    "data_real": "Real", "avanco": "Avanço %", "dias_atraso": "Atraso (d)",
}

TIPOS_LD = {
    "data_prevista": "data", "data_real": "data",
    "avanco": "numero", "dias_atraso": "numero",
}


@router.get("/ld/exportar")
def exportar(
    projeto_id: Optional[int] = None,
    disciplina_id: Optional[int] = None,
    status_documental: Optional[str] = None,
    apenas_atrasados: bool = False,
    colunas: Optional[str] = Query(None, description="Separadas por vírgula"),
    formato: str = Query("csv", description="csv | xlsx | pdf"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """LD em CSV, XLSX ou PDF (FASES 20 e 44), filtrada pela ACL de quem exporta.

    Os três formatos saem da MESMA `service.consultar` — não há uma segunda
    consulta para a planilha, que é como o arquivo acabaria discordando da
    tela.

    O cabeçalho do **CSV** continua trazendo a chave do campo (`codigo`,
    `data_prevista`), não o rótulo: é uma exportação de dados, feita para ser
    relida por outra ferramenta. XLSX e PDF são documentos para pessoas e
    trazem o rótulo.
    """
    if formato not in ("csv", "xlsx", "pdf"):
        raise HTTPException(400, "Formato inválido. Use csv, xlsx ou pdf")

    filtros = _filtros_da_query(
        projeto_id=projeto_id, disciplina_id=disciplina_id,
        status_documental=status_documental,
        apenas_atrasados=apenas_atrasados or None,
    )
    dados = service.consultar(db, user, filtros, limit=100000)
    escolhidas = [c.strip() for c in colunas.split(",")] if colunas else None

    registrar(db, Action.EXPORTACAO, user=user, entity_type="ld",
              project_id=projeto_id,
              metadata={"linhas": len(dados["itens"]), "formato": formato,
                        "filtros": filtros})

    if formato == "csv":
        return PlainTextResponse(
            service.para_csv(dados["itens"], escolhidas),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="lista-documentos.csv"'
            },
        )

    from indoc.reports.base import Coluna, Tabela
    from indoc.reports.router import responder

    chaves = [c for c in (escolhidas or service.COLUNAS_PADRAO) if c in service.COLUNAS]
    tabela = Tabela(
        titulo="Lista de Documentos",
        colunas=[
            Coluna(c, ROTULOS_LD.get(c, c), tipo=TIPOS_LD.get(c, "texto"))
            for c in chaves
        ],
        linhas=dados["itens"],
        contexto=_contexto_da_ld(db, filtros, len(dados["itens"])),
    )
    return responder(tabela, formato, "lista-documentos", paisagem=True)


def _contexto_da_ld(db: Session, filtros: dict, total: int) -> list[tuple[str, str]]:
    """Cabeçalho do arquivo: sem isso, duas versões da mesma LD ficam iguais."""
    from indoc.core.time import utcnow
    from indoc.hierarchy.models import Projeto

    itens = [("Emitida em (UTC)", utcnow().strftime("%d/%m/%Y %H:%M")),
             ("Documentos", str(total))]
    if filtros.get("projeto_id"):
        projeto = db.query(Projeto.nome).filter(
            Projeto.id == filtros["projeto_id"]
        ).first()
        if projeto:
            itens.insert(0, ("Projeto", projeto[0]))
    if filtros.get("apenas_atrasados"):
        itens.append(("Filtro", "somente atrasados"))
    return itens


# ────────────────────────── LD congelada ──────────────────────────

def _ld_out(lista: ListaDocumentos, total: int) -> dict:
    return {
        "id": lista.id, "nome": lista.nome, "descricao": lista.descricao,
        "projeto_id": lista.projeto_id, "status": lista.status,
        "versao": lista.versao, "origem_id": lista.origem_id,
        "congelada": lista.congelada, "total_itens": total,
        "created_at": lista.created_at, "congelada_em": lista.congelada_em,
    }


@router.get("/ld/listas", response_model=list[LDOut])
def listar_ldes(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    from sqlalchemy import func

    contagem = dict(
        db.query(LDItem.lista_id, func.count(LDItem.id))
        .group_by(LDItem.lista_id).all()
    )
    return [
        _ld_out(lista, contagem.get(lista.id, 0))
        for lista in db.query(ListaDocumentos)
        .order_by(ListaDocumentos.created_at.desc()).all()
    ]


@router.post("/ld/listas", response_model=LDOut, status_code=201)
def criar_ld(
    data: LDCreate,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(exige(Permission.DISTRIBUTE)),
):
    """Cria a LD em rascunho. Congelar é um passo separado e explícito."""
    lista = ListaDocumentos(
        nome=data.nome, descricao=data.descricao, projeto_id=data.projeto_id,
        filtros_json=data.filtros_json, colunas_json=data.colunas_json,
        created_by_id=perms.user.id,
    )
    db.add(lista)
    db.commit()
    db.refresh(lista)
    registrar(db, Action.CRIACAO, user=perms.user, entity_type="lista_documentos",
              entity_id=lista.id, project_id=data.projeto_id,
              after={"nome": lista.nome, "filtros": data.filtros_json})
    return _ld_out(lista, 0)


@router.get("/ld/listas/{lista_id}", response_model=PaginaLDOut)
def abrir_ld(
    lista_id: int,
    skip: int = Query(0, ge=0),
    limit: int = Query(config.MAX_PAGE_SIZE, ge=1, le=config.MAX_PAGE_SIZE),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Abre a LD.

    **Congelada** devolve a fotografia gravada — não reexecuta os filtros, que
    é o ponto de congelar. **Rascunho** reaplica os filtros no estado atual.
    """
    lista = db.query(ListaDocumentos).filter(ListaDocumentos.id == lista_id).first()
    if not lista:
        raise HTTPException(404, "Lista não encontrada")

    if not lista.congelada:
        return service.consultar(db, user, lista.filtros_json or {},
                                 skip=skip, limit=limit)

    q = db.query(LDItem).filter(LDItem.lista_id == lista_id).order_by(LDItem.ordem)
    total = q.count()
    itens = q.offset(skip).limit(limit).all()
    return {
        "total": total, "skip": skip, "limit": limit,
        "itens": [
            {
                "documento_id": i.documento_id, "codigo": i.codigo, "titulo": i.titulo,
                "disciplina": i.disciplina, "tipo_documental": i.tipo_documental,
                "originador": i.originador, "responsavel": i.responsavel,
                "revisao": i.revisao, "status_documental": i.status_documental,
                "atividade": i.atividade, "data_prevista": i.data_prevista,
                "data_real": i.data_real, "avanco": i.avanco,
                "dias_atraso": i.dias_atraso,
            }
            for i in itens
        ],
    }


@router.post("/ld/listas/{lista_id}/congelar", response_model=LDOut)
def congelar_ld(
    lista_id: int,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(exige(Permission.DISTRIBUTE)),
):
    """Congela a LD: grava o estado atual linha a linha.

    A fotografia usa a ACL de **quem congela** — é o conjunto de documentos que
    essa pessoa podia ver no momento, e é isso que fica registrado.
    """
    lista = db.query(ListaDocumentos).filter(ListaDocumentos.id == lista_id).first()
    if not lista:
        raise HTTPException(404, "Lista não encontrada")
    if lista.congelada:
        raise HTTPException(
            400, "Lista já congelada. Emita uma nova versão para refazer a fotografia."
        )

    total = service.congelar(db, lista, perms.user)
    registrar(db, Action.CRIACAO, user=perms.user, entity_type="lista_documentos",
              entity_id=lista.id, project_id=lista.projeto_id,
              metadata={"operacao": "congelamento", "linhas": total})
    return _ld_out(lista, total)


@router.post("/ld/listas/{lista_id}/nova-versao", response_model=LDOut, status_code=201)
def nova_versao(
    lista_id: int,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(exige(Permission.DISTRIBUTE)),
):
    """Reemite a LD como versão seguinte, preservando a anterior.

    A LD que saiu para o cliente precisa continuar existindo como saiu.
    """
    anterior = db.query(ListaDocumentos).filter(ListaDocumentos.id == lista_id).first()
    if not anterior:
        raise HTTPException(404, "Lista não encontrada")

    nova = ListaDocumentos(
        nome=anterior.nome, descricao=anterior.descricao,
        projeto_id=anterior.projeto_id, filtros_json=anterior.filtros_json,
        colunas_json=anterior.colunas_json, versao=anterior.versao + 1,
        origem_id=anterior.id, created_by_id=perms.user.id,
    )
    db.add(nova)
    db.commit()
    db.refresh(nova)
    registrar(db, Action.CRIACAO, user=perms.user, entity_type="lista_documentos",
              entity_id=nova.id, project_id=nova.projeto_id,
              metadata={"versao": nova.versao, "origem": anterior.id})
    return _ld_out(nova, 0)


@router.delete("/ld/listas/{lista_id}", response_model=schemas_legado.OkOut)
def excluir_ld(
    lista_id: int,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(exige(Permission.DISTRIBUTE)),
):
    """Só rascunho pode ser excluído.

    Uma LD congelada é evidência do que foi distribuído; apagá-la desfaria o
    registro de uma emissão que já saiu.
    """
    lista = db.query(ListaDocumentos).filter(ListaDocumentos.id == lista_id).first()
    if not lista:
        raise HTTPException(404, "Lista não encontrada")
    if lista.congelada:
        raise HTTPException(400, "Lista congelada não pode ser excluída")

    nome = lista.nome
    db.delete(lista)
    db.commit()
    registrar(db, Action.EXCLUSAO, user=perms.user, entity_type="lista_documentos",
              entity_id=lista_id, before={"nome": nome})
    return {"ok": True}


# ────────────────────────── pesos de avanço (FASE 22) ──────────────────────────

@router.get("/ld/pesos", response_model=list[PesoOut])
def listar_pesos(
    projeto_id: Optional[int] = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    q = db.query(PesoAvanco)
    if projeto_id is not None:
        q = q.filter(
            (PesoAvanco.projeto_id == projeto_id) | (PesoAvanco.projeto_id.is_(None))
        )
    return q.order_by(PesoAvanco.projeto_id, PesoAvanco.chave).all()


@router.put("/ld/pesos", response_model=PesoOut)
def definir_peso(
    data: PesoIn,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(exige(Permission.MANAGE_METADATA)),
):
    """Peso de uma situação. `projeto_id` nulo define o padrão global."""
    peso = db.query(PesoAvanco).filter(
        PesoAvanco.chave == data.chave,
        PesoAvanco.projeto_id.is_(None) if data.projeto_id is None
        else PesoAvanco.projeto_id == data.projeto_id,
    ).first()
    if peso is None:
        peso = PesoAvanco(chave=data.chave, projeto_id=data.projeto_id)
        db.add(peso)
    peso.peso = data.peso
    db.commit()
    db.refresh(peso)
    registrar(db, Action.EDICAO, user=perms.user, entity_type="peso_avanco",
              entity_id=peso.id, project_id=data.projeto_id,
              after={"chave": peso.chave, "peso": peso.peso})
    return peso


# ────────────────────────── visões salvas (FASE 45) ──────────────────────────

@router.get("/visoes", response_model=list[VisaoOut])
def listar_visoes(
    recurso: str = "documentos",
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """As minhas e as compartilhadas."""
    return (
        db.query(SavedView)
        .filter(
            SavedView.recurso == recurso,
            (SavedView.usuario_id == user.id) | (SavedView.compartilhada.is_(True)),
        )
        .order_by(SavedView.nome)
        .all()
    )


@router.post("/visoes", response_model=VisaoOut, status_code=201)
def salvar_visao(
    data: VisaoIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    visao = db.query(SavedView).filter(
        SavedView.usuario_id == user.id,
        SavedView.recurso == data.recurso,
        SavedView.nome == data.nome,
    ).first()
    if visao is None:
        visao = SavedView(usuario_id=user.id, recurso=data.recurso, nome=data.nome)
        db.add(visao)

    visao.filtros_json = data.filtros_json
    visao.colunas_json = data.colunas_json
    visao.ordenacao = data.ordenacao
    visao.compartilhada = data.compartilhada
    db.commit()
    db.refresh(visao)
    return visao


@router.delete("/visoes/{visao_id}", response_model=schemas_legado.OkOut)
def excluir_visao(
    visao_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    visao = db.query(SavedView).filter(SavedView.id == visao_id).first()
    if not visao:
        raise HTTPException(404, "Visão não encontrada")
    if visao.usuario_id != user.id and not is_admin(user):
        raise HTTPException(403, "Só o dono ou um admin pode excluir a visão")
    db.delete(visao)
    db.commit()
    return {"ok": True}


__all__ = ["router"]
