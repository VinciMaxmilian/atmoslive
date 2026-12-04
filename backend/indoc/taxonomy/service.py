"""Serviço e semente da taxonomia (FASE 5)."""
import logging
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from indoc.taxonomy.constants import TAXONOMIAS_SEMENTE
from indoc.taxonomy.models import Taxonomy, TaxonomyItem

logger = logging.getLogger("indoc.taxonomy")


def garantir_taxonomias(db: Session) -> dict[str, int]:
    """Cria as taxonomias semente que faltarem. Devolve {slug: id}.

    Idempotente e não destrutiva: uma taxonomia já existente não é tocada, nem
    nos itens — se o administrador renomeou "Mecânica" ou acrescentou uma
    disciplina, a escolha dele manda.
    """
    existentes = {t.slug: t for t in db.query(Taxonomy).all()}
    criou = False

    for slug, (nome, descricao, hierarquica, itens) in TAXONOMIAS_SEMENTE.items():
        if slug in existentes:
            continue
        taxonomia = Taxonomy(
            slug=slug, nome=nome, descricao=descricao,
            hierarquica=hierarquica, sistema=True, ativo=True,
        )
        taxonomia.itens = [
            TaxonomyItem(codigo=codigo, nome=item_nome, ordem=i * 10)
            for i, (codigo, item_nome) in enumerate(itens)
        ]
        db.add(taxonomia)
        existentes[slug] = taxonomia
        criou = True

    if criou:
        try:
            db.commit()
        except IntegrityError:
            # Outro worker semeou primeiro.
            db.rollback()
            existentes = {t.slug: t for t in db.query(Taxonomy).all()}
        else:
            logger.info("Taxonomias semente verificadas")

    return {slug: t.id for slug, t in existentes.items()}


def item_por_codigo(db: Session, slug: str, codigo: str) -> Optional[TaxonomyItem]:
    return (
        db.query(TaxonomyItem)
        .join(Taxonomy, Taxonomy.id == TaxonomyItem.taxonomia_id)
        .filter(Taxonomy.slug == slug, TaxonomyItem.codigo == codigo)
        .first()
    )


def itens_de(db: Session, slug: str, apenas_ativos: bool = True) -> list[TaxonomyItem]:
    q = (
        db.query(TaxonomyItem)
        .join(Taxonomy, Taxonomy.id == TaxonomyItem.taxonomia_id)
        .filter(Taxonomy.slug == slug)
    )
    if apenas_ativos:
        q = q.filter(TaxonomyItem.ativo.is_(True))
    return q.order_by(TaxonomyItem.ordem, TaxonomyItem.nome).all()


def validar_item(db: Session, item_id: Optional[int], slug: str) -> Optional[TaxonomyItem]:
    """Confere que o item existe E pertence à taxonomia esperada.

    Sem isto, um cliente poderia gravar o id de uma "Finalidade" no campo
    disciplina do documento — a FK sozinha não impede, porque todos os itens
    moram na mesma tabela.
    """
    if item_id is None:
        return None
    item = (
        db.query(TaxonomyItem)
        .join(Taxonomy, Taxonomy.id == TaxonomyItem.taxonomia_id)
        .filter(TaxonomyItem.id == item_id, Taxonomy.slug == slug)
        .first()
    )
    if item is None:
        raise ValueError(f"item {item_id} não pertence à taxonomia '{slug}'")
    if not item.ativo:
        raise ValueError(f"'{item.nome}' está inativo e não pode ser atribuído")
    return item


def cria_ciclo(db: Session, item_id: int, novo_pai_id: Optional[int]) -> bool:
    """O novo pai é descendente do próprio item? Isso quebraria a árvore."""
    if novo_pai_id is None:
        return False
    if novo_pai_id == item_id:
        return True
    atual = db.query(TaxonomyItem).filter(TaxonomyItem.id == novo_pai_id).first()
    for _ in range(20):
        if atual is None:
            return False
        if atual.id == item_id:
            return True
        atual = atual.pai
    # Profundidade absurda: tratar como ciclo em vez de aceitar.
    return True


__all__ = [
    "garantir_taxonomias",
    "item_por_codigo",
    "itens_de",
    "validar_item",
    "cria_ciclo",
]
