"""Tarefas assíncronas dos módulos Atmos (mesmo Celery do núcleo)."""
import logging

from celery_app import celery_app
from database import SessionLocal

logger = logging.getLogger("atmos.tarefas")


@celery_app.task(name="atmos.atendimento.processar_mensagem")
def processar_mensagem(msg: dict) -> dict:
    """Mensagem recebida por webhook: decide e responde pelo mesmo canal."""
    from atmos.atendimento import canais, motor
    from atmos.plataforma import service as plataforma
    from atmos.plataforma.catalogo import ATENDIMENTO

    db = SessionLocal()
    try:
        if not plataforma.modulo_ativo(db, ATENDIMENTO):
            return {"acao": "modulo_inativo"}
        r = motor.receber(db, contato=msg["contato"], texto=msg.get("texto") or "",
                          canal=msg.get("canal") or "whatsapp", nome=msg.get("nome"),
                          midia_tipo=msg.get("midia_tipo"), id_externo=msg.get("id_externo"))
        canal = r.conversa.canal if r.conversa else msg.get("canal", "whatsapp")
        for texto in r.respostas:
            canais.enviar_texto(msg["contato"], texto, canal)
        return {"acao": r.acao, "conversa_id": r.conversa.id if r.conversa else None}
    finally:
        db.close()


@celery_app.task(name="atmos.atendimento.indexar_conhecimento")
def indexar_conhecimento(base_id: int) -> bool:
    from atmos.atendimento import conhecimento
    from atmos.atendimento.models import BaseConhecimento

    db = SessionLocal()
    try:
        b = db.get(BaseConhecimento, base_id)
        if b is None:
            return False
        conhecimento.indexar(db, b)
        return True
    finally:
        db.close()


@celery_app.task(name="atmos.atendimento.varrer")
def varrer_atendimento() -> dict:
    from atmos.atendimento import motor
    from atmos.plataforma import service as plataforma
    from atmos.plataforma.catalogo import ATENDIMENTO

    db = SessionLocal()
    try:
        if not plataforma.modulo_ativo(db, ATENDIMENTO):
            return {}
        return motor.varrer(db)
    finally:
        db.close()


@celery_app.task(name="atmos.pessoas.varrer_vencimentos")
def varrer_vencimentos() -> dict:
    from atmos.integracoes import vencimentos

    db = SessionLocal()
    try:
        return vencimentos.varrer(db)
    finally:
        db.close()


@celery_app.task(name="atmos.plataforma.medir_uso")
def medir_uso() -> int:
    from atmos.plataforma import service as plataforma

    db = SessionLocal()
    try:
        return len(plataforma.registrar_uso_mensal(db))
    finally:
        db.close()


@celery_app.task(name="atmos.comercial.importar_base_receita")
def importar_base_receita(params: dict) -> dict:
    """Baixa (se pedido) e importa os dados abertos do CNPJ para a região escolhida."""
    from pathlib import Path

    import config
    from atmos.comercial import receita

    pasta = Path(config.RECEITA_PASTA)
    competencia = params.get("competencia")
    if params.get("baixar", True):
        competencia, _ = receita.baixar(pasta, competencia)
    db = SessionLocal()
    try:
        imp = receita.importar_pasta(db, pasta, ufs={u.upper() for u in params["ufs"]},
                                     municipios=set(params.get("municipios") or []) or None,
                                     apenas_ativas=params.get("apenas_ativas", True), competencia=competencia)
        return {"status": imp.status, "gravados": imp.gravados}
    finally:
        db.close()
