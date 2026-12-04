"""Validação estrutural do fluxo (FASE 10).

O editor visual deixa desenhar qualquer coisa — e é por isso que a checagem
mora aqui, não no navegador. O plano é explícito: "não deixar regra crítica
somente no frontend". O mesmo diagnóstico serve à tela, a um script de
importação e a quem chamar a API diretamente.

## Erro × aviso

- **erro**: o motor NÃO consegue executar o que foi desenhado — um nó
  automático sem saída automática trava todo documento que chegar nele.
- **aviso**: executa, mas provavelmente não é o que se quis — um nó que nenhum
  caminho alcança, uma atividade sem saída.

Nenhum dos dois bloqueia a gravação. Um fluxo se constrói em passos, e recusar
o passo intermediário ("criei o nó, ainda vou ligar") tornaria o editor
inutilizável. O diagnóstico acompanha o fluxo e a tela o mostra o tempo todo.

## Por onde se entra num fluxo

O motor começa pelo nó de MENOR `ordem` (`tasks._atividade_inicial`), e
documentos também chegam por transições vindas de outros fluxos. Esses são os
pontos de entrada da análise de alcance — não o nó do tipo `inicio`, que é
rótulo. Um `inicio` que não é o primeiro por ordem é justamente um dos avisos.
"""
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import Optional

from indoc.workflow.tipos import ACAO_AUTOMATICA, NOS_AUTOMATICOS, NOS_FINAIS, TipoNo


@dataclass
class Problema:
    nivel: str          # "erro" | "aviso"
    codigo: str
    mensagem: str
    atividade_id: Optional[int] = None
    transicao_id: Optional[int] = None


def _ordem(a) -> tuple:
    return (a.ordem or 0, a.id)


def analisar(atividades: Iterable, transicoes: Iterable, externas: Iterable = ()) -> list[Problema]:
    """Diagnóstico de UM fluxo.

    `atividades`: os nós do fluxo. `transicoes`: as que SAEM desses nós.
    `externas`: transições de outros fluxos que CHEGAM aqui (contam como
    entrada para o alcance).
    """
    nos = sorted(atividades, key=_ordem)
    if not nos:
        return [Problema("aviso", "fluxo_vazio", "O fluxo não tem nenhum nó.")]

    ids = {a.id for a in nos}
    por_id = {a.id: a for a in nos}
    saidas: dict[int, list] = defaultdict(list)
    for t in transicoes:
        if t.atividade_origem_id in ids:
            saidas[t.atividade_origem_id].append(t)

    problemas: list[Problema] = []

    # ── início ──
    inicios = [a for a in nos if a.tipo == TipoNo.INICIO]
    if len(inicios) > 1:
        for a in inicios[1:]:
            problemas.append(Problema(
                "erro", "varios_inicios",
                f"'{a.nome}' é um segundo nó de início; um fluxo tem uma entrada.",
                atividade_id=a.id,
            ))
    if inicios and inicios[0].id != nos[0].id:
        problemas.append(Problema(
            "aviso", "inicio_fora_de_ordem",
            f"O motor começa por '{nos[0].nome}' (menor ordem), não pelo nó de "
            f"início '{inicios[0].nome}'. Ajuste a ordem.",
            atividade_id=inicios[0].id,
        ))

    # ── saídas por tipo de nó ──
    for a in nos:
        de_a = saidas.get(a.id, [])
        if a.tipo in NOS_FINAIS:
            if de_a:
                problemas.append(Problema(
                    "aviso", "fim_com_saida",
                    f"'{a.nome}' é um nó de fim, mas tem transições de saída — "
                    "o motor não as segue automaticamente.",
                    atividade_id=a.id,
                ))
            continue

        if not de_a:
            problemas.append(Problema(
                "aviso", "sem_saida",
                f"'{a.nome}' não tem transição de saída: o documento que chegar "
                "fica parado nele.",
                atividade_id=a.id,
            ))
            continue

        if a.tipo in NOS_AUTOMATICOS:
            automaticas = [t for t in de_a if t.acao == ACAO_AUTOMATICA]
            if not automaticas:
                problemas.append(Problema(
                    "erro", "automatico_sem_saida_automatica",
                    f"'{a.nome}' é atravessado pelo motor, mas nenhuma saída usa a "
                    f"ação '{ACAO_AUTOMATICA}'. Todo documento que chegar trava aqui.",
                    atividade_id=a.id,
                ))
            elif all(t.condicao_json for t in automaticas):
                problemas.append(Problema(
                    "aviso", "automatico_sem_padrao",
                    f"Todas as saídas de '{a.nome}' têm condição. Se nenhuma "
                    "bater, o documento para aqui — considere uma saída sem "
                    "condição, de prioridade mais baixa, como caminho padrão.",
                    atividade_id=a.id,
                ))

    # ── ciclo só de nós automáticos: o motor corta, mas o documento para ──
    grafo_auto = {
        a.id: [t.atividade_destino_id for t in saidas.get(a.id, [])
               if t.acao == ACAO_AUTOMATICA and t.atividade_destino_id in ids
               and por_id[t.atividade_destino_id].tipo in NOS_AUTOMATICOS]
        for a in nos if a.tipo in NOS_AUTOMATICOS
    }
    for no_ciclo in _nos_em_ciclo(grafo_auto):
        problemas.append(Problema(
            "erro", "ciclo_automatico",
            f"'{por_id[no_ciclo].nome}' está num ciclo de nós automáticos: o "
            "motor interrompe a caminhada e o documento fica parado.",
            atividade_id=no_ciclo,
        ))

    # ── alcance ──
    entradas = {nos[0].id} | {
        t.atividade_destino_id for t in externas if t.atividade_destino_id in ids
    }
    alcancados = set(entradas)
    fila = list(entradas)
    while fila:
        atual = fila.pop()
        for t in saidas.get(atual, []):
            if t.atividade_destino_id in ids and t.atividade_destino_id not in alcancados:
                alcancados.add(t.atividade_destino_id)
                fila.append(t.atividade_destino_id)
    for a in nos:
        if a.id not in alcancados:
            problemas.append(Problema(
                "aviso", "inalcancavel",
                f"Nenhum caminho leva a '{a.nome}' a partir da entrada do fluxo.",
                atividade_id=a.id,
            ))

    return problemas


def _nos_em_ciclo(grafo: dict[int, list[int]]) -> list[int]:
    """Nós que participam de algum ciclo (Tarjan simplificado por DFS)."""
    em_ciclo: set[int] = set()
    estado: dict[int, int] = {}   # 1 = visitando, 2 = concluído
    pilha: list[int] = []

    def visitar(n: int) -> None:
        estado[n] = 1
        pilha.append(n)
        for m in grafo.get(n, []):
            if estado.get(m) == 1:
                em_ciclo.update(pilha[pilha.index(m):])
            elif m not in estado:
                visitar(m)
        pilha.pop()
        estado[n] = 2

    for n in grafo:
        if n not in estado:
            visitar(n)
    return sorted(em_ciclo)


def como_dict(problemas: list[Problema]) -> list[dict]:
    return [asdict(p) for p in problemas]


__all__ = ["Problema", "analisar", "como_dict"]
