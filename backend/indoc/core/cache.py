"""Cache seletivo (FASE 63).

Só para leitura GLOBAL — o mesmo resultado para qualquer usuário autenticado
(catálogos: taxonomias, campos sistêmicos…). Nada que passe pela ACL entra
aqui: guardar o resultado filtrado de um usuário e servi-lo a outro é
vazamento, e guardar por usuário multiplicaria o cache sem ganho.

Invalidação por **geração**: cada prefixo tem um número; `invalidar(prefixo)`
o incrementa e todas as chaves antigas viram lixo que expira sozinho. Não há
varredura de chaves.

Backends (`CACHE_BACKEND`):
- `memoria` (padrão) — por processo. Com vários processos, a invalidação de um
  não chega aos outros: o TTL curto limita a defasagem;
- `redis` — compartilhado entre API e workers; invalidação imediata em todos;
- `nenhum` — desliga (testes, depuração).
"""
from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from typing import Any

import config

logger = logging.getLogger("indoc.cache")

PREFIXO = "indoc:cache"


class _Memoria:
    def __init__(self):
        self._dados: dict[str, tuple[float, Any]] = {}
        self._trava = threading.Lock()

    def ler(self, chave: str):
        with self._trava:
            item = self._dados.get(chave)
            if item is None:
                return None
            expira, valor = item
            if expira < time.monotonic():
                del self._dados[chave]
                return None
            return valor

    def gravar(self, chave: str, valor, ttl: int) -> None:
        with self._trava:
            if len(self._dados) > 10_000:  # teto contra crescimento sem fim
                agora = time.monotonic()
                self._dados = {k: v for k, v in self._dados.items() if v[0] >= agora}
            self._dados[chave] = (time.monotonic() + ttl, valor)

    def incrementar(self, chave: str) -> int:
        with self._trava:
            atual = (self._dados.get(chave) or (0, 0))[1] + 1
            self._dados[chave] = (float("inf"), atual)
            return atual

    def geracao(self, chave: str) -> int:
        with self._trava:
            return (self._dados.get(chave) or (0, 0))[1]

    def limpar(self) -> None:
        with self._trava:
            self._dados.clear()


class _Redis:
    def __init__(self, url: str):
        import redis

        self.r = redis.Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1)

    def ler(self, chave: str):
        bruto = self.r.get(chave)
        return None if bruto is None else json.loads(bruto)

    def gravar(self, chave: str, valor, ttl: int) -> None:
        self.r.set(chave, json.dumps(valor, default=str), ex=ttl)

    def incrementar(self, chave: str) -> int:
        return int(self.r.incr(chave))

    def geracao(self, chave: str) -> int:
        return int(self.r.get(chave) or 0)

    def limpar(self) -> None:  # pragma: no cover - só testes usam
        for k in self.r.scan_iter(f"{PREFIXO}:*"):
            self.r.delete(k)


_backend = None
_tipo = None


def _obter_backend():
    global _backend, _tipo
    tipo = config.CACHE_BACKEND
    if tipo != _tipo:
        _tipo = tipo
        _backend = (_Memoria() if tipo == "memoria"
                    else _Redis(config.REDIS_URL) if tipo == "redis" else None)
    return _backend


def obter(prefixo: str, chave: str, produtor: Callable[[], Any], ttl: int | None = None):
    """Valor em cache ou `produtor()`. O valor precisa ser serializável em JSON
    (para servir igual nos dois backends) — devolva dicts/listas, não ORM."""
    b = _obter_backend()
    if b is None:
        return produtor()
    try:
        completa = f"{PREFIXO}:{prefixo}:g{b.geracao(f'{PREFIXO}:{prefixo}:geracao')}:{chave}"
        valor = b.ler(completa)
        if valor is not None:
            return valor
    except Exception:
        # Cache fora do ar degrada para "sem cache", nunca para erro.
        logger.warning("Cache indisponível; seguindo sem cache", exc_info=True)
        return produtor()
    valor = produtor()
    try:
        b.gravar(completa, valor, ttl or config.CACHE_TTL_SEGUNDOS)
    except Exception:
        logger.warning("Falha ao gravar no cache", exc_info=True)
    return valor


def invalidar(prefixo: str) -> None:
    b = _obter_backend()
    if b is None:
        return
    try:
        b.incrementar(f"{PREFIXO}:{prefixo}:geracao")
    except Exception:
        logger.warning("Falha ao invalidar o cache %s", prefixo, exc_info=True)


def invalidar_ao_alterar(prefixo: str, *classes) -> None:
    """Invalida `prefixo` em todo commit que criar, alterar ou remover uma
    instância das `classes` — venha a escrita do router, de uma importação ou
    de um script. Depender de cada chamador lembrar de invalidar é o jeito
    clássico de servir catálogo velho."""
    from sqlalchemy import event
    from sqlalchemy.orm import Session

    @event.listens_for(Session, "after_flush")
    def _marcar(session, _ctx):
        if any(isinstance(o, classes)
               for o in (*session.new, *session.dirty, *session.deleted)):
            session.info.setdefault("cache_invalidar", set()).add(prefixo)

    @event.listens_for(Session, "after_commit")
    def _invalidar(session):
        for p in session.info.pop("cache_invalidar", ()):
            invalidar(p)

    @event.listens_for(Session, "after_rollback")
    def _descartar(session):
        session.info.pop("cache_invalidar", None)


def limpar() -> None:
    """Esvazia tudo (testes)."""
    b = _obter_backend()
    if b is not None:
        b.limpar()
