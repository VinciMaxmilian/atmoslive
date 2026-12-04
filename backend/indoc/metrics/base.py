"""O contrato do indicador (FASES 41–43).

## Um indicador é calculado num lugar só

O dashboard é uma **vista**. Se ele recalculasse "documentos atrasados" com a
sua própria query, o número da tela inicial divergiria do da LD e do do
relatório — e os três continuariam parecendo certos. A conta mora em
`indoc/metrics/service.py`, e o dashboard, o relatório e a futura biblioteca
de KPIs (FASE 85) leem dali.

## `valor=None` não é zero

Um indicador sem denominador — taxa de reprovação sem nenhuma submissão, atraso
médio sem nenhum atrasado — vale **None**, nunca 0.

Mostrar "0% de reprovação" para um fornecedor que nunca entregou nada é uma
mentira que alimenta decisão. É a mesma regra do avanço documental da FASE 20:
sem peso configurado, avanço nulo; não se inventa número.
"""
from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class Indicador:
    """Um número, com a unidade e o que ele conta.

    `amostra` é quantos registros entraram na conta. Uma média sobre três
    documentos e uma sobre trezentas são números muito diferentes, e sem a
    amostra ao lado ninguém sabe qual está lendo.
    """

    chave: str
    nome: str
    valor: Optional[float]
    unidade: str = ""          # "", "%", "dias", "h"
    amostra: Optional[int] = None
    detalhe: Optional[str] = None

    def como_dict(self) -> dict:
        return {
            "chave": self.chave, "nome": self.nome, "valor": self.valor,
            "unidade": self.unidade, "amostra": self.amostra,
            "detalhe": self.detalhe,
        }


@dataclass(frozen=True)
class Conjunto:
    """Uma linha/barra do gráfico."""

    nome: str
    valores: list[float]


@dataclass(frozen=True)
class Serie:
    """Um gráfico: rótulos no eixo e um ou mais conjuntos de valores.

    Um só formato para barra e para curva. Dois formatos obrigariam a UI a
    saber qual gráfico é qual — e a saber antes de receber os dados.
    """

    chave: str
    nome: str
    rotulos: list[str]
    conjuntos: list[Conjunto] = field(default_factory=list)
    tipo: str = "barra"        # barra | linha
    detalhe: Optional[str] = None

    def como_dict(self) -> dict:
        return {
            "chave": self.chave, "nome": self.nome, "tipo": self.tipo,
            "rotulos": self.rotulos,
            "conjuntos": [{"nome": c.nome, "valores": c.valores} for c in self.conjuntos],
            "detalhe": self.detalhe,
        }


# Teto de categorias num gráfico. Acima disso o gráfico não comunica nada, e a
# cauda vira "Outros" — somada, não descartada: um total que não bate com a
# base é pior que uma barra a mais.
MAX_CATEGORIAS = 12
ROTULO_OUTROS = "Outros"

# Teto de documentos varridos nas contas que precisam percorrer histórico.
# Um dashboard é uma leitura rápida, não um job de BI (FASE 84).
LIMITE_VARREDURA = 5_000


def media(valores: list[float]) -> Optional[float]:
    """Média, ou None se não houver amostra. Nunca zero por ausência."""
    if not valores:
        return None
    return round(sum(valores) / len(valores), 1)


def percentual(parte: int, total: int) -> Optional[float]:
    """Percentual, ou None se não houver denominador."""
    if not total:
        return None
    return round(100 * parte / total, 1)


def agrupar(contagens: dict[str, int], maximo: int = MAX_CATEGORIAS) -> tuple[list[str], list[float]]:
    """Ordena por quantidade e junta a cauda em 'Outros', sem perdê-la."""
    ordenado = sorted(contagens.items(), key=lambda par: (-par[1], par[0]))
    if len(ordenado) <= maximo:
        return [nome for nome, _ in ordenado], [float(n) for _, n in ordenado]
    principais = ordenado[: maximo - 1]
    resto = sum(n for _, n in ordenado[maximo - 1:])
    rotulos = [nome for nome, _ in principais] + [ROTULO_OUTROS]
    valores = [float(n) for _, n in principais] + [float(resto)]
    return rotulos, valores


__all__ = [
    "Indicador", "Serie", "Conjunto",
    "media", "percentual", "agrupar",
    "MAX_CATEGORIAS", "ROTULO_OUTROS", "LIMITE_VARREDURA",
]
