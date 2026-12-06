"""Mapa e rota: geocodificação com cache e ordem de visitas.

- Geocodificação: Nominatim (OpenStreetMap) com consulta estruturada e
  cache no banco (`Geocodigo`); respeita o intervalo mínimo entre chamadas.
  Substituível nos testes por `definir_geocodificador`.
- Rota: problema do caixeiro-viajante resolvido por vizinho mais próximo +
  melhoria 2-opt. Para até algumas dezenas de paradas por dia isso fica a
  poucos por cento do ótimo e roda em milissegundos, sem serviço externo.
  Distâncias: OSRM (pela rua) quando `OSRM_URL` está configurado; senão,
  linha reta × fator urbano.
"""
import logging
import math
import threading
import time
from typing import Callable, Optional

import httpx
from sqlalchemy.orm import Session

import config
from atmos.comercial.models import Geocodigo

logger = logging.getLogger("atmos.comercial.geo")

Coord = tuple[float, float]

_forcado: Optional[Callable[[dict], Optional[Coord]]] = None
_trava = threading.Lock()
_ultima_chamada = 0.0


def definir_geocodificador(func: Optional[Callable[[dict], Optional[Coord]]]) -> None:
    """Testes: func(endereco_dict) -> (lat, lon) | None."""
    global _forcado
    _forcado = func


def _chave(e: dict) -> str:
    partes = [e.get("logradouro"), e.get("numero"), e.get("bairro"), e.get("cidade"), e.get("uf"), e.get("cep")]
    return "|".join((p or "").strip().lower() for p in partes)[:400]


def _nominatim(e: dict) -> Optional[Coord]:
    global _ultima_chamada
    consultas = []
    rua = " ".join(x for x in (e.get("numero"), e.get("logradouro")) if x)
    if rua and e.get("cidade"):
        consultas.append({"street": rua, "city": e["cidade"], "state": e.get("uf") or "", "country": "Brasil"})
    if e.get("cep"):
        cep = e["cep"]
        consultas.append({"postalcode": f"{cep[:5]}-{cep[5:]}" if len(cep) == 8 else cep, "country": "Brasil"})
    if e.get("cidade"):
        consultas.append({"city": e["cidade"], "state": e.get("uf") or "", "country": "Brasil"})
    for q in consultas:
        with _trava:
            espera = config.GEO_INTERVALO_SEGUNDOS - (time.monotonic() - _ultima_chamada)
            if espera > 0:
                time.sleep(espera)
            _ultima_chamada = time.monotonic()
            try:
                r = httpx.get(f"{config.NOMINATIM_URL}/search", params={**q, "format": "json", "limit": 1},
                              headers={"User-Agent": config.GEO_USER_AGENT}, timeout=20)
            except httpx.HTTPError:
                logger.warning("Nominatim indisponível")
                return None
        if r.status_code == 200 and r.json():
            item = r.json()[0]
            return float(item["lat"]), float(item["lon"])
    return None


def geocodificar(db: Session, endereco: dict) -> Optional[Coord]:
    chave = _chave(endereco)
    if not chave.strip("|"):
        return None
    cache = db.get(Geocodigo, chave)
    if cache is not None:
        return (cache.lat, cache.lon) if cache.lat is not None else None
    if _forcado is not None:
        coord, fonte = _forcado(endereco), "teste"
    elif config.GEOCODIFICADOR == "nominatim":
        coord, fonte = _nominatim(endereco), "nominatim"
    else:
        return None
    db.add(Geocodigo(chave=chave, lat=coord[0] if coord else None, lon=coord[1] if coord else None, fonte=fonte))
    db.commit()
    return coord


def haversine_km(a: Coord, b: Coord) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def matriz_distancias(pontos: list[Coord]) -> tuple[list[list[float]], str]:
    """Matriz de km entre todos os pontos (OSRM se configurado)."""
    if config.OSRM_URL and len(pontos) > 1:
        try:
            coords = ";".join(f"{lon},{lat}" for lat, lon in pontos)
            r = httpx.get(f"{config.OSRM_URL}/table/v1/driving/{coords}", params={"annotations": "distance"}, timeout=30)
            dados = r.json()
            if r.status_code == 200 and dados.get("distances"):
                return [[(d or 0) / 1000 for d in linha] for linha in dados["distances"]], "osrm"
        except (httpx.HTTPError, ValueError):
            logger.warning("OSRM indisponível; usando linha reta")
    f = config.FATOR_DISTANCIA_URBANA
    return [[haversine_km(a, b) * f for b in pontos] for a in pontos], "linha_reta"


def _custo(ordem: list[int], d: list[list[float]], volta: bool) -> float:
    total = sum(d[ordem[i]][ordem[i + 1]] for i in range(len(ordem) - 1))
    return total + (d[ordem[-1]][ordem[0]] if volta and len(ordem) > 1 else 0)


def otimizar(d: list[list[float]], volta: bool = True) -> list[int]:
    """Ordem de visita começando no índice 0 (a origem). Vizinho mais próximo + 2-opt."""
    n = len(d)
    if n <= 2:
        return list(range(n))
    ordem, livres = [0], set(range(1, n))
    while livres:
        atual = ordem[-1]
        prox = min(livres, key=lambda j: d[atual][j])
        ordem.append(prox)
        livres.remove(prox)
    melhorou = True
    while melhorou:
        melhorou = False
        for i in range(1, n - 1):
            for k in range(i + 1, n):
                nova = ordem[:i] + ordem[i:k + 1][::-1] + ordem[k + 1:]
                if _custo(nova, d, volta) + 1e-9 < _custo(ordem, d, volta):
                    ordem, melhorou = nova, True
    return ordem
