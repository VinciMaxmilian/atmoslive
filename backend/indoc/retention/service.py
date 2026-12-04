"""Varredura e decisão de retenção (FASE 39)."""
import calendar
from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from indoc.core.time import utcnow
from indoc.retention.models import (
    Gatilho,
    PendenciaRetencao,
    PoliticaRetencao,
    StatusPendencia,
)

DECISOES = {
    "eliminar": StatusPendencia.ELIMINADO,
    "arquivar": StatusPendencia.ARQUIVADO,
    "manter": StatusPendencia.MANTIDO,
}


class DecisaoRecusada(ValueError):
    pass


def somar_meses(d: date, meses: int) -> date:
    ano = d.year + (d.month - 1 + meses) // 12
    mes = (d.month - 1 + meses) % 12 + 1
    # 31/01 + 1 mês = 28 ou 29/02, não 03/03.
    return date(ano, mes, min(d.day, calendar.monthrange(ano, mes)[1]))


def especificidade(p: PoliticaRetencao) -> int:
    return sum(x is not None for x in (p.projeto_id, p.tipo_documental_id, p.categoria_id))


def casa(p: PoliticaRetencao, doc) -> bool:
    return all((
        p.projeto_id is None or p.projeto_id == doc.projeto_id,
        p.tipo_documental_id is None or p.tipo_documental_id == doc.tipo_documental_id,
        p.categoria_id is None or p.categoria_id == doc.categoria_id,
    ))


def politica_para(doc, politicas: list[PoliticaRetencao]) -> Optional[PoliticaRetencao]:
    candidatas = [p for p in politicas if p.ativo and casa(p, doc)]
    if not candidatas:
        return None
    return sorted(candidatas, key=lambda p: (-especificidade(p), p.id))[0]


def data_base(doc, gatilho: str) -> Optional[date]:
    from indoc.documents import ciclo

    if gatilho == Gatilho.STATUS_FINAL:
        # Documento vigente ainda não começou a contar.
        if ciclo.vigente(doc) or doc.status_alterado_em is None:
            return None
        return doc.status_alterado_em.date()
    if gatilho == Gatilho.EMISSAO:
        return doc.data_emissao or (doc.created_at.date() if doc.created_at else None)
    if gatilho == Gatilho.CRIACAO:
        return doc.created_at.date() if doc.created_at else None
    return None


def _ja_tratado(pendencias: list[PendenciaRetencao], hoje: date) -> bool:
    """Já há pendência aberta, ou decisão que ainda vale."""
    for p in pendencias:
        if p.status == StatusPendencia.PENDENTE:
            return True
        if p.status in (StatusPendencia.ELIMINADO, StatusPendencia.ARQUIVADO):
            return True
        if p.status == StatusPendencia.MANTIDO and (
            p.nova_avaliacao_em is None or p.nova_avaliacao_em > hoje
        ):
            return True
    return False


def varrer(db: Session, hoje: Optional[date] = None, limite: int = 5000) -> int:
    """Cria pendências para documentos cujo prazo venceu. Não elimina nada."""
    from indoc.documents.models import Documento

    hoje = hoje or date.today()
    politicas = db.query(PoliticaRetencao).filter(PoliticaRetencao.ativo.is_(True)).all()
    if not politicas:
        return 0

    existentes: dict[int, list[PendenciaRetencao]] = {}
    for p in db.query(PendenciaRetencao).all():
        existentes.setdefault(p.documento_id, []).append(p)

    criadas = 0
    for doc in db.query(Documento).order_by(Documento.id).limit(limite):
        politica = politica_para(doc, politicas)
        if politica is None:
            continue
        base = data_base(doc, politica.gatilho)
        if base is None:
            continue
        vence = somar_meses(base, politica.prazo_meses)
        if vence > hoje or _ja_tratado(existentes.get(doc.id, []), hoje):
            continue
        db.add(PendenciaRetencao(
            documento_id=doc.id, codigo=doc.codigo, titulo=doc.nome, politica_id=politica.id,
            data_base=base, vence_em=vence, destino=politica.destino,
        ))
        criadas += 1
    db.commit()
    return criadas


def decidir(db: Session, pendencia: PendenciaRetencao, decisao: str, user,
            justificativa: str, nova_avaliacao_em: Optional[date] = None) -> None:
    from indoc.documents import lixeira
    from indoc.documents.models import Documento

    if pendencia.status != StatusPendencia.PENDENTE:
        raise DecisaoRecusada("Pendência já decidida")
    if decisao not in DECISOES:
        raise DecisaoRecusada(f"Decisão inválida. Use uma de {list(DECISOES)}")
    if not (justificativa or "").strip():
        raise DecisaoRecusada("Justifique a decisão")
    if decisao == "manter" and nova_avaliacao_em is None:
        raise DecisaoRecusada("Manter exige a data da nova avaliação")

    if decisao == "eliminar":
        doc = db.query(Documento).filter(Documento.id == pendencia.documento_id).first()
        if doc is not None:
            lixeira.excluir(doc, user, f"Retenção — {pendencia.politica.nome}: {justificativa}")

    pendencia.status = DECISOES[decisao].value
    pendencia.decidida_em = utcnow()
    pendencia.decidida_por_id = user.id
    pendencia.justificativa = justificativa.strip()
    pendencia.nova_avaliacao_em = nova_avaliacao_em if decisao == "manter" else None


__all__ = ["DECISOES", "DecisaoRecusada", "data_base", "decidir", "politica_para",
           "somar_meses", "varrer"]
