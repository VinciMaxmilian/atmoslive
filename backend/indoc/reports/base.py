"""O contrato do relatório (FASE 44).

## Um relatório é DADO, não uma rota

Cada relatório declara **o que tem** (colunas, filtros) e **como buscar** (uma
função). Os renderizadores — CSV, XLSX, PDF — são genéricos e não sabem de qual
relatório vieram os dados. Acrescentar um relatório é acrescentar uma
definição, não um endpoint com três formatos escritos à mão.

É isso que a FASE 44 chama de *framework*: se cada relatório trouxesse o seu
próprio endpoint, "exportar em PDF" viraria trabalho repetido sete vezes, e no
oitavo alguém esqueceria de filtrar pela ACL.

## Os três formatos saem da MESMA consulta

`Tabela` é o resultado intermediário. CSV, XLSX e PDF são três leituras dela.
Três caminhos de consulta independentes seriam três chances de o PDF discordar
do que está na tela — e é exatamente o PDF que vai para fora da empresa.

## A ACL vale aqui como em qualquer leitura

Toda consulta recebe o `PermissionService` e filtra pelo que o usuário pode
ler. Um relatório que ignorasse a ACL seria o caminho mais curto para tirar da
base o que a tela não mostra.
"""
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

# Teto de linhas por relatório. Um relatório é um documento que alguém vai
# ler, não um dump: acima disso o caminho certo é a API com paginação.
LIMITE_LINHAS = 20_000


@dataclass(frozen=True)
class Coluna:
    """Uma coluna do relatório.

    `tipo` orienta o alinhamento e o formato de célula no XLSX e a largura no
    PDF. Não converte valor: a conversão é do renderizador, para que o mesmo
    dado saia igual nos três formatos.
    """

    chave: str
    rotulo: str
    tipo: str = "texto"  # texto | numero | data | datahora | booleano
    largura: Optional[int] = None


@dataclass
class Tabela:
    """O resultado intermediário que os renderizadores consomem."""

    titulo: str
    colunas: list[Coluna]
    linhas: list[dict[str, Any]]
    subtitulo: Optional[str] = None
    # Pares rótulo/valor impressos no cabeçalho: filtros aplicados, período,
    # quem emitiu. Sem isso um PDF circulando por e-mail não diz de onde veio.
    contexto: list[tuple[str, str]] = field(default_factory=list)
    truncada: bool = False

    @property
    def total(self) -> int:
        return len(self.linhas)


@dataclass(frozen=True)
class Filtro:
    """Um parâmetro aceito pelo relatório. Serve ao catálogo e à UI."""

    nome: str
    rotulo: str
    tipo: str = "texto"  # texto | numero | data | booleano | projeto | usuario
    obrigatorio: bool = False


@dataclass(frozen=True)
class Relatorio:
    """A definição. `consultar` recebe (db, perms, filtros) e devolve Tabela."""

    chave: str
    nome: str
    descricao: str
    consultar: Callable[..., Tabela]
    filtros: tuple[Filtro, ...] = ()
    # Formatos oferecidos. Todos suportam os três; a tupla existe para o caso
    # de um relatório que só faça sentido impresso.
    formatos: tuple[str, ...] = ("csv", "xlsx", "pdf")
    # Orientação sugerida do PDF. Uma tabela larga em retrato fica ilegível.
    paisagem: bool = True


FORMATOS = ("csv", "xlsx", "pdf")

TIPOS_MIME = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
}


def texto_de(valor: Any, tipo: str = "texto") -> str:
    """Valor como texto, igual nos três formatos.

    Centralizado de propósito: se cada renderizador formatasse data do seu
    jeito, o CSV e o PDF do mesmo relatório mostrariam datas diferentes.
    """
    if valor is None:
        return ""
    if tipo == "booleano" or isinstance(valor, bool):
        return "Sim" if valor else "Não"
    if isinstance(valor, datetime):
        return valor.strftime("%d/%m/%Y %H:%M")
    if isinstance(valor, date):
        return valor.strftime("%d/%m/%Y")
    if isinstance(valor, Decimal):
        return f"{valor:.2f}".replace(".", ",")
    if isinstance(valor, float):
        return f"{valor:.2f}".replace(".", ",")
    return str(valor)


__all__ = [
    "Coluna", "Tabela", "Filtro", "Relatorio",
    "FORMATOS", "TIPOS_MIME", "LIMITE_LINHAS", "texto_de",
]
