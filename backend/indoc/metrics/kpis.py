"""Biblioteca de KPIs (FASE 85).

Cada KPI é uma DEFINIÇÃO: chave, nome, unidade, o que conta, se maior é melhor
e uma função de cálculo. A tela, a série temporal e o relatório leem daqui —
e as contas que já existiam nos painéis (turnaround, primeira submissão,
avanço) são reaproveitadas de `service.py`, não reescritas.

## O filtro temporal é sobre o EVENTO que o KPI mede

"Turnaround de março" é o das passagens que TERMINARAM em março, não o dos
documentos criados em março — um documento criado em janeiro e aprovado em
março pertence ao turnaround de março. Por isso cada KPI diz qual data usa:

| KPI | data filtrada |
|---|---|
| turnaround | saída da atividade |
| ciclo de aprovação | a aprovação |
| aprovação na 1ª submissão | criação da revisão |
| cumprimento de SLA | conclusão do prazo |
| atraso médio | data prevista de entrega |
| aderência ao planejado | data prevista de entrega |
| revisões por documento, por status, backlog | fotografia em `ate` |

Indicadores de fotografia ignoram `de`: "backlog entre março e abril" não é
um número, é uma série — e a série existe (`serie()`).

## Sem amostra, `None`

Mesma regra dos painéis (`metrics/base.py`): zero diria "não houve atraso"
quando o que houve foi "não houve entrega".
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Callable, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from indoc.documents.models import Documento
from indoc.documents.revisao import STATUS_APROVADA, STATUS_REPROVADA, Revisao
from indoc.metrics import service
from indoc.metrics.base import LIMITE_VARREDURA, Conjunto, Indicador, Serie, media, percentual
from indoc.permissions.service import PermissionService
from indoc.workflow.models import HistoricoWorkflow


@dataclass(frozen=True)
class Periodo:
    de: Optional[date]
    ate: date

    def contem(self, quando) -> bool:
        if quando is None:
            return False
        d = quando.date() if isinstance(quando, datetime) else quando
        return (self.de is None or d >= self.de) and d <= self.ate

    @property
    def inicio_dt(self) -> Optional[datetime]:
        return datetime.combine(self.de, time.min) if self.de else None

    @property
    def fim_dt(self) -> datetime:
        return datetime.combine(self.ate, time.max)


@dataclass(frozen=True)
class DefinicaoKPI:
    chave: str
    nome: str
    unidade: str
    definicao: str
    data_filtrada: str
    sentido: str                     # maior_melhor | menor_melhor | neutro
    calcular: Callable[..., Indicador]

    def como_dict(self) -> dict:
        return {"chave": self.chave, "nome": self.nome, "unidade": self.unidade,
                "definicao": self.definicao, "data_filtrada": self.data_filtrada,
                "sentido": self.sentido}


def _ids(db: Session, perms: PermissionService, filtros: dict) -> list[int]:
    """Documentos visíveis no escopo, SEM o filtro de criação dos painéis."""
    escopo = {k: v for k, v in filtros.items() if k in ("projeto_id", "disciplina_id")}
    return [i for (i,) in service._docs(db, perms, escopo)
            .with_entities(Documento.id).limit(LIMITE_VARREDURA * 4).all()]


# ────────────────────────── cálculos ──────────────────────────

def _turnaround(db, perms, filtros, p: Periodo) -> Indicador:
    horas = [h for _, _, _, _, saida, h in service._passagens(db, _ids(db, perms, filtros))
             if p.contem(saida)]
    return Indicador("turnaround", "Turnaround", media([h / 24 for h in horas]), "dias",
                     amostra=len(horas))


def _ciclo_aprovacao(db, perms, filtros, p: Periodo) -> Indicador:
    """Da criação da revisão à primeira ação 'aprovado' depois dela."""
    ids = _ids(db, perms, filtros)
    if not ids:
        return Indicador("ciclo_aprovacao", "Ciclo de aprovação", None, "dias", amostra=0)
    aprovacoes: dict[int, list[datetime]] = {}
    for doc_id, quando in db.query(HistoricoWorkflow.documento_id, HistoricoWorkflow.created_at) \
            .filter(HistoricoWorkflow.documento_id.in_(ids),
                    HistoricoWorkflow.acao == "aprovado").order_by(HistoricoWorkflow.created_at):
        aprovacoes.setdefault(doc_id, []).append(quando)
    dias = []
    for r in db.query(Revisao.documento_id, Revisao.criada_em).filter(Revisao.documento_id.in_(ids)):
        depois = [q for q in aprovacoes.get(r.documento_id, []) if q and r.criada_em and q >= r.criada_em]
        if depois and p.contem(depois[0]):
            dias.append((depois[0] - r.criada_em).total_seconds() / 86400)
    return Indicador("ciclo_aprovacao", "Ciclo de aprovação", media(dias), "dias", amostra=len(dias))


def _primeira_submissao(db, perms, filtros, p: Periodo) -> Indicador:
    ids = _ids(db, perms, filtros)
    q = db.query(Revisao.status, func.count(Revisao.id)).filter(
        Revisao.documento_id.in_(ids or [-1]), Revisao.indice == 0,
        Revisao.status.in_([STATUS_APROVADA, STATUS_REPROVADA]),
        Revisao.criada_em <= p.fim_dt,
    )
    if p.inicio_dt:
        q = q.filter(Revisao.criada_em >= p.inicio_dt)
    contagens = dict(q.group_by(Revisao.status).all())
    total = sum(contagens.values())
    return Indicador("primeira_submissao", "Aprovação na primeira submissão",
                     percentual(contagens.get(STATUS_APROVADA, 0), total), "%", amostra=total)


def _sla(db, perms, filtros, p: Periodo) -> Indicador:
    from indoc.workflow.prazo import WorkflowDeadline

    ids = _ids(db, perms, filtros)
    q = db.query(WorkflowDeadline.concluido_em, WorkflowDeadline.vence_em).filter(
        WorkflowDeadline.documento_id.in_(ids or [-1]),
        WorkflowDeadline.vence_em.isnot(None),
        WorkflowDeadline.concluido_em.isnot(None),
        WorkflowDeadline.concluido_em <= p.fim_dt,
    )
    if p.inicio_dt:
        q = q.filter(WorkflowDeadline.concluido_em >= p.inicio_dt)
    linhas = q.all()
    no_prazo = sum(1 for concluido, vence in linhas if concluido <= vence)
    return Indicador("sla", "Cumprimento de SLA", percentual(no_prazo, len(linhas)), "%",
                     amostra=len(linhas),
                     detalhe="prazos concluídos no período; atividade sem SLA não entra")


def _com_entrega_prevista(db, perms, filtros, p: Periodo) -> list[Documento]:
    q = service._docs(db, perms, {k: v for k, v in filtros.items()
                                  if k in ("projeto_id", "disciplina_id")})
    q = q.filter(Documento.data_prevista.isnot(None), Documento.data_prevista <= p.ate)
    if p.de:
        q = q.filter(Documento.data_prevista >= p.de)
    return q.limit(LIMITE_VARREDURA).all()


def _atraso_medio(db, perms, filtros, p: Periodo) -> Indicador:
    from indoc.ld import service as ld

    dias = [d for d in (ld.dias_de_atraso(doc, p.ate) for doc in _com_entrega_prevista(db, perms, filtros, p))
            if d is not None and d > 0]
    return Indicador("atraso_medio", "Atraso médio", media([float(x) for x in dias]), "dias",
                     amostra=len(dias), detalhe="só entre os atrasados")


def _aderencia(db, perms, filtros, p: Periodo) -> Indicador:
    docs = _com_entrega_prevista(db, perms, filtros, p)
    feitos = sum(1 for d in docs if d.data_real and d.data_real <= p.ate)
    return Indicador("aderencia", "Realizado sobre planejado", percentual(feitos, len(docs)), "%",
                     amostra=len(docs),
                     detalhe="entregas realizadas até o fim do período sobre as previstas nele")


def _snapshot(db, perms, filtros, p: Periodo):
    escopo = {k: v for k, v in filtros.items() if k in ("projeto_id", "disciplina_id")}
    return service._docs(db, perms, escopo).filter(Documento.created_at <= p.fim_dt)


def _revisoes_por_documento(db, perms, filtros, p: Periodo) -> Indicador:
    ids = [i for (i,) in _snapshot(db, perms, filtros, p).with_entities(Documento.id)]
    if not ids:
        return Indicador("revisoes_por_documento", "Revisões por documento", None, amostra=0)
    contagens = dict(db.query(Revisao.documento_id, func.count(Revisao.id)).filter(
        Revisao.documento_id.in_(ids), Revisao.criada_em <= p.fim_dt,
    ).group_by(Revisao.documento_id).all())
    return Indicador("revisoes_por_documento", "Revisões por documento",
                     media([float(contagens.get(i, 0)) for i in ids]), amostra=len(ids))


def _backlog(db, perms, filtros, p: Periodo) -> Indicador:
    n = _snapshot(db, perms, filtros, p).filter(Documento.atividade_atual_id.isnot(None)).count()
    return Indicador("backlog", "Backlog", float(n),
                     detalhe="documentos parados em alguma atividade (fotografia atual)")


def _documentos(db, perms, filtros, p: Periodo) -> Indicador:
    return Indicador("documentos", "Documentos", float(_snapshot(db, perms, filtros, p).count()))


CATALOGO: tuple[DefinicaoKPI, ...] = (
    DefinicaoKPI("turnaround", "Turnaround", "dias",
                 "Tempo médio de permanência numa atividade, do histórico de workflow.",
                 "saída da atividade", "menor_melhor", _turnaround),
    DefinicaoKPI("ciclo_aprovacao", "Ciclo de aprovação", "dias",
                 "Da criação da revisão à primeira aprovação depois dela.",
                 "data da aprovação", "menor_melhor", _ciclo_aprovacao),
    DefinicaoKPI("primeira_submissao", "Aprovação na primeira submissão", "%",
                 "Revisões iniciais aprovadas sobre as que tiveram desfecho.",
                 "criação da revisão", "maior_melhor", _primeira_submissao),
    DefinicaoKPI("sla", "Cumprimento de SLA", "%",
                 "Prazos de atividade concluídos até o vencimento.",
                 "conclusão do prazo", "maior_melhor", _sla),
    DefinicaoKPI("atraso_medio", "Atraso médio", "dias",
                 "Média de dias de atraso entre os documentos atrasados.",
                 "data prevista de entrega", "menor_melhor", _atraso_medio),
    DefinicaoKPI("aderencia", "Realizado sobre planejado", "%",
                 "Entregas realizadas sobre as previstas no período.",
                 "data prevista de entrega", "maior_melhor", _aderencia),
    DefinicaoKPI("revisoes_por_documento", "Revisões por documento", "",
                 "Média de revisões por documento existente no fim do período.",
                 "fotografia no fim do período", "neutro", _revisoes_por_documento),
    DefinicaoKPI("backlog", "Backlog", "",
                 "Documentos parados em alguma atividade.",
                 "fotografia atual", "menor_melhor", _backlog),
    DefinicaoKPI("documentos", "Documentos", "",
                 "Documentos existentes no fim do período.",
                 "fotografia no fim do período", "neutro", _documentos),
)
POR_CHAVE = {k.chave: k for k in CATALOGO}


def periodo(de: Optional[date], ate: Optional[date]) -> Periodo:
    return Periodo(de, ate or date.today())


def calcular(db: Session, perms: PermissionService, chaves: Optional[list[str]],
             filtros: dict, p: Periodo) -> list[dict]:
    saida = []
    for k in CATALOGO:
        if chaves and k.chave not in chaves:
            continue
        ind = k.calcular(db, perms, filtros, p)
        saida.append({**ind.como_dict(), "sentido": k.sentido, "data_filtrada": k.data_filtrada})
    return saida


def _meses(de: date, ate: date) -> list[Periodo]:
    inicio = date(de.year, de.month, 1)
    periodos = []
    while inicio <= ate and len(periodos) < 36:
        prox = date(inicio.year + (inicio.month // 12), inicio.month % 12 + 1, 1)
        periodos.append(Periodo(inicio, min(prox - timedelta(days=1), ate)))
        inicio = prox
    return periodos


def serie(db: Session, perms: PermissionService, chave: str, filtros: dict,
          de: Optional[date], ate: Optional[date]) -> Serie:
    """O KPI mês a mês. Até 36 meses; sem `de`, os últimos 12."""
    k = POR_CHAVE[chave]
    ate = ate or date.today()
    if de is None:
        ano, mes = ate.year, ate.month - 11
        if mes <= 0:
            ano, mes = ano - 1, mes + 12
        de = date(ano, mes, 1)
    periodos = _meses(de, ate)
    valores = [k.calcular(db, perms, filtros, p).valor for p in periodos]
    return Serie(chave=k.chave, nome=k.nome, tipo="linha",
                 rotulos=[f"{p.de:%Y-%m}" for p in periodos],
                 conjuntos=[Conjunto(k.nome, valores)],
                 detalhe=f"{k.definicao} Mês pela {k.data_filtrada}.")


__all__ = ["CATALOGO", "POR_CHAVE", "Periodo", "calcular", "periodo", "serie"]
