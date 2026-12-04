"""Consulta das feature flags (FASE 96).

`ativa(db, chave, usuario)` é chamada em caminho quente (guard de router, a
cada requisição de IA/assinatura/portal), então o estado de TODAS as flags é
lido de uma vez e fica no cache seletivo da FASE 63 — é leitura global, igual
para qualquer usuário, que é exatamente o que aquele cache aceita. A
avaliação do público (grupos/perfis do usuário) acontece depois, fora do
cache, e só consulta o banco quando a flag tem público restrito.

Qualquer commit que crie, altere ou remova uma `FeatureFlag` invalida o cache
(`cache.invalidar_ao_alterar`) — venha do router, de uma restauração de versão
(FASE 82) ou de um script.
"""
from typing import Optional

from sqlalchemy.orm import Session

from indoc.core import cache
from indoc.flags.catalogo import CATALOGO
from indoc.flags.models import FeatureFlag

CACHE = "flags"
cache.invalidar_ao_alterar(CACHE, FeatureFlag)


def _ids(valor) -> list[int]:
    """Lista de ids saneada — o JSON pode ter vindo de qualquer lugar."""
    if not isinstance(valor, list):
        return []
    saida = []
    for v in valor:
        try:
            saida.append(int(v))
        except (TypeError, ValueError):
            continue
    return sorted(set(saida))


def _ler_estado(db: Session) -> dict:
    return {
        f.chave: {
            "habilitada": bool(f.habilitada),
            "perfis": _ids(f.perfis_json),
            "grupos": _ids(f.grupos_json),
            "usuarios": _ids(f.usuarios_json),
        }
        for f in db.query(FeatureFlag).all()
    }


def estado(db: Session) -> dict:
    """Estado gravado de todas as flags (sem as que nunca foram mexidas)."""
    return cache.obter(CACHE, "estado", lambda: _ler_estado(db))


def _restrita(item: dict) -> bool:
    return bool(item["perfis"] or item["grupos"] or item["usuarios"])


def _no_publico(db: Session, item: dict, usuario) -> bool:
    from indoc.permissions.models import UsuarioGrupo, UsuarioPerfil

    if usuario.id in item["usuarios"]:
        return True
    if item["grupos"] and db.query(UsuarioGrupo.id).filter(
        UsuarioGrupo.usuario_id == usuario.id, UsuarioGrupo.grupo_id.in_(item["grupos"])
    ).first():
        return True
    return bool(item["perfis"] and db.query(UsuarioPerfil.id).filter(
        UsuarioPerfil.usuario_id == usuario.id, UsuarioPerfil.perfil_id.in_(item["perfis"])
    ).first())


def ativa(db: Session, chave: str, usuario=None, *, _estado: Optional[dict] = None) -> bool:
    """A funcionalidade está ligada (para este usuário, se informado)?

    Sem usuário — tarefa em segundo plano, como a extração com OCR — vale o
    liga/desliga da instalação: público restrito é recorte de pessoas, e não
    há pessoa ali. Chave fora do catálogo é tratada como ligada: o guard de
    uma flag que deixou de existir não pode derrubar a funcionalidade.
    """
    funcionalidade = CATALOGO.get(chave)
    if funcionalidade is None:
        return True
    item = (estado(db) if _estado is None else _estado).get(chave)
    if item is None:
        return funcionalidade.padrao
    if not item["habilitada"]:
        return False
    if usuario is None or not _restrita(item):
        return True
    return _no_publico(db, item, usuario)


def mapa(db: Session, usuario=None) -> dict[str, bool]:
    """Todas as flags do catálogo avaliadas para o usuário — o que o front lê."""
    atual = estado(db)
    return {chave: ativa(db, chave, usuario, _estado=atual) for chave in CATALOGO}


__all__ = ["CACHE", "ativa", "estado", "mapa"]
