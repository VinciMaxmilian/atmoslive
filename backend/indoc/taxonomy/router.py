"""API da taxonomia (FASE 5).

Leitura: qualquer autenticado — a taxonomia alimenta os selects de quem
cadastra documento.

Escrita: `manage_metadata`. É configuração de classificação documental, o mesmo
nível de tipos de documento e campos de formulário.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

import schemas as schemas_legado
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.auth.deps import get_current_user
from indoc.core import cache
from indoc.permissions.constants import Permission
from indoc.permissions.deps import exige
from indoc.permissions.service import PermissionService
from indoc.taxonomy import schemas as sch
from indoc.taxonomy.models import Taxonomy, TaxonomyItem
from indoc.taxonomy.service import cria_ciclo

router = APIRouter(prefix="/taxonomias", tags=["taxonomias"])

# FASE 63: leitura é igual para todo autenticado — catálogo puro, sem ACL —
# e é pedida em toda tela com select de disciplina/tipo. Qualquer commit que
# mexa em taxonomia ou item invalida (ver `cache.invalidar_ao_alterar`).
CACHE = "taxonomia"
cache.invalidar_ao_alterar(CACHE, Taxonomy, TaxonomyItem)


def _taxonomia_ou_404(db: Session, ident: str | int) -> Taxonomy:
    """Aceita id numérico ou slug — a UI usa slug, que é estável."""
    q = db.query(Taxonomy)
    t = (
        q.filter(Taxonomy.id == int(ident)).first()
        if str(ident).isdigit()
        else q.filter(Taxonomy.slug == str(ident)).first()
    )
    if not t:
        raise HTTPException(404, "Taxonomia não encontrada")
    return t


def _item_out(item: TaxonomyItem) -> dict:
    return {
        "id": item.id, "taxonomia_id": item.taxonomia_id, "parent_id": item.parent_id,
        "codigo": item.codigo, "nome": item.nome, "descricao": item.descricao,
        "ordem": item.ordem, "ativo": item.ativo, "caminho": item.caminho,
    }


# ────────────────────────── taxonomias ──────────────────────────

@router.get("", response_model=list[sch.TaxonomyOut])
def listar(incluir_inativas: bool = False, db: Session = Depends(get_db),
           _=Depends(get_current_user)):
    return cache.obter(CACHE, f"lista:{incluir_inativas}",
                       lambda: _listar(db, incluir_inativas))


def _listar(db: Session, incluir_inativas: bool) -> list[dict]:
    contagem = dict(
        db.query(TaxonomyItem.taxonomia_id, func.count(TaxonomyItem.id))
        .filter(TaxonomyItem.ativo.is_(True))
        .group_by(TaxonomyItem.taxonomia_id).all()
    )
    q = db.query(Taxonomy)
    if not incluir_inativas:
        q = q.filter(Taxonomy.ativo.is_(True))
    return [
        {"id": t.id, "slug": t.slug, "nome": t.nome, "descricao": t.descricao,
         "hierarquica": t.hierarquica, "sistema": t.sistema, "ativo": t.ativo,
         "total_itens": contagem.get(t.id, 0)}
        for t in q.order_by(Taxonomy.nome).all()
    ]


@router.post("", response_model=sch.TaxonomyOut, status_code=201)
def criar(data: sch.TaxonomyCreate, db: Session = Depends(get_db),
          perms: PermissionService = Depends(exige(Permission.MANAGE_METADATA))):
    if db.query(Taxonomy).filter(Taxonomy.slug == data.slug).first():
        raise HTTPException(400, f"Já existe uma taxonomia com a slug '{data.slug}'")
    t = Taxonomy(slug=data.slug, nome=data.nome, descricao=data.descricao,
                 hierarquica=data.hierarquica, sistema=False)
    db.add(t)
    db.commit()
    db.refresh(t)
    registrar(db, Action.CRIACAO, user=perms.user, entity_type="taxonomia",
              entity_id=t.id, after={"slug": t.slug, "nome": t.nome})
    return {"id": t.id, "slug": t.slug, "nome": t.nome, "descricao": t.descricao,
            "hierarquica": t.hierarquica, "sistema": t.sistema, "ativo": t.ativo,
            "total_itens": 0}


@router.put("/{ident}", response_model=sch.TaxonomyOut)
def atualizar(ident: str, data: sch.TaxonomyUpdate, db: Session = Depends(get_db),
              perms: PermissionService = Depends(exige(Permission.MANAGE_METADATA))):
    t = _taxonomia_ou_404(db, ident)
    antes = {"nome": t.nome, "descricao": t.descricao, "ativo": t.ativo}

    if data.nome is not None:
        t.nome = data.nome
    if data.descricao is not None:
        t.descricao = data.descricao
    if data.ativo is not None:
        if t.sistema and not data.ativo:
            raise HTTPException(400, "Taxonomia de sistema não pode ser desativada")
        t.ativo = data.ativo
    db.commit()
    db.refresh(t)

    registrar(db, Action.EDICAO, user=perms.user, entity_type="taxonomia",
              entity_id=t.id, before=antes,
              after={"nome": t.nome, "descricao": t.descricao, "ativo": t.ativo})
    total = db.query(func.count(TaxonomyItem.id)).filter(
        TaxonomyItem.taxonomia_id == t.id, TaxonomyItem.ativo.is_(True)
    ).scalar()
    return {"id": t.id, "slug": t.slug, "nome": t.nome, "descricao": t.descricao,
            "hierarquica": t.hierarquica, "sistema": t.sistema, "ativo": t.ativo,
            "total_itens": total}


@router.delete("/{ident}", response_model=schemas_legado.OkOut)
def deletar(ident: str, db: Session = Depends(get_db),
            perms: PermissionService = Depends(exige(Permission.MANAGE_METADATA))):
    t = _taxonomia_ou_404(db, ident)
    if t.sistema:
        raise HTTPException(
            400, "Taxonomia de sistema não pode ser excluída — desative os itens"
        )
    nome = t.nome
    db.delete(t)
    db.commit()
    registrar(db, Action.EXCLUSAO, user=perms.user, entity_type="taxonomia",
              entity_id=t.id, before={"slug": ident, "nome": nome})
    return {"ok": True}


# ────────────────────────── itens ──────────────────────────

@router.get("/{ident}/itens", response_model=list[sch.ItemOut])
def listar_itens(ident: str, incluir_inativos: bool = False,
                 db: Session = Depends(get_db), _=Depends(get_current_user)):
    def produzir():
        t = _taxonomia_ou_404(db, ident)
        q = db.query(TaxonomyItem).filter(TaxonomyItem.taxonomia_id == t.id)
        if not incluir_inativos:
            q = q.filter(TaxonomyItem.ativo.is_(True))
        return [_item_out(i) for i in q.order_by(TaxonomyItem.ordem, TaxonomyItem.nome)]

    return cache.obter(CACHE, f"itens:{ident}:{incluir_inativos}", produzir)


@router.post("/{ident}/itens", response_model=sch.ItemOut, status_code=201)
def criar_item(ident: str, data: sch.ItemCreate, db: Session = Depends(get_db),
               perms: PermissionService = Depends(exige(Permission.MANAGE_METADATA))):
    t = _taxonomia_ou_404(db, ident)

    if db.query(TaxonomyItem).filter(
        TaxonomyItem.taxonomia_id == t.id, TaxonomyItem.codigo == data.codigo
    ).first():
        raise HTTPException(400, f"Já existe um item com o código '{data.codigo}'")

    if data.parent_id is not None:
        if not t.hierarquica:
            raise HTTPException(400, f"A taxonomia '{t.nome}' não é hierárquica")
        pai = db.query(TaxonomyItem).filter(TaxonomyItem.id == data.parent_id).first()
        if not pai or pai.taxonomia_id != t.id:
            raise HTTPException(400, "Item pai não pertence a esta taxonomia")

    item = TaxonomyItem(
        taxonomia_id=t.id, codigo=data.codigo, nome=data.nome,
        descricao=data.descricao, parent_id=data.parent_id, ordem=data.ordem,
    )
    db.add(item)
    db.commit()
    db.refresh(item)

    registrar(db, Action.CRIACAO, user=perms.user, entity_type="taxonomia_item",
              entity_id=item.id,
              after={"taxonomia": t.slug, "codigo": item.codigo, "nome": item.nome})
    return _item_out(item)


@router.put("/itens/{item_id}", response_model=sch.ItemOut)
def atualizar_item(item_id: int, data: sch.ItemUpdate, db: Session = Depends(get_db),
                   perms: PermissionService = Depends(exige(Permission.MANAGE_METADATA))):
    item = db.query(TaxonomyItem).filter(TaxonomyItem.id == item_id).first()
    if not item:
        raise HTTPException(404, "Item não encontrado")

    antes = {"nome": item.nome, "parent_id": item.parent_id,
             "ordem": item.ordem, "ativo": item.ativo}

    if data.parent_id is not None or "parent_id" in data.model_fields_set:
        if data.parent_id is not None:
            pai = db.query(TaxonomyItem).filter(TaxonomyItem.id == data.parent_id).first()
            if not pai or pai.taxonomia_id != item.taxonomia_id:
                raise HTTPException(400, "Item pai não pertence a esta taxonomia")
            if cria_ciclo(db, item.id, data.parent_id):
                raise HTTPException(400, "Essa mudança criaria um ciclo na árvore")
        item.parent_id = data.parent_id

    if data.nome is not None:
        item.nome = data.nome
    if data.descricao is not None:
        item.descricao = data.descricao
    if data.ordem is not None:
        item.ordem = data.ordem
    if data.ativo is not None:
        item.ativo = data.ativo
    db.commit()
    db.refresh(item)

    registrar(db, Action.EDICAO, user=perms.user, entity_type="taxonomia_item",
              entity_id=item.id, before=antes,
              after={"nome": item.nome, "parent_id": item.parent_id,
                     "ordem": item.ordem, "ativo": item.ativo})
    return _item_out(item)


@router.delete("/itens/{item_id}", response_model=schemas_legado.OkOut)
def deletar_item(item_id: int, db: Session = Depends(get_db),
                 perms: PermissionService = Depends(exige(Permission.MANAGE_METADATA))):
    """Exclui só o que ninguém usa. Item em uso deve ser DESATIVADO.

    Um documento antigo precisa continuar mostrando a disciplina que tinha; se
    o item sumisse, o histórico ficaria apontando para o nada.
    """
    item = db.query(TaxonomyItem).filter(TaxonomyItem.id == item_id).first()
    if not item:
        raise HTTPException(404, "Item não encontrado")

    if item.filhos:
        raise HTTPException(400, "Item possui filhos — remova ou mova antes")

    em_uso = _uso_do_item(db, item_id)
    if em_uso:
        raise HTTPException(
            400,
            f"Item em uso por {em_uso} documento(s). Desative-o em vez de excluir.",
        )

    antes = {"codigo": item.codigo, "nome": item.nome}
    db.delete(item)
    db.commit()
    registrar(db, Action.EXCLUSAO, user=perms.user, entity_type="taxonomia_item",
              entity_id=item_id, before=antes)
    return {"ok": True}


def _uso_do_item(db: Session, item_id: int) -> int:
    from indoc.documents.models import Documento

    return db.query(func.count(Documento.id)).filter(
        (Documento.disciplina_id == item_id)
        | (Documento.tipo_documental_id == item_id)
        | (Documento.categoria_id == item_id)
    ).scalar() or 0


@router.get("/{ident}/arvore", response_model=list[dict])
def arvore(ident: str, db: Session = Depends(get_db), _=Depends(get_current_user)):
    """Itens aninhados, para a UI desenhar a árvore sem montar N requisições."""
    return cache.obter(CACHE, f"arvore:{ident}", lambda: _arvore(db, ident))


def _arvore(db: Session, ident: str) -> list[dict]:
    t = _taxonomia_ou_404(db, ident)
    itens = db.query(TaxonomyItem).filter(
        TaxonomyItem.taxonomia_id == t.id
    ).order_by(TaxonomyItem.ordem, TaxonomyItem.nome).all()

    por_pai: dict[int | None, list] = {}
    for item in itens:
        por_pai.setdefault(item.parent_id, []).append(item)

    def montar(parent_id):
        return [
            {**_item_out(i), "filhos": montar(i.id)}
            for i in por_pai.get(parent_id, [])
        ]

    return montar(None)
