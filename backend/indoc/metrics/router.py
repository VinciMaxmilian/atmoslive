"""Dashboards (FASES 41, 42 e 43).

Os três endpoints são **vistas**: montam a resposta a partir de
`indoc/metrics/service.py` e não fazem conta nenhuma. É o que impede o número
do painel de divergir do da LD e do do relatório.

Todos respeitam a ACL do usuário. Um dashboard que somasse a base inteira seria
a forma mais discreta de contar a alguém quantos documentos existem num projeto
que ele não pode abrir.
"""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from auth import get_current_user
from database import get_db
from indoc.metrics import service
from indoc.permissions.deps import get_permissions
from indoc.permissions.service import PermissionService
from indoc.users.models import User

router = APIRouter(prefix="/dashboards", tags=["dashboards"])


def _filtros(projeto_id, disciplina_id, de, ate, organizacao_id=None) -> dict:
    return {
        chave: valor
        for chave, valor in {
            "projeto_id": projeto_id, "disciplina_id": disciplina_id,
            "de": de, "ate": ate, "organizacao_id": organizacao_id,
        }.items()
        if valor is not None
    }


@router.get("/operacional")
def operacional(
    projeto_id: Optional[int] = None,
    disciplina_id: Optional[int] = None,
    de: Optional[date] = None,
    ate: Optional[date] = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    perms: PermissionService = Depends(get_permissions),
):
    """FASE 41: oito cards e cinco gráficos.

    "Minhas tarefas" sai da mesma consulta da caixa de entrada — um segundo
    cálculo daria um badge que discorda da própria lista que ele aponta.
    """
    filtros = _filtros(projeto_id, disciplina_id, de, ate)
    return {
        "cards": [i.como_dict() for i in
                  service.cards_operacionais(db, perms, user, filtros)],
        "graficos": [s.como_dict() for s in
                     service.graficos_operacionais(db, perms, filtros)],
    }


@router.get("/engenharia")
def engenharia(
    projeto_id: Optional[int] = None,
    disciplina_id: Optional[int] = None,
    de: Optional[date] = None,
    ate: Optional[date] = None,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """FASE 42: os oito indicadores e a curva planejado × realizado.

    Indicador sem amostra vale `null`, não zero. "Atraso médio: 0 dias" num
    projeto sem nenhum atrasado é uma afirmação falsa sobre o projeto.
    """
    filtros = _filtros(projeto_id, disciplina_id, de, ate)
    return {
        "indicadores": [i.como_dict() for i in
                        service.indicadores_engenharia(db, perms, filtros)],
        "curva": service.curva_planejado_realizado(db, perms, filtros).como_dict(),
    }


@router.get("/fornecedores")
def fornecedores(
    organizacao_id: Optional[int] = None,
    projeto_id: Optional[int] = None,
    de: Optional[date] = None,
    ate: Optional[date] = None,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """FASE 43: uma linha por organização externa.

    O plano é explícito em não transformar esses números em julgamento do
    fornecedor, então a resposta **não** traz nota, conceito, ranking nem
    semáforo — só contagens e médias, cada uma com a sua amostra ao lado. A
    leitura é de quem tem o contrato na mão.

    O aviso vai junto na resposta para que a UI não precise decidir sozinha se
    o mostra.
    """
    filtros = _filtros(None, None, de, ate, organizacao_id)
    if projeto_id is not None:
        filtros["projeto_id"] = projeto_id
    return {
        "organizacoes": service.painel_fornecedores(db, perms, filtros),
        "aviso": (
            "Números de entrega e prazo. Não constituem avaliação do "
            "fornecedor: a amostra de cada um está ao lado, e a leitura "
            "depende do contrato."
        ),
    }


# ────────────────────────── FASE 85 — biblioteca de KPIs ──────────────────────────

@router.get("/kpis")
def kpis_catalogo(_: PermissionService = Depends(get_permissions)):
    """O que cada KPI mede, em que unidade e sobre qual data o período filtra."""
    from indoc.metrics import kpis

    return {"kpis": [k.como_dict() for k in kpis.CATALOGO]}


@router.get("/kpis/valores")
def kpis_valores(
    chaves: Optional[list[str]] = Query(None),
    projeto_id: Optional[int] = None,
    disciplina_id: Optional[int] = None,
    de: Optional[date] = None,
    ate: Optional[date] = None,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    from indoc.metrics import kpis

    desconhecidas = [c for c in (chaves or []) if c not in kpis.POR_CHAVE]
    if desconhecidas:
        raise HTTPException(400, f"KPIs desconhecidos: {desconhecidas}")
    if de and ate and de > ate:
        raise HTTPException(400, "'de' depois de 'ate'")
    filtros = _filtros(projeto_id, disciplina_id, None, None)
    p = kpis.periodo(de, ate)
    return {"de": p.de, "ate": p.ate,
            "kpis": kpis.calcular(db, perms, chaves, filtros, p)}


@router.get("/kpis/{chave}/serie")
def kpi_serie(
    chave: str,
    projeto_id: Optional[int] = None,
    disciplina_id: Optional[int] = None,
    de: Optional[date] = None,
    ate: Optional[date] = None,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    from indoc.metrics import kpis

    if chave not in kpis.POR_CHAVE:
        raise HTTPException(404, "KPI desconhecido")
    filtros = _filtros(projeto_id, disciplina_id, None, None)
    return kpis.serie(db, perms, chave, filtros, de, ate).como_dict()


@router.get("/indicadores")
def catalogo(_: PermissionService = Depends(get_permissions)):
    """O que cada indicador significa.

    Existe para que a UI não guarde a definição em texto fixo: no dia em que a
    regra de "atraso médio" mudar, muda aqui e a tela acompanha.
    """
    return {
        "indicadores": [
            {"chave": "avanco", "nome": "Avanço documental",
             "definicao": "Média do avanço por documento, a partir dos pesos "
                          "configurados por atividade ou status. Documento sem "
                          "peso não entra na conta."},
            {"chave": "atraso_medio", "nome": "Atraso médio",
             "definicao": "Média de dias de atraso SÓ entre os atrasados. "
                          "Incluir os no prazo diluiria o número."},
            {"chave": "revisao_media", "nome": "Revisão média",
             "definicao": "Média do número da revisão atual (1-based)."},
            {"chave": "turnaround", "nome": "Turnaround",
             "definicao": "Tempo médio de permanência numa atividade, do "
                          "histórico de workflow. Não depende de SLA "
                          "configurado."},
            {"chave": "backlog", "nome": "Backlog",
             "definicao": "Documentos parados em alguma atividade."},
            {"chave": "primeira_submissao", "nome": "Aprovação na primeira submissão",
             "definicao": "Entre as revisões 1 que já tiveram desfecho, a "
                          "proporção aprovada. As ainda em análise ficam de "
                          "fora."},
            {"chave": "taxa_reprovacao", "nome": "Taxa de reprovação",
             "definicao": "Revisões reprovadas sobre revisões com desfecho. "
                          "Sem desfecho, não há taxa — vale nulo, não zero."},
            {"chave": "tempo_resposta_dias", "nome": "Tempo médio de resposta",
             "definicao": "Quanto o fornecedor demorou para mover o que estava "
                          "com ele. O tempo em que o documento esteve com a "
                          "contratante não entra."},
        ]
    }


__all__ = ["router"]
