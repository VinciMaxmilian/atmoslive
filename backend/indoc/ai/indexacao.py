"""Indexação para o RAG (FASE 72).

    texto extraído (ConteudoArquivo, FASE 30) → trechos → embedding (opcional)
    → `ia_trechos`

Roda na fila `ai`, disparada pela extração de texto (`indoc/search/service.py`
chama `agendar` no fim de `processar_arquivo`). Não reabre arquivo nem refaz
OCR: lê o texto que a busca já guardou.

Idempotente: reindexar um arquivo apaga os trechos dele e cria de novo. É o
que torna seguro o `acks_late` da fila (ver `indoc/jobs/filas.py`) e o
reprocessamento em lote do admin.
"""
import logging
from array import array
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

import config
from indoc import antivirus
from indoc.ai import provedores, texto
from indoc.ai.models import TrechoIA

logger = logging.getLogger("indoc.ai")


def empacotar(vetor: list[float]) -> bytes:
    return array("f", vetor).tobytes()


def desempacotar(dados: Optional[bytes]) -> list[float]:
    if not dados:
        return []
    a = array("f")
    a.frombytes(dados)
    return a.tolist()


def indexar_arquivo(db: Session, arquivo_id: int) -> int:
    """(Re)cria os trechos de UM arquivo. Devolve quantos ficaram."""
    from indoc.documents.models import DocumentoArquivo
    from indoc.search.backends import STATUS_COM_TEXTO
    from indoc.search.models import ConteudoArquivo

    db.query(TrechoIA).filter(TrechoIA.arquivo_id == arquivo_id).delete(
        synchronize_session=False)

    linha = (db.query(DocumentoArquivo, ConteudoArquivo)
             .join(ConteudoArquivo, ConteudoArquivo.arquivo_id == DocumentoArquivo.id)
             .filter(DocumentoArquivo.id == arquivo_id).first())
    if linha is None:
        db.commit()
        return 0
    arquivo, conteudo = linha
    # Arquivo bloqueado pelo antivírus não vira contexto de IA — nem guardado.
    if conteudo.status not in STATUS_COM_TEXTO or antivirus.bloqueado(arquivo.antivirus_status):
        db.commit()
        return 0

    fatias = texto.fatiar(conteudo.texto, config.IA_RAG_TAMANHO_TRECHO,
                          config.IA_RAG_SOBREPOSICAO)
    vetores: list[Optional[list[float]]] = [None] * len(fatias)
    motor = provedores.embedding()
    if fatias and motor.disponivel():
        try:
            vetores = motor.vetores([f.texto for f in fatias])
        except (provedores.ErroProvedor, provedores.IAIndisponivel) as e:
            # Sem vetor o trecho ainda serve à busca lexical; o reprocessamento
            # do admin tenta de novo depois.
            logger.warning("Embedding falhou no arquivo %s: %s", arquivo_id, e)
            vetores = [None] * len(fatias)

    for fatia, vetor in zip(fatias, vetores, strict=True):
        db.add(TrechoIA(
            arquivo_id=arquivo.id, documento_id=arquivo.documento_id,
            revisao_id=arquivo.revisao_id, ordem=fatia.ordem, pagina=fatia.pagina,
            texto=fatia.texto, termos=" ".join(sorted(set(texto.tokens(fatia.texto)))),
            embedding=empacotar(vetor) if vetor else None,
            embedding_modelo=motor.modelo if vetor else None,
        ))
    db.commit()
    return len(fatias)


def agendar(arquivo_id: int) -> None:
    """Enfileira a indexação na fila `ai`. Falha em enfileirar não derruba ninguém."""
    if not config.IA_RAG_INDEXAR:
        return
    try:
        from tasks import indexar_ia

        indexar_ia.delay(arquivo_id)
    except Exception:
        logger.exception("Não foi possível enfileirar a indexação de IA do arquivo %s", arquivo_id)


def pendentes(db: Session, limite: int = 10_000) -> list[int]:
    """Arquivos com texto extraído e nenhum trecho."""
    from indoc.search.backends import STATUS_COM_TEXTO
    from indoc.search.models import ConteudoArquivo

    com_trecho = db.query(TrechoIA.arquivo_id).distinct()
    return [a for (a,) in db.query(ConteudoArquivo.arquivo_id).filter(
        ConteudoArquivo.status.in_(STATUS_COM_TEXTO),
        ConteudoArquivo.arquivo_id.notin_(com_trecho),
    ).order_by(ConteudoArquivo.arquivo_id).limit(limite).all()]


def reindexar(db: Session, apenas_pendentes: bool = True, limite: int = 10_000) -> int:
    """Reprocessamento em lote (admin). Devolve quantos arquivos passaram."""
    from indoc.search.backends import STATUS_COM_TEXTO
    from indoc.search.models import ConteudoArquivo

    if apenas_pendentes:
        ids = pendentes(db, limite)
    else:
        ids = [a for (a,) in db.query(ConteudoArquivo.arquivo_id).filter(
            ConteudoArquivo.status.in_(STATUS_COM_TEXTO)
        ).order_by(ConteudoArquivo.arquivo_id).limit(limite).all()]
    feitos = 0
    for arquivo_id in ids:
        try:
            indexar_arquivo(db, arquivo_id)
            feitos += 1
        except Exception:
            db.rollback()
            logger.exception("Reindexação de IA falhou no arquivo %s", arquivo_id)
    return feitos


def estatisticas(db: Session) -> dict:
    total, com_vetor = db.query(func.count(TrechoIA.id), func.count(TrechoIA.embedding)).one()
    arquivos = db.query(func.count(func.distinct(TrechoIA.arquivo_id))).scalar()
    return {"trechos": total, "trechos_com_vetor": com_vetor, "arquivos_indexados": arquivos,
            "arquivos_pendentes": len(pendentes(db))}


__all__ = ["agendar", "desempacotar", "empacotar", "estatisticas", "indexar_arquivo",
           "pendentes", "reindexar"]
