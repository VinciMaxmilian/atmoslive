"""Criação e transição de revisões (FASE 7).

Um único lugar cria revisão. O upload, o reenvio e a transição de workflow
passam todos por aqui — senão cada caminho inventaria a sua própria regra de
numeração, que é justamente o que um EDMS não pode ter.
"""
import logging
from typing import Optional

from sqlalchemy.orm import Session

from indoc.core.time import utcnow
from indoc.documents.models import Documento
from indoc.documents.revisao import (
    ESQUEMA_PADRAO,
    ESQUEMAS,
    STATUS_EMITIDA,
    STATUS_OBSOLETA,
    Revisao,
    rotulo_para,
)
from indoc.hierarchy.models import Projeto

logger = logging.getLogger("indoc.revisoes")


def esquema_do_projeto(db: Session, projeto_id: int) -> str:
    projeto = db.query(Projeto.esquema_revisao).filter(Projeto.id == projeto_id).first()
    esquema = projeto.esquema_revisao if projeto else None
    # Um esquema desconhecido gravado à mão não pode quebrar a numeração.
    return esquema if esquema in ESQUEMAS else ESQUEMA_PADRAO


def obter_ou_criar(
    db: Session,
    doc: Documento,
    indice: int,
    *,
    criada_por_id: Optional[int] = None,
    motivo: Optional[str] = None,
    status: str = STATUS_EMITIDA,
) -> Revisao:
    """A revisão `indice` do documento, criando-a se ainda não existir.

    Idempotente de propósito: o upsert de upload pode reprocessar, e criar a
    mesma revisão duas vezes violaria a unique — pior, perderia o vínculo dos
    arquivos já gravados.
    """
    existente = db.query(Revisao).filter(
        Revisao.documento_id == doc.id, Revisao.indice == indice
    ).first()
    if existente:
        return existente

    esquema = esquema_do_projeto(db, doc.projeto_id)
    revisao = Revisao(
        documento_id=doc.id,
        indice=indice,
        rotulo=rotulo_para(indice, esquema),
        status=status,
        motivo=motivo,
        criada_por_id=criada_por_id,
        criada_em=utcnow(),
    )
    db.add(revisao)
    db.flush()
    return revisao


def avancar(
    db: Session,
    doc: Documento,
    *,
    criada_por_id: Optional[int] = None,
    motivo: Optional[str] = None,
) -> Revisao:
    """Cria a próxima revisão e torna a anterior obsoleta.

    Nunca apaga: a revisão anterior continua existindo com os arquivos dela.
    É isso que permite à GRD (FASE 23) referenciar uma revisão antiga e à
    comparação (FASE 35) ter os dois lados.
    """
    atual = doc.revisao_indice or 0
    proximo = atual + 1

    anterior = db.query(Revisao).filter(
        Revisao.documento_id == doc.id, Revisao.indice == atual
    ).first()
    if anterior and anterior.status != STATUS_OBSOLETA:
        anterior.status = STATUS_OBSOLETA
        anterior.obsoleta_em = utcnow()

    nova = obter_ou_criar(db, doc, proximo, criada_por_id=criada_por_id, motivo=motivo)

    # `revisao_indice` espelha o índice atual — ver a nota em DocumentoArquivo.
    doc.revisao_indice = proximo
    doc.revisao_atual_id = nova.id
    return nova


def sincronizar_atual(db: Session, doc: Documento, criada_por_id: Optional[int] = None) -> Revisao:
    """Garante que `revisao_atual_id` aponta para a revisão de `revisao_indice`.

    Cobre documentos criados antes da FASE 7 e qualquer caminho que ainda mexa
    em `revisao_indice` diretamente.
    """
    indice = doc.revisao_indice or 0
    revisao = obter_ou_criar(db, doc, indice, criada_por_id=criada_por_id)
    if doc.revisao_atual_id != revisao.id:
        doc.revisao_atual_id = revisao.id
    return revisao


def renumerar_rotulos(db: Session, projeto_id: int, esquema: str) -> int:
    """Recalcula os rótulos de um projeto após troca de esquema.

    Só o RÓTULO muda. O `indice` é o que liga arquivos, histórico e caminho no
    disco, e permanece intacto — trocar o esquema é uma decisão de exibição.
    """
    if esquema not in ESQUEMAS:
        raise ValueError(f"esquema desconhecido: '{esquema}'")

    revisoes = (
        db.query(Revisao)
        .join(Documento, Documento.id == Revisao.documento_id)
        .filter(Documento.projeto_id == projeto_id)
        .all()
    )
    for revisao in revisoes:
        revisao.rotulo = rotulo_para(revisao.indice, esquema)
    db.commit()
    logger.info("Rótulos recalculados: %s revisões do projeto %s", len(revisoes), projeto_id)
    return len(revisoes)


__all__ = ["obter_ou_criar", "avancar", "sincronizar_atual", "renumerar_rotulos",
           "esquema_do_projeto"]
