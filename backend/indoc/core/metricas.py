"""Métricas no formato de exposição do Prometheus (FASE 62).

Implementação mínima e sem dependência: contadores e histogramas em memória,
por processo. Com vários processos do uvicorn/gunicorn cada um expõe o seu —
o Prometheus soma por `instance`, que é o modelo dele. Se um dia for preciso
agregar no próprio processo, troca-se por `prometheus_client` em modo
multiprocesso sem mudar quem registra.

Rótulos usam o **molde** da rota (`/documentos/{doc_id}`), nunca a URL
concreta: um id por série explodiria a cardinalidade.
"""
from __future__ import annotations

import threading
from bisect import bisect_left

# Segundos. Cobre do endpoint trivial ao upload grande.
FAIXAS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)

_trava = threading.Lock()
_contadores: dict[tuple[str, tuple], float] = {}
_histogramas: dict[tuple[str, tuple], list] = {}  # [contagens por faixa..., soma, total]
_ajuda: dict[str, tuple[str, str]] = {}


def _chave(nome: str, rotulos: dict) -> tuple[str, tuple]:
    return nome, tuple(sorted(rotulos.items()))


def contar(nome: str, ajuda: str, valor: float = 1.0, **rotulos) -> None:
    _ajuda.setdefault(nome, ("counter", ajuda))
    k = _chave(nome, rotulos)
    with _trava:
        _contadores[k] = _contadores.get(k, 0.0) + valor


def observar(nome: str, ajuda: str, valor: float, **rotulos) -> None:
    _ajuda.setdefault(nome, ("histogram", ajuda))
    k = _chave(nome, rotulos)
    with _trava:
        h = _histogramas.setdefault(k, [0] * len(FAIXAS) + [0.0, 0])
        i = bisect_left(FAIXAS, valor)
        if i < len(FAIXAS):
            h[i] += 1
        h[-2] += valor
        h[-1] += 1


def zerar() -> None:
    """Só para testes."""
    with _trava:
        _contadores.clear()
        _histogramas.clear()


def _escapar(valor) -> str:
    """Escape de valor de rótulo do formato de exposição: barra, aspas e quebra de linha."""
    return str(valor).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _rotulos(pares: tuple, extra: tuple = ()) -> str:
    todos = pares + extra
    if not todos:
        return ""
    return "{" + ",".join(f'{k}="{_escapar(v)}"' for k, v in todos) + "}"


def _fmt(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else repr(float(v))


def exportar(medidores: dict[str, tuple[str, list[tuple[dict, float]]]] | None = None) -> str:
    """Texto do `/metrics`. `medidores` são gauges calculados na hora da coleta:
    {nome: (ajuda, [(rótulos, valor), ...])}."""
    linhas: list[str] = []
    with _trava:
        contadores = dict(_contadores)
        histogramas = {k: list(v) for k, v in _histogramas.items()}

    for nome in sorted({k[0] for k in contadores}):
        linhas += [f"# HELP {nome} {_ajuda[nome][1]}", f"# TYPE {nome} counter"]
        for (n, pares), v in sorted(contadores.items()):
            if n == nome:
                linhas.append(f"{nome}{_rotulos(pares)} {_fmt(v)}")

    for nome in sorted({k[0] for k in histogramas}):
        linhas += [f"# HELP {nome} {_ajuda[nome][1]}", f"# TYPE {nome} histogram"]
        for (n, pares), h in sorted(histogramas.items()):
            if n != nome:
                continue
            acumulado = 0
            for faixa, qtd in zip(FAIXAS, h[: len(FAIXAS)], strict=True):
                acumulado += qtd
                linhas.append(f"{nome}_bucket{_rotulos(pares, (('le', faixa),))} {acumulado}")
            linhas.append(f"{nome}_bucket{_rotulos(pares, (('le', '+Inf'),))} {h[-1]}")
            linhas.append(f"{nome}_sum{_rotulos(pares)} {_fmt(h[-2])}")
            linhas.append(f"{nome}_count{_rotulos(pares)} {h[-1]}")

    for nome, (ajuda, valores) in sorted((medidores or {}).items()):
        linhas += [f"# HELP {nome} {ajuda}", f"# TYPE {nome} gauge"]
        for rotulos, v in valores:
            linhas.append(f"{nome}{_rotulos(tuple(sorted(rotulos.items())))} {_fmt(v)}")

    return "\n".join(linhas) + "\n"
