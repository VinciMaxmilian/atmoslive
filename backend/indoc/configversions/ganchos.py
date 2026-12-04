"""Eventos do ORM que gravam as versões de configuração (FASE 82).

Mesma ideia de `cache.invalidar_ao_alterar`: em vez de cada router lembrar de
chamar "versionar" depois de mexer num fluxo — e o dia em que um esquecer é o
dia em que a restauração volta para um estado errado —, o commit percebe
sozinho quais configurações mudaram:

1. `after_flush` anota (escopo, chave) de cada linha monitorada criada,
   alterada ou removida;
2. `before_commit` força o flush do que falta, fotografa cada escopo anotado e
   adiciona a versão — que entra na MESMA transação da alteração. Ou as duas
   ficam, ou nenhuma;
3. `before_flush` amarra cada `HistoricoWorkflow` novo à versão vigente do
   fluxo (o histórico diz sob qual configuração a transição aconteceu).

Falha ao fotografar não derruba a operação de negócio (mesma postura da
auditoria): vai para o log e o commit segue sem a versão.
"""
import logging

from sqlalchemy import event
from sqlalchemy.orm import Session

logger = logging.getLogger("indoc.configversoes")

_PENDENTES = "cv_pendentes"
_GRAVANDO = "cv_gravando"
_LIMPAR = ("cv_pendentes", "cv_novas", "cv_origem", "cv_gravando")


@event.listens_for(Session, "after_flush")
def _anotar(session, _ctx):
    novos, alterados, removidos = session.new, session.dirty, session.deleted
    if not (novos or alterados or removidos):
        return
    from indoc.configversions import escopos

    indice = escopos.indice()
    for obj in (*novos, *alterados, *removidos):
        registros = indice.get(type(obj))
        if not registros:
            continue
        if obj in alterados and not session.is_modified(obj, include_collections=False):
            continue
        for escopo, chaves_de in registros:
            try:
                chaves = chaves_de(session, obj)
            except Exception:
                logger.warning("Não foi possível identificar o escopo %s de %r", escopo.nome, obj,
                               exc_info=True)
                continue
            for chave in chaves:
                if chave is not None:
                    session.info.setdefault(_PENDENTES, set()).add((escopo.nome, int(chave)))


@event.listens_for(Session, "before_commit")
def _versionar(session):
    if session.info.get(_GRAVANDO):
        return
    if session.new or session.dirty or session.deleted:
        session.flush()
    pendentes = session.info.pop(_PENDENTES, None)
    if not pendentes:
        return
    from indoc.configversions import service

    session.info[_GRAVANDO] = True
    try:
        for nome, chave in sorted(pendentes):
            try:
                service.registrar_versao(session, nome, chave)
            except Exception:
                logger.exception("Falha ao versionar a configuração %s/%s", nome, chave)
    finally:
        session.info.pop(_GRAVANDO, None)


@event.listens_for(Session, "before_flush")
def _vincular_historico(session, _ctx, _instancias):
    from indoc.workflow.models import Atividade, HistoricoWorkflow

    novos = [o for o in session.new
             if isinstance(o, HistoricoWorkflow) and o.versao_config_id is None
             and o.versao_config is None]
    if not novos:
        return
    from indoc.configversions import service

    with session.no_autoflush:
        for hist in novos:
            try:
                destino = hist.atividade_destino or session.get(Atividade, hist.atividade_destino_id)
                if destino is not None and destino.fluxo_id is not None:
                    hist.versao_config = service.vigente(session, "fluxo", destino.fluxo_id)
            except Exception:
                logger.warning("Histórico de workflow sem versão de fluxo", exc_info=True)


def _limpar(session, *_):
    for k in _LIMPAR:
        session.info.pop(k, None)


event.listen(Session, "after_commit", _limpar)
event.listen(Session, "after_rollback", _limpar)
