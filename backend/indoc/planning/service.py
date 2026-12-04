"""Cálculo de atraso, adiantamento e desvio (FASE 21).

Os três números do plano, cada um respondendo a uma pergunta diferente e
**nunca** somados:

| | compara | responde |
|---|---|---|
| atraso / adiantamento | realizado × previsto **atual** | entreguei no que prometi agora? |
| desvio | previsto atual × **baseline** | o plano mudou de lugar? |

Um documento pode estar em dia contra a previsão atual e com 60 dias de desvio
contra a baseline. Um número só esconderia exatamente esse caso.
"""
from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from indoc.core.time import utcnow
from indoc.documents.models import Documento
from indoc.planning.models import Baseline, BaselineItem, TipoBaseline


def baseline_vigente(db: Session, projeto_id: Optional[int]) -> Optional[Baseline]:
    """A baseline de referência do projeto, caindo na global.

    Mesma queda dos pesos de avanço e dos templates de código: o específico
    manda, o global é a rede.
    """
    if projeto_id is not None:
        do_projeto = db.query(Baseline).filter(
            Baseline.projeto_id == projeto_id, Baseline.vigente.is_(True)
        ).first()
        if do_projeto:
            return do_projeto
    return db.query(Baseline).filter(
        Baseline.projeto_id.is_(None), Baseline.vigente.is_(True)
    ).first()


def criar(
    db: Session,
    nome: str,
    projeto_id: Optional[int],
    user,
    documentos: list[Documento],
    justificativa: Optional[str] = None,
) -> Baseline:
    """Cria uma baseline já congelada a partir do planejamento atual.

    Não existe versão de rascunho: uma baseline é uma fotografia de um
    instante, e um rascunho editável seria a porta para sobrescrevê-la.

    Reprogramar é criar a versão seguinte — a anterior perde a vigência mas
    continua inteira, e `origem_id` liga as duas.
    """
    anterior = db.query(Baseline).filter(
        Baseline.projeto_id == projeto_id if projeto_id is not None
        else Baseline.projeto_id.is_(None),
        Baseline.vigente.is_(True),
    ).first()

    ultima_versao = db.query(Baseline).filter(
        Baseline.projeto_id == projeto_id if projeto_id is not None
        else Baseline.projeto_id.is_(None)
    ).order_by(Baseline.versao.desc()).first()

    nova = Baseline(
        nome=nome,
        projeto_id=projeto_id,
        versao=(ultima_versao.versao + 1) if ultima_versao else 1,
        tipo=(TipoBaseline.REPROGRAMACAO.value if anterior
              else TipoBaseline.INICIAL.value),
        origem_id=anterior.id if anterior else None,
        justificativa=justificativa,
        vigente=True,
        created_at=utcnow(),
        created_by_id=user.id,
    )
    db.add(nova)
    db.flush()

    for doc in documentos:
        db.add(BaselineItem(
            baseline_id=nova.id,
            documento_id=doc.id,
            # Cópias: recodificar o documento depois não pode tornar a
            # baseline ilegível.
            codigo=doc.codigo,
            titulo=doc.nome,
            disciplina=doc.disciplina.nome if doc.disciplina else None,
            data_prevista=doc.data_prevista,
            data_aprovacao_prevista=doc.data_aprovacao_prevista,
        ))

    if anterior is not None:
        # A anterior deixa de ser referência, mas não é apagada nem alterada
        # no conteúdo: só o ponteiro de vigência muda.
        anterior.vigente = False

    db.flush()
    return nova


def dias_de_desvio(atual: Optional[date], planejado: Optional[date]) -> Optional[int]:
    """Quanto a previsão atual se afastou da baseline, em dias.

    Positivo = o plano escorregou para frente. Negativo = foi antecipado.
    `None` quando falta uma das duas datas: sem baseline para o documento não
    há desvio a informar, e zero diria "o plano não mudou".
    """
    if atual is None or planejado is None:
        return None
    return (atual - planejado).days


def mapa_da_baseline(db: Session, baseline: Optional[Baseline]) -> dict[int, BaselineItem]:
    """Itens da baseline indexados por documento. Vazio se não houver."""
    if baseline is None:
        return {}
    return {item.documento_id: item for item in baseline.itens}


def situacao(doc: Documento, item: Optional[BaselineItem],
             hoje: Optional[date] = None) -> dict:
    """Os três números para um documento, lado a lado.

    Devolvidos separados de propósito. Um "desvio total" que somasse atraso e
    desvio esconderia qual dos dois está acontecendo — e são problemas de
    naturezas diferentes: um é execução, o outro é planejamento.
    """
    from indoc.ld import service as ld

    hoje = hoje or date.today()
    atraso = ld.dias_de_atraso(doc, hoje)
    return {
        "data_prevista_baseline": item.data_prevista if item else None,
        "data_prevista": doc.data_prevista,
        "data_real": doc.data_real,
        "data_aprovacao_prevista": doc.data_aprovacao_prevista,
        "data_aprovacao_real": doc.data_aprovacao_real,
        # Negativo é adiantamento, e fica negativo: truncar em zero apagaria a
        # informação de que a entrega veio antes.
        "dias_atraso": atraso,
        "dias_desvio": dias_de_desvio(
            doc.data_prevista, item.data_prevista if item else None
        ),
        "na_baseline": item is not None,
    }


__all__ = [
    "baseline_vigente", "criar", "dias_de_desvio", "mapa_da_baseline", "situacao",
]
