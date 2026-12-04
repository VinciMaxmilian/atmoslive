"""O cálculo dos indicadores (FASES 41, 42 e 43).

Cada indicador tem **uma** implementação. O dashboard operacional, o de
engenharia, o de fornecedores e a futura biblioteca de KPIs (FASE 85) leem
daqui; nenhum deles refaz a conta.

Tudo respeita a ACL: um dashboard que somasse a base inteira seria a forma mais
discreta de contar a alguém quantos documentos existem num projeto que ele não
pode abrir.
"""
from collections import defaultdict
from datetime import date, timedelta
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from indoc.core.time import utcnow
from indoc.documents.models import Documento
from indoc.documents.revisao import (
    STATUS_APROVADA,
    STATUS_REPROVADA,
    Revisao,
)
from indoc.metrics.base import (
    LIMITE_VARREDURA,
    Conjunto,
    Indicador,
    Serie,
    agrupar,
    media,
    percentual,
)
from indoc.permissions.service import PermissionService, filtrar_por_projetos
from indoc.taxonomy.constants import STATUS_VIGENTE
from indoc.workflow.models import Atividade, HistoricoWorkflow
from indoc.workflow.tipos import TipoNo

ROTULO_INTERNO = "(interno)"
ROTULO_SEM = "(não informado)"

# "Vencendo" = entrega prevista dentro desta janela. Três dias é o que dá para
# reagir sem que o card vire uma segunda lista de atrasados.
DIAS_VENCENDO = 3


def _docs(db: Session, perms: PermissionService, filtros: dict):
    """Query base de documentos, já restrita pela ACL e pelos filtros."""
    q = db.query(Documento)
    if filtros.get("projeto_id"):
        q = q.filter(Documento.projeto_id == filtros["projeto_id"])
    if filtros.get("disciplina_id"):
        q = q.filter(Documento.disciplina_id == filtros["disciplina_id"])
    if filtros.get("de"):
        q = q.filter(Documento.created_at >= filtros["de"])
    if filtros.get("ate"):
        q = q.filter(Documento.created_at <= filtros["ate"])
    return filtrar_por_projetos(q, Documento.projeto_id, perms)


# ────────────────────────── FASE 41 — operacional ──────────────────────────

def cards_operacionais(
    db: Session, perms: PermissionService, user, filtros: dict
) -> list[Indicador]:
    """Os oito cards da FASE 41."""
    from indoc.inbox import service as inbox

    hoje = date.today()
    base = _docs(db, perms, filtros)

    # "Ativo" = não cancelado nem obsoleto. Documento sem status é o caso da
    # base anterior à FASE 4 e conta como ativo — some-lo com os cancelados
    # inflaria o número justamente nas instalações antigas.
    ativos = base.filter(
        (Documento.status_documental == STATUS_VIGENTE)
        | Documento.status_documental.is_(None)
    ).count()

    atividades_aprovacao = {
        a for (a,) in db.query(Atividade.id).filter(
            Atividade.tipo == TipoNo.APROVACAO.value
        ).all()
    }
    em_aprovacao = (
        base.filter(Documento.atividade_atual_id.in_(atividades_aprovacao)).count()
        if atividades_aprovacao else 0
    )

    # Subconsulta, não lista de ids: os cards são contagens, e materializar a
    # base inteira na memória só para montar um `IN` não escala.
    visiveis = base.with_entities(Documento.id).scalar_subquery()

    def _revisoes(status: str) -> int:
        return db.query(Revisao).filter(
            Revisao.documento_id.in_(visiveis), Revisao.status == status
        ).count()

    atrasados = base.filter(
        Documento.data_real.is_(None),
        Documento.data_prevista.isnot(None),
        Documento.data_prevista < hoje,
    ).count()

    vencendo = base.filter(
        Documento.data_real.is_(None),
        Documento.data_prevista >= hoje,
        Documento.data_prevista <= hoje + timedelta(days=DIAS_VENCENDO),
    ).count()

    novas = db.query(Revisao).filter(
        Revisao.documento_id.in_(visiveis),
        Revisao.criada_em >= utcnow() - timedelta(days=7),
    ).count()

    minhas = inbox.consultar(db, user, inbox.Categoria.MINHAS, limit=1)["total"]

    return [
        Indicador("ativos", "Documentos ativos", float(ativos)),
        Indicador("em_aprovacao", "Em aprovação", float(em_aprovacao)),
        Indicador("aprovados", "Revisões aprovadas", float(_revisoes(STATUS_APROVADA))),
        Indicador("rejeitados", "Revisões reprovadas", float(_revisoes(STATUS_REPROVADA))),
        Indicador("atrasados", "Atrasados", float(atrasados)),
        Indicador("vencendo", "Vencendo", float(vencendo),
                  detalhe=f"entrega prevista nos próximos {DIAS_VENCENDO} dias"),
        Indicador("novas_revisoes", "Novas revisões", float(novas),
                  detalhe="últimos 7 dias"),
        Indicador("minhas_tarefas", "Minhas tarefas", float(minhas)),
    ]


def _contar_por(
    db: Session, perms: PermissionService, filtros: dict, coluna, rotulos: dict
) -> dict[str, int]:
    """Contagem agrupada por uma coluna do documento, já traduzida em rótulo."""
    q = _docs(db, perms, filtros).with_entities(
        coluna, func.count(Documento.id)
    ).group_by(coluna)
    return {rotulos.get(chave, chave or ROTULO_SEM): total for chave, total in q.all()}


def graficos_operacionais(
    db: Session, perms: PermissionService, filtros: dict
) -> list[Serie]:
    """Os cinco gráficos da FASE 41."""
    from indoc.hierarchy.models import Projeto
    from indoc.portal.models import OrganizacaoExterna
    from indoc.taxonomy.models import TaxonomyItem
    from indoc.users.models import User

    def _serie(chave: str, nome: str, contagens: dict[str, int],
               detalhe: Optional[str] = None) -> Serie:
        rotulos, valores = agrupar(contagens)
        return Serie(chave, nome, rotulos, [Conjunto("Documentos", valores)],
                     detalhe=detalhe)

    disciplinas = {
        i: nome for i, nome in db.query(TaxonomyItem.id, TaxonomyItem.nome).all()
    }
    projetos = {i: nome for i, nome in db.query(Projeto.id, Projeto.nome).all()}
    usuarios = {i: nome for i, nome in db.query(User.id, User.username).all()}

    # Fornecedor: o vínculo real é `originador → usuário externo → organização`.
    # Não existe coluna "fornecedor" no documento, e inventá-la duplicaria uma
    # informação que já está na organização do usuário que o originou.
    organizacao_de = {
        uid: nome
        for uid, nome in db.query(User.id, OrganizacaoExterna.nome).join(
            OrganizacaoExterna, OrganizacaoExterna.id == User.organizacao_externa_id
        ).all()
    }
    por_fornecedor: dict[str, int] = defaultdict(int)
    for originador, total in _docs(db, perms, filtros).with_entities(
        Documento.originador_id, func.count(Documento.id)
    ).group_by(Documento.originador_id).all():
        por_fornecedor[organizacao_de.get(originador, ROTULO_INTERNO)] += total

    return [
        _serie("por_disciplina", "Por disciplina",
               _contar_por(db, perms, filtros, Documento.disciplina_id, disciplinas)),
        _serie("por_projeto", "Por projeto",
               _contar_por(db, perms, filtros, Documento.projeto_id, projetos)),
        _serie("por_status", "Por status documental",
               _contar_por(db, perms, filtros, Documento.status_documental, {})),
        _serie("por_fornecedor", "Por fornecedor", dict(por_fornecedor),
               detalhe="pela organização externa de quem originou o documento"),
        _serie("por_responsavel", "Por responsável",
               _contar_por(db, perms, filtros, Documento.responsavel_id, usuarios)),
    ]


# ────────────────────────── FASE 42 — engenharia ──────────────────────────

def _tempos_em_atividade(
    db: Session, ids: list[int]
) -> list[tuple[int, int, Optional[int], float]]:
    """(documento, atividade, quem moveu, horas) — ver `_passagens`."""
    return [(d, a, q, h) for d, a, q, _, _, h in _passagens(db, ids)]


def _passagens(db: Session, ids: list[int]) -> list[tuple]:
    """(documento, atividade, quem moveu, entrada, saída, horas) por passagem concluída.

    A saída existe para que a biblioteca de KPIs (FASE 85) filtre pelo período
    em que a passagem TERMINOU, sem refazer a conta.

    Sai do `HistoricoWorkflow`, não do `WorkflowDeadline`: o prazo só existe
    onde alguém configurou SLA, e turnaround não pode depender de configuração
    — senão o indicador melhora quando se apaga um prazo.

    O tempo em uma atividade é o intervalo entre a transição que levou o
    documento até ela e a transição seguinte. A última passagem de cada
    documento fica de fora: ainda não terminou.
    """
    if not ids:
        return []

    linhas = db.query(
        HistoricoWorkflow.documento_id,
        HistoricoWorkflow.atividade_destino_id,
        HistoricoWorkflow.created_at,
        HistoricoWorkflow.user_id,
    ).filter(
        HistoricoWorkflow.documento_id.in_(ids)
    ).order_by(
        HistoricoWorkflow.documento_id, HistoricoWorkflow.created_at
    ).all()

    por_documento: dict[int, list] = defaultdict(list)
    for doc_id, atividade_id, quando, user_id in linhas:
        por_documento[doc_id].append((atividade_id, quando, user_id))

    tempos = []
    for doc_id, eventos in por_documento.items():
        for atual, seguinte in zip(eventos, eventos[1:]):
            atividade_id, entrada, _ = atual
            _, saida, quem_moveu = seguinte
            if entrada is None or saida is None:
                continue
            horas = (saida - entrada).total_seconds() / 3600
            if horas < 0:
                continue  # relógio inconsistente: descarta, não nega o tempo
            tempos.append((doc_id, atividade_id, quem_moveu, entrada, saida, horas))
    return tempos


def indicadores_engenharia(
    db: Session, perms: PermissionService, filtros: dict
) -> list[Indicador]:
    """Os oito indicadores da FASE 42."""
    from indoc.ld import service as ld

    hoje = date.today()
    base = _docs(db, perms, filtros)
    docs = base.limit(LIMITE_VARREDURA).all()
    ids = [d.id for d in docs]

    pesos = ld.pesos_do_projeto(db, filtros.get("projeto_id"))
    avancos = [a for a in (ld.avanco_de(d, pesos) for d in docs) if a is not None]

    atrasos = [
        d for d in docs
        if d.data_real is None and d.data_prevista and d.data_prevista < hoje
    ]
    dias = [ld.dias_de_atraso(d, hoje) for d in atrasos]
    dias = [x for x in dias if x is not None]

    # Revisão média: o índice é 0-based, o rótulo humano é 1-based.
    revisoes = [(d.revisao_indice or 0) + 1 for d in docs]

    tempos = _tempos_em_atividade(db, ids)
    turnaround = media([horas / 24 for _, _, _, horas in tempos])

    backlog = base.filter(Documento.atividade_atual_id.isnot(None)).count()

    primeira, primeira_total = _aprovacao_primeira_submissao(db, ids)

    return [
        Indicador("avanco", "Avanço documental", media(avancos), "%",
                  amostra=len(avancos),
                  detalhe="média do avanço por documento; sem peso configurado o "
                          "documento não entra na conta"),
        Indicador("atrasados", "Documentos atrasados", float(len(atrasos))),
        Indicador("atraso_medio", "Atraso médio", media([float(x) for x in dias]),
                  "dias", amostra=len(dias),
                  detalhe="só sobre os atrasados — incluir os no prazo diluiria "
                          "o número até ele não dizer nada"),
        Indicador("revisao_media", "Revisão média", media([float(r) for r in revisoes]),
                  amostra=len(revisoes)),
        Indicador("turnaround", "Turnaround", turnaround, "dias",
                  amostra=len(tempos),
                  detalhe="tempo médio de permanência numa atividade, do "
                          "histórico de workflow"),
        Indicador("backlog", "Backlog", float(backlog),
                  detalhe="documentos parados em alguma atividade"),
        Indicador("primeira_submissao", "Aprovação na primeira submissão",
                  percentual(primeira, primeira_total), "%", amostra=primeira_total,
                  detalhe="revisões 1 com desfecho, aprovadas sem reprovação anterior"),
        Indicador("documentos", "Documentos considerados", float(len(docs))),
    ]


def _aprovacao_primeira_submissao(db: Session, ids: list[int]) -> tuple[int, int]:
    """(aprovadas, total) entre as revisões 1 que já tiveram desfecho.

    Só entram as que chegaram a aprovada ou reprovada: contar as ainda em
    análise como "não aprovadas na primeira" puniria o documento por ainda
    estar sendo analisado.
    """
    if not ids:
        return 0, 0
    linhas = db.query(Revisao.status, func.count(Revisao.id)).filter(
        Revisao.documento_id.in_(ids),
        Revisao.indice == 0,
        Revisao.status.in_([STATUS_APROVADA, STATUS_REPROVADA]),
    ).group_by(Revisao.status).all()
    contagens = dict(linhas)
    aprovadas = contagens.get(STATUS_APROVADA, 0)
    return aprovadas, sum(contagens.values())


def curva_planejado_realizado(
    db: Session, perms: PermissionService, filtros: dict
) -> Serie:
    """Planejado × realizado acumulado por mês — a curva S da FASE 42.

    Acumulado, não mensal: o que a obra pergunta é "quanto já deveria estar
    entregue e quanto está", e a resposta mensal não mostra o descolamento.

    ## Três curvas quando existe baseline (FASE 21)

    Sem baseline, "Planejado" é a previsão ATUAL — e ela se move toda vez que
    alguém edita uma data. Uma curva que persegue a realidade nunca acusa
    atraso: o plano simplesmente escorrega junto.

    Com baseline vigente aparece uma terceira curva, **Baseline**, que não se
    move. O afastamento entre ela e "Previsto atual" é o desvio de
    planejamento; o afastamento entre "Previsto atual" e "Realizado" é o de
    execução. São problemas diferentes e ficam visíveis separados.

    A curva realizada **para no mês corrente**. Prolongá-la até o fim do
    planejamento desenharia uma linha reta que parece estagnação, quando na
    verdade é futuro que ainda não aconteceu.
    """
    from indoc.planning import service as planejamento

    base = _docs(db, perms, filtros).with_entities(
        Documento.id, Documento.data_prevista, Documento.data_real
    )
    linhas = base.limit(LIMITE_VARREDURA).all()

    referencia = planejamento.baseline_vigente(db, filtros.get("projeto_id"))
    da_baseline = planejamento.mapa_da_baseline(db, referencia)

    def _mes(valor) -> str:
        return f"{valor.year:04d}-{valor.month:02d}"

    previstos: dict[str, int] = defaultdict(int)
    realizados: dict[str, int] = defaultdict(int)
    congelados: dict[str, int] = defaultdict(int)
    for doc_id, prevista, real in linhas:
        if prevista:
            previstos[_mes(prevista)] += 1
        if real:
            realizados[_mes(real)] += 1
        item = da_baseline.get(doc_id)
        if item is not None and item.data_prevista:
            congelados[_mes(item.data_prevista)] += 1

    meses = sorted(set(previstos) | set(realizados) | set(congelados))
    if not meses:
        return Serie("planejado_realizado", "Planejado × realizado", [], [], tipo="linha")

    mes_atual = f"{date.today().year:04d}-{date.today().month:02d}"

    def _acumular(contagens: dict[str, int], ate_hoje: bool = False) -> list[float]:
        soma = 0
        saida: list[float] = []
        for mes in meses:
            if ate_hoje and mes > mes_atual:
                break
            soma += contagens.get(mes, 0)
            saida.append(float(soma))
        return saida

    conjuntos = []
    if congelados:
        conjuntos.append(Conjunto("Baseline", _acumular(congelados)))
    conjuntos.append(Conjunto(
        "Previsto atual" if congelados else "Planejado", _acumular(previstos)
    ))
    conjuntos.append(Conjunto("Realizado", _acumular(realizados, ate_hoje=True)))

    detalhe = ("a curva realizada para no mês corrente — o que vem depois "
               "ainda não aconteceu")
    if referencia is not None and congelados:
        detalhe = (f"baseline v{referencia.versao} ({referencia.nome}); "
                   f"{detalhe}")

    return Serie(
        "planejado_realizado", "Planejado × realizado (acumulado)",
        meses, conjuntos, tipo="linha", detalhe=detalhe,
    )


# ────────────────────────── FASE 43 — fornecedores ──────────────────────────

# O plano é explícito: "não transformar esses números automaticamente em
# julgamento subjetivo do fornecedor". Por isso aqui NÃO há nota, conceito,
# ranking nem semáforo. São contagens e médias, com a amostra ao lado, e a
# leitura é de quem tem o contrato na mão — não do sistema.

def painel_fornecedores(
    db: Session, perms: PermissionService, filtros: dict
) -> list[dict]:
    """Uma linha por organização externa, com os seis números da FASE 43."""
    from indoc.collab.models import STATUS_PENDENTES, DocumentComment
    from indoc.portal.models import OrganizacaoExterna
    from indoc.users.models import User

    hoje = date.today()

    organizacoes = db.query(OrganizacaoExterna).order_by(OrganizacaoExterna.nome).all()
    if filtros.get("organizacao_id"):
        organizacoes = [o for o in organizacoes if o.id == filtros["organizacao_id"]]
    if not organizacoes:
        return []

    usuarios_por_org: dict[int, list[int]] = defaultdict(list)
    for uid, org_id in db.query(User.id, User.organizacao_externa_id).filter(
        User.organizacao_externa_id.isnot(None)
    ).all():
        usuarios_por_org[org_id].append(uid)

    painel = []
    for org in organizacoes:
        usuarios = usuarios_por_org.get(org.id, [])
        if not usuarios:
            painel.append(_linha_vazia(org))
            continue

        base = _docs(db, perms, filtros).filter(Documento.originador_id.in_(usuarios))
        docs = base.limit(LIMITE_VARREDURA).all()
        ids = [d.id for d in docs]

        entregues = sum(1 for d in docs if d.data_real is not None)
        atrasados = sum(
            1 for d in docs
            if d.data_real is None and d.data_prevista and d.data_prevista < hoje
        )

        reprovadas = aprovadas = 0
        total_revisoes = 0
        if ids:
            for status, quantidade in db.query(
                Revisao.status, func.count(Revisao.id)
            ).filter(Revisao.documento_id.in_(ids)).group_by(Revisao.status).all():
                total_revisoes += quantidade
                if status == STATUS_REPROVADA:
                    reprovadas = quantidade
                elif status == STATUS_APROVADA:
                    aprovadas = quantidade

        # Tempo de resposta: quanto o fornecedor demorou para mover o que
        # estava com ele. Só as passagens que ELE encerrou entram — o tempo em
        # que o documento esteve com a contratante não é responsabilidade dele.
        tempos = [
            horas for _, _, quem, horas in _tempos_em_atividade(db, ids)
            if quem in usuarios
        ]

        pendentes = 0
        if ids:
            pendentes = db.query(DocumentComment).filter(
                DocumentComment.documento_id.in_(ids),
                DocumentComment.excluido_em.is_(None),
                DocumentComment.status.in_([str(s) for s in STATUS_PENDENTES]),
            ).count()

        com_desfecho = aprovadas + reprovadas
        painel.append({
            "organizacao_id": org.id,
            "organizacao": org.nome,
            "tipo": org.tipo,
            "documentos": len(docs),
            "entregues": entregues,
            "atrasados": atrasados,
            # None, não 0: sem revisão com desfecho não há taxa a informar.
            "taxa_reprovacao": percentual(reprovadas, com_desfecho),
            "revisoes_com_desfecho": com_desfecho,
            "tempo_resposta_dias": media([h / 24 for h in tempos]),
            "amostra_resposta": len(tempos),
            "revisoes": total_revisoes,
            "comentarios_pendentes": pendentes,
        })

    return painel


def _linha_vazia(org) -> dict:
    """Organização sem usuário: tudo None, nada zero.

    Zero diria "entregou nada, atrasou nada, nunca foi reprovado" — três
    afirmações sobre quem nem chegou a usar o sistema.
    """
    return {
        "organizacao_id": org.id, "organizacao": org.nome, "tipo": org.tipo,
        "documentos": 0, "entregues": 0, "atrasados": 0,
        "taxa_reprovacao": None, "revisoes_com_desfecho": 0,
        "tempo_resposta_dias": None, "amostra_resposta": 0,
        "revisoes": 0, "comentarios_pendentes": 0,
    }


__all__ = [
    "cards_operacionais", "graficos_operacionais",
    "indicadores_engenharia", "curva_planejado_realizado",
    "painel_fornecedores",
]
