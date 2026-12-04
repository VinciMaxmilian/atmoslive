"""API de pacotes documentais / databooks (FASE 52).

| operação | exige |
|---|---|
| listar / ver pacote | `read` no projeto do pacote (cada item só aparece se legível) |
| criar / editar / itens / emitir / duplicar / excluir | `distribute` no projeto — como a GRD |
| incluir documento | além disso, `read` no documento |
| gerar o ZIP | `distribute` no projeto e `download` em TODOS os documentos do pacote |
| baixar uma geração | `read` no projeto e `download` em cada documento que entrou nela |

O pacote do tipo `handover` nasce emitido pelo fechamento (FASE 53) e não é
criado nem excluído por aqui.
"""
import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.auth.deps import get_session_id
from indoc.documents import ciclo
from indoc.engineering import pacotes as svc
from indoc.engineering.comum import doc_ou_404, projeto_ou_404
from indoc.engineering.models import (
    AssetTag,
    DocumentPackage,
    DocumentPackageItem,
    PacoteGeracao,
    StatusGeracao,
    StatusPacote,
    TipoPacote,
)
from indoc.permissions.constants import Permission
from indoc.permissions.deps import get_permissions
from indoc.permissions.service import PermissionService, filtrar_por_projetos
from indoc.permissions.service import documento as rec_documento
from indoc.permissions.service import projeto as rec_projeto

logger = logging.getLogger("indoc.engineering.pacotes")

router = APIRouter(prefix="/engenharia", tags=["engenharia: pacotes"])

TIPOS_MANUAIS = (TipoPacote.DATABOOK.value, TipoPacote.OUTRO.value)


class PacoteIn(BaseModel):
    projeto_id: int
    nome: str = Field(min_length=1, max_length=300)
    codigo: Optional[str] = Field(default=None, max_length=60)
    descricao: Optional[str] = Field(default=None, max_length=5000)
    tipo: str = TipoPacote.DATABOOK.value
    ativo_id: Optional[int] = None


class PacoteUpdate(BaseModel):
    nome: Optional[str] = Field(default=None, min_length=1, max_length=300)
    codigo: Optional[str] = Field(default=None, max_length=60)
    descricao: Optional[str] = Field(default=None, max_length=5000)


class ItemIn(BaseModel):
    documento_id: int
    secao: Optional[str] = Field(default=None, max_length=100)
    revisao_id: Optional[int] = None
    observacao: Optional[str] = Field(default=None, max_length=2000)


class ItemUpdate(BaseModel):
    secao: Optional[str] = Field(default=None, min_length=1, max_length=100)
    ordem: Optional[int] = Field(default=None, ge=0)
    observacao: Optional[str] = Field(default=None, max_length=2000)


class DoAtivoIn(BaseModel):
    ativo_id: Optional[int] = None      # nulo = o ativo do próprio pacote


class GeracaoOut(BaseModel):
    id: int
    status: str
    solicitado_por: Optional[str] = None
    solicitado_em: datetime
    concluido_em: Optional[datetime] = None
    nome_arquivo: Optional[str] = None
    tamanho_bytes: Optional[int] = None
    checksum_sha256: Optional[str] = None
    total_arquivos: Optional[int] = None
    omitidos: list[dict] = []
    erro: Optional[str] = None


# ────────────────────────── auxiliares ──────────────────────────

def _pacote_ou_404(db: Session, pacote_id: int, perms: PermissionService,
                   permissao: Permission = Permission.READ) -> DocumentPackage:
    p = db.query(DocumentPackage).filter(DocumentPackage.id == pacote_id).first()
    # Sem leitura no projeto, o pacote "não existe" para o usuário.
    if p is None or not perms.pode(Permission.READ, rec_projeto(p.projeto_id)):
        raise HTTPException(404, "Pacote não encontrado")
    if permissao != Permission.READ:
        perms.exigir(permissao, rec_projeto(p.projeto_id))
    return p


def _recusa(e: Exception) -> HTTPException:
    return HTTPException(400, str(e))


def _omitidos_visiveis(manifesto: dict, perms: PermissionService) -> list[dict]:
    """Omitidos que o usuário pode ver. A ACL do documento pode ser mais
    estreita que a do projeto: ler o pacote não dá direito ao código e ao
    título de um documento restrito que ficou de fora. Os demais viram uma
    linha só, com a contagem."""
    omitidos = manifesto.get("omitidos", [])
    legiveis = perms.legiveis({o["documento_id"] for o in omitidos if o.get("documento_id")})
    visiveis = [o for o in omitidos if o.get("documento_id") in legiveis]
    ocultos = len(omitidos) - len(visiveis)
    if ocultos:
        visiveis.append({"documento_id": None, "codigo": None,
                         "motivo": f"{ocultos} item(ns) sem acesso omitido(s)"})
    return visiveis


def _geracao_out(g: PacoteGeracao, perms: PermissionService) -> dict:
    manifesto = g.manifesto or {}
    return {
        "id": g.id, "status": g.status,
        "solicitado_por": g.solicitado_por.username if g.solicitado_por else None,
        "solicitado_em": g.solicitado_em, "concluido_em": g.concluido_em,
        "nome_arquivo": g.nome_arquivo, "tamanho_bytes": g.tamanho_bytes,
        "checksum_sha256": g.checksum_sha256,
        "total_arquivos": len(manifesto.get("arquivos", [])) if g.manifesto else None,
        "omitidos": _omitidos_visiveis(manifesto, perms),
        "erro": g.erro,
    }


def _resumo(p: DocumentPackage, total_itens: Optional[int] = None) -> dict:
    return {
        "id": p.id, "projeto_id": p.projeto_id, "projeto": p.projeto.nome if p.projeto else None,
        "codigo": p.codigo, "nome": p.nome, "descricao": p.descricao, "tipo": p.tipo,
        "ativo_id": p.ativo_id, "ativo": p.ativo.tag if p.ativo else None,
        "status": p.status, "criado_em": p.criado_em,
        "criado_por": p.criado_por.username if p.criado_por else None,
        "emitido_em": p.emitido_em, "total_itens": total_itens,
    }


def _detalhe(db: Session, p: DocumentPackage, perms: PermissionService) -> dict:
    ids = svc.documento_ids(p)
    legiveis = perms.legiveis(ids)
    itens, ocultos = [], 0
    for item in sorted(p.itens, key=lambda i: i.ordem):
        doc = item.documento
        if doc is None or item.documento_id not in legiveis:
            # Na lixeira ou sem acesso: conta, mas não nomeia.
            ocultos += 1
            continue
        rev = svc.revisao_do_item(db, item)
        itens.append({
            "id": item.id, "documento_id": doc.id, "codigo": doc.codigo, "titulo": doc.nome,
            "status_documental": doc.status_documental, "secao": item.secao,
            "ordem": item.ordem, "observacao": item.observacao,
            "revisao_id": item.revisao_id, "revisao": rev.rotulo if rev else None,
            "revisao_status": rev.status if rev else None,
            "revisao_fixada": item.revisao_id is not None,
        })
    rascunho = p.status == StatusPacote.RASCUNHO.value
    pode_distribuir = perms.pode(Permission.DISTRIBUTE, rec_projeto(p.projeto_id))
    return {
        **_resumo(p, len(p.itens)),
        "itens": itens, "itens_ocultos": ocultos,
        "geracoes": [_geracao_out(g, perms) for g in reversed(p.geracoes)],
        "pode_editar": rascunho and pode_distribuir and p.tipo != TipoPacote.HANDOVER.value,
        "pode_gerar": pode_distribuir and bool(p.itens)
        and len(perms.legiveis(ids, Permission.DOWNLOAD)) == len(ids),
    }


def _auditar(db, perms, p: DocumentPackage, acao: Action, **extra) -> None:
    registrar(db, acao, user=perms.user, entity_type="pacote_documental", entity_id=p.id,
              project_id=p.projeto_id, **extra)


# ────────────────────────── pacote ──────────────────────────

@router.get("/pacotes")
def listar(projeto_id: Optional[int] = None, tipo: Optional[str] = None,
           status: Optional[str] = None, ativo_id: Optional[int] = None,
           q: Optional[str] = None, db: Session = Depends(get_db),
           perms: PermissionService = Depends(get_permissions)):
    consulta = filtrar_por_projetos(db.query(DocumentPackage), DocumentPackage.projeto_id, perms)
    if projeto_id:
        consulta = consulta.filter(DocumentPackage.projeto_id == projeto_id)
    if tipo:
        consulta = consulta.filter(DocumentPackage.tipo == tipo)
    if status:
        consulta = consulta.filter(DocumentPackage.status == status)
    if ativo_id:
        consulta = consulta.filter(DocumentPackage.ativo_id == ativo_id)
    if q:
        termo = f"%{q.strip()}%"
        consulta = consulta.filter(DocumentPackage.nome.ilike(termo)
                                   | DocumentPackage.codigo.ilike(termo))
    lista = consulta.order_by(DocumentPackage.criado_em.desc(), DocumentPackage.id.desc()) \
        .limit(500).all()
    totais = dict(db.query(DocumentPackageItem.pacote_id, func.count(DocumentPackageItem.id))
                  .filter(DocumentPackageItem.pacote_id.in_([p.id for p in lista]))
                  .group_by(DocumentPackageItem.pacote_id).all()) if lista else {}
    return [_resumo(p, totais.get(p.id, 0)) for p in lista]


@router.post("/pacotes", status_code=201)
def criar(data: PacoteIn, db: Session = Depends(get_db),
          perms: PermissionService = Depends(get_permissions)):
    perms.exigir(Permission.DISTRIBUTE, rec_projeto(data.projeto_id))
    projeto_ou_404(db, data.projeto_id)
    if data.tipo not in TIPOS_MANUAIS:
        raise HTTPException(400, f"Tipo inválido. Use um de {list(TIPOS_MANUAIS)} — o pacote de "
                                 "handover nasce do fechamento do projeto")
    if data.ativo_id is not None:
        ativo = db.query(AssetTag).filter(AssetTag.id == data.ativo_id).first()
        if ativo is None or ativo.projeto_id != data.projeto_id:
            raise HTTPException(400, "O ativo precisa existir e ser do mesmo projeto do pacote")
    p = DocumentPackage(
        projeto_id=data.projeto_id, nome=data.nome.strip(),
        codigo=(data.codigo or "").strip() or None,
        descricao=(data.descricao or "").strip() or None, tipo=data.tipo,
        ativo_id=data.ativo_id, status=StatusPacote.RASCUNHO.value, criado_por_id=perms.user.id,
    )
    db.add(p)
    db.commit()
    db.refresh(p)
    _auditar(db, perms, p, Action.CRIACAO,
             after={"nome": p.nome, "codigo": p.codigo, "tipo": p.tipo, "ativo_id": p.ativo_id})
    return _detalhe(db, p, perms)


@router.get("/pacotes/{pacote_id}")
def detalhe(pacote_id: int, db: Session = Depends(get_db),
            perms: PermissionService = Depends(get_permissions)):
    return _detalhe(db, _pacote_ou_404(db, pacote_id, perms), perms)


@router.put("/pacotes/{pacote_id}")
def atualizar(pacote_id: int, data: PacoteUpdate, db: Session = Depends(get_db),
              perms: PermissionService = Depends(get_permissions)):
    p = _pacote_ou_404(db, pacote_id, perms, Permission.DISTRIBUTE)
    try:
        svc.exigir_rascunho(p)
    except svc.PacoteInvalido as e:
        raise _recusa(e) from None
    informados = {k: (v.strip() if isinstance(v, str) else v) or None
                  for k, v in data.model_dump(exclude_unset=True).items()}
    if "nome" in informados and not informados["nome"]:
        raise HTTPException(400, "Informe o nome do pacote")
    antes = {k: getattr(p, k) for k in informados}
    for k, v in informados.items():
        setattr(p, k, v)
    db.commit()
    _auditar(db, perms, p, Action.EDICAO, before=antes, after=informados)
    return _detalhe(db, p, perms)


@router.delete("/pacotes/{pacote_id}")
def excluir(pacote_id: int, db: Session = Depends(get_db),
            perms: PermissionService = Depends(get_permissions)):
    """Só rascunho. Emitido é registro do que foi entregue e não sai."""
    from indoc import storage

    p = _pacote_ou_404(db, pacote_id, perms, Permission.DISTRIBUTE)
    if p.status != StatusPacote.RASCUNHO.value or p.tipo == TipoPacote.HANDOVER.value:
        raise HTTPException(400, "Só um pacote em rascunho pode ser excluído")
    chaves = [g.chave for g in p.geracoes if g.chave]
    antes = {"nome": p.nome, "codigo": p.codigo, "itens": len(p.itens)}
    db.delete(p)
    db.commit()
    # Depois do commit: ZIP órfão no storage é só espaço; linha apontando para
    # ZIP apagado seria um download quebrado.
    for chave in chaves:
        try:
            storage.obter().remover(chave)
        except Exception:
            logger.warning("Não foi possível remover o ZIP %s do armazenamento", chave)
    registrar(db, Action.EXCLUSAO, user=perms.user, entity_type="pacote_documental",
              entity_id=pacote_id, before=antes)
    return {"ok": True}


# ────────────────────────── itens ──────────────────────────

@router.post("/pacotes/{pacote_id}/itens", status_code=201)
def adicionar_item(pacote_id: int, data: ItemIn, db: Session = Depends(get_db),
                   perms: PermissionService = Depends(get_permissions)):
    p = _pacote_ou_404(db, pacote_id, perms, Permission.DISTRIBUTE)
    # Ilegível responde como inexistente: 403 confirmaria que o documento existe.
    if not perms.pode(Permission.READ, rec_documento(data.documento_id)):
        raise HTTPException(404, "Documento não encontrado")
    doc = doc_ou_404(db, data.documento_id)
    try:
        item = svc.adicionar_item(db, p, doc, data.secao, data.revisao_id, data.observacao)
    except (svc.PacoteInvalido, ciclo.MudancaRecusada) as e:
        db.rollback()
        raise _recusa(e) from None
    db.commit()
    _auditar(db, perms, p, Action.EDICAO, document_id=doc.id,
             after={"documento_id": doc.id, "codigo": doc.codigo, "secao": item.secao,
                    "revisao_id": item.revisao_id},
             metadata={"operacao": "incluir_item"})
    return _detalhe(db, p, perms)


@router.post("/pacotes/{pacote_id}/itens/do-ativo")
def adicionar_do_ativo(pacote_id: int, data: DoAtivoIn, db: Session = Depends(get_db),
                       perms: PermissionService = Depends(get_permissions)):
    """Inclui os documentos vinculados ao ativo, uma seção por papel."""
    from indoc.engineering.models import DocumentoAtivo

    p = _pacote_ou_404(db, pacote_id, perms, Permission.DISTRIBUTE)
    ativo_id = data.ativo_id or p.ativo_id
    if not ativo_id:
        raise HTTPException(400, "Informe o ativo (o pacote não está ligado a nenhum)")
    ativo = db.query(AssetTag).filter(AssetTag.id == ativo_id).first()
    if ativo is None or not perms.pode(Permission.READ, rec_projeto(ativo.projeto_id)):
        raise HTTPException(404, "Ativo não encontrado")
    ids = {d for (d,) in db.query(DocumentoAtivo.documento_id)
           .filter(DocumentoAtivo.ativo_id == ativo.id).all()}
    try:
        resultado = svc.adicionar_do_ativo(db, p, ativo.id, perms.legiveis(ids))
    except svc.PacoteInvalido as e:
        db.rollback()
        raise _recusa(e) from None
    db.commit()
    if resultado["adicionados"]:
        _auditar(db, perms, p, Action.EDICAO,
                 after={"ativo": ativo.tag,
                        "documentos": [a["documento_id"] for a in resultado["adicionados"]]},
                 metadata={"operacao": "incluir_do_ativo"})
    return {**resultado, "pacote": _detalhe(db, p, perms)}


def _item_ou_404(p: DocumentPackage, item_id: int) -> DocumentPackageItem:
    item = next((i for i in p.itens if i.id == item_id), None)
    if item is None:
        raise HTTPException(404, "Item não encontrado neste pacote")
    return item


@router.put("/pacotes/{pacote_id}/itens/{item_id}")
def atualizar_item(pacote_id: int, item_id: int, data: ItemUpdate,
                   db: Session = Depends(get_db),
                   perms: PermissionService = Depends(get_permissions)):
    p = _pacote_ou_404(db, pacote_id, perms, Permission.DISTRIBUTE)
    item = _item_ou_404(p, item_id)
    try:
        svc.exigir_rascunho(p)
    except svc.PacoteInvalido as e:
        raise _recusa(e) from None
    informados = data.model_dump(exclude_unset=True)
    if "secao" in informados:
        informados["secao"] = (informados["secao"] or "").strip() or "Documentos"
    antes = {k: getattr(item, k) for k in informados}
    for k, v in informados.items():
        setattr(item, k, v)
    db.commit()
    _auditar(db, perms, p, Action.EDICAO, document_id=item.documento_id, before=antes,
             after=informados, metadata={"operacao": "alterar_item"})
    return _detalhe(db, p, perms)


@router.delete("/pacotes/{pacote_id}/itens/{item_id}")
def remover_item(pacote_id: int, item_id: int, db: Session = Depends(get_db),
                 perms: PermissionService = Depends(get_permissions)):
    p = _pacote_ou_404(db, pacote_id, perms, Permission.DISTRIBUTE)
    item = _item_ou_404(p, item_id)
    doc_id = item.documento_id
    try:
        svc.remover_item(db, p, item)
    except svc.PacoteInvalido as e:
        raise _recusa(e) from None
    db.commit()
    _auditar(db, perms, p, Action.EDICAO, document_id=doc_id,
             before={"documento_id": doc_id}, metadata={"operacao": "remover_item"})
    return _detalhe(db, p, perms)


# ────────────────────────── emissão ──────────────────────────

@router.post("/pacotes/{pacote_id}/emitir")
def emitir(pacote_id: int, db: Session = Depends(get_db),
           perms: PermissionService = Depends(get_permissions)):
    """Fixa a revisão de cada item. Daí em diante a lista está congelada."""
    p = _pacote_ou_404(db, pacote_id, perms, Permission.DISTRIBUTE)
    try:
        svc.emitir(db, p, perms.user)
    except svc.PacoteInvalido as e:
        db.rollback()
        raise _recusa(e) from None
    db.commit()
    _auditar(db, perms, p, Action.EDICAO, before={"status": StatusPacote.RASCUNHO.value},
             after={"status": p.status,
                    "revisoes": {i.documento_id: i.revisao_id for i in p.itens}},
             metadata={"operacao": "emitir"})
    return _detalhe(db, p, perms)


@router.post("/pacotes/{pacote_id}/duplicar", status_code=201)
def duplicar(pacote_id: int, db: Session = Depends(get_db),
             perms: PermissionService = Depends(get_permissions)):
    """Novo rascunho com os mesmos documentos, na revisão atual de cada um."""
    p = _pacote_ou_404(db, pacote_id, perms, Permission.DISTRIBUTE)
    novo = svc.duplicar(db, p, perms.user)
    if p.tipo == TipoPacote.HANDOVER.value:
        # A cópia de uma entrega é um pacote comum: o handover tem um só.
        novo.tipo = TipoPacote.OUTRO.value
    db.commit()
    db.refresh(novo)
    _auditar(db, perms, novo, Action.CRIACAO, after={"nome": novo.nome, "origem_id": p.id},
             metadata={"operacao": "duplicar"})
    return _detalhe(db, novo, perms)


# ────────────────────────── geração e download ──────────────────────────

def exigir_download_de_todos(perms: PermissionService, ids: set[int]) -> None:
    """O ZIP é um download em lote: não pode levar o que o usuário não
    baixaria um a um. A mensagem dá a contagem, não os códigos."""
    faltam = len(ids) - len(perms.legiveis(ids, Permission.DOWNLOAD))
    if faltam:
        raise HTTPException(403, f"Sem permissão de download em {faltam} documento(s) do pacote")


def solicitar_geracao(db: Session, p: DocumentPackage, perms: PermissionService,
                      background: Optional[BackgroundTasks]) -> PacoteGeracao:
    """Registra, audita e enfileira. Usado também pelo handover."""
    try:
        g = svc.solicitar(db, p, perms.user)
    except svc.PacoteInvalido as e:
        db.rollback()
        raise _recusa(e) from None
    db.commit()
    registrar(db, Action.EXPORTACAO, user=perms.user, entity_type="pacote_documental",
              entity_id=p.id, project_id=p.projeto_id,
              after={"geracao_id": g.id, "documentos": sorted(svc.documento_ids(p))},
              metadata={"operacao": "gerar_pacote"})
    # Depois do commit: o worker precisa encontrar a linha pendente.
    svc.enfileirar(g.id, background)
    db.expire_all()
    return db.query(PacoteGeracao).filter(PacoteGeracao.id == g.id).first()


@router.post("/pacotes/{pacote_id}/gerar", status_code=202)
def gerar(pacote_id: int, background: BackgroundTasks, db: Session = Depends(get_db),
          perms: PermissionService = Depends(get_permissions)):
    """Enfileira a montagem do ZIP (fila `report`). Acompanhe pela geração."""
    p = _pacote_ou_404(db, pacote_id, perms, Permission.DISTRIBUTE)
    exigir_download_de_todos(perms, svc.documento_ids(p))
    return _geracao_out(solicitar_geracao(db, p, perms, background), perms)


def _geracao_ou_404(db: Session, p: DocumentPackage, geracao_id: int) -> PacoteGeracao:
    g = db.query(PacoteGeracao).filter(PacoteGeracao.id == geracao_id,
                                       PacoteGeracao.pacote_id == p.id).first()
    if g is None:
        raise HTTPException(404, "Geração não encontrada")
    return g


@router.get("/pacotes/{pacote_id}/geracoes/{geracao_id}", response_model=GeracaoOut)
def geracao(pacote_id: int, geracao_id: int, db: Session = Depends(get_db),
            perms: PermissionService = Depends(get_permissions)):
    p = _pacote_ou_404(db, pacote_id, perms)
    return _geracao_out(_geracao_ou_404(db, p, geracao_id), perms)


@router.get("/pacotes/{pacote_id}/geracoes/{geracao_id}/download")
def baixar(pacote_id: int, geracao_id: int, request: Request, db: Session = Depends(get_db),
           perms: PermissionService = Depends(get_permissions)):
    """O ZIP pronto. A permissão é conferida AGORA, documento a documento —
    não herdada de quem gerou: quem perdeu acesso a um item não leva o lote."""
    from indoc import storage

    p = _pacote_ou_404(db, pacote_id, perms)
    g = _geracao_ou_404(db, p, geracao_id)
    if g.status != StatusGeracao.CONCLUIDO.value or not g.chave:
        raise HTTPException(409, "Esta geração não está concluída")
    ids = set(g.documento_ids or [])
    # Documento que foi para a lixeira depois da geração também barra: a
    # lixeira nega tudo, e o ZIP o contém.
    exigir_download_de_todos(perms, ids)
    # O manifesto dentro do ZIP nomeia também os omitidos (antivírus, arquivo
    # ausente) — código e título. Quem não lê um deles não leva o manifesto.
    nomeados = {o["documento_id"] for o in (g.manifesto or {}).get("omitidos", [])
                if o.get("documento_id") and o.get("codigo")} - ids
    if len(perms.legiveis(nomeados)) != len(nomeados):
        raise HTTPException(403, "O manifesto desta geração cita documento(s) sem acesso")
    acervo = storage.obter()
    if not acervo.existe(g.chave):
        raise HTTPException(404, "O arquivo desta geração não está mais no armazenamento")
    sessao = get_session_id(request)
    for doc_id in sorted(ids):
        registrar(db, Action.DOWNLOAD, user=perms.user, session_id=sessao,
                  entity_type="pacote_documental", entity_id=p.id, project_id=p.projeto_id,
                  document_id=doc_id, metadata={"via": "pacote", "geracao_id": g.id},
                  commit=False)
    db.commit()
    return acervo.resposta(g.chave, g.nome_arquivo or "pacote.zip", "application/zip",
                           headers={"X-Content-Type-Options": "nosniff",
                                    "X-Checksum-SHA256": g.checksum_sha256 or ""})


__all__ = ["exigir_download_de_todos", "router", "solicitar_geracao"]
