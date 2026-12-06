"""O painel único: um cartão por módulo ativo, mais os alertas que cruzam módulos."""
from sqlalchemy.orm import Session

from atmos.plataforma import service as plataforma
from atmos.plataforma.acesso import pode
from atmos.plataforma.catalogo import ATENDIMENTO, DOCUMENTOS, PESSOAS
from atmos.plataforma.permissoes import ATENDIMENTO_LER
from indoc.users.models import User


def montar(db: Session, user: User) -> dict:
    ativos = plataforma.modulos_ativos(db)
    cartoes: dict = {}
    alertas: list[dict] = []

    if DOCUMENTOS in ativos:
        from indoc.collab.models import Notification
        from indoc.documents.models import Documento
        from indoc.permissions.service import PermissionService, filtrar_por_projetos

        perms = PermissionService(db, user)
        q = filtrar_por_projetos(db.query(Documento), Documento.projeto_id, perms)
        cartoes[DOCUMENTOS] = {
            "documentos": q.count(),
            "comigo": q.filter(Documento.responsavel_id == user.id).count(),
            "notificacoes_nao_lidas": db.query(Notification).filter(
                Notification.usuario_id == user.id, Notification.estado == "nao_lida").count(),
        }

    if PESSOAS in ativos:
        from atmos.pessoas import escopo, service

        esc = escopo.calcular(db, user)
        if not esc.vazio:
            r = service.resumo_modulo(db, esc)
            cartoes[PESSOAS] = r
            if r["documentos_vencidos"]:
                alertas.append({"modulo": PESSOAS, "tipo": "documentos_vencidos",
                                "texto": f"{r['documentos_vencidos']} documento(s) de pessoas vencido(s)",
                                "link": "/pessoas/vencimentos"})
            if r["documentos_vencendo"]:
                alertas.append({"modulo": PESSOAS, "tipo": "documentos_vencendo",
                                "texto": f"{r['documentos_vencendo']} documento(s) vencendo em breve",
                                "link": "/pessoas/vencimentos"})

    if ATENDIMENTO in ativos and pode(db, user, ATENDIMENTO_LER):
        from atmos.atendimento.models import ESCALADA, Conversa, PedidoAtendimento

        escaladas = db.query(Conversa).filter(Conversa.status == ESCALADA).count()
        cartoes[ATENDIMENTO] = {
            "abertas": db.query(Conversa).filter(Conversa.status == "aberta").count(),
            "escaladas": escaladas,
            "pedidos_abertos": db.query(PedidoAtendimento).filter_by(status="aberto").count(),
        }
        if escaladas:
            alertas.append({"modulo": ATENDIMENTO, "tipo": "conversas_escaladas",
                            "texto": f"{escaladas} conversa(s) esperando atendente",
                            "link": "/atendimento/conversas?status=escalada"})

    plano = plataforma.plano_atual(db)
    return {"modulos": ativos, "plano": plano.chave if plano else None,
            "ia": plataforma.ia_ativa(db), "cartoes": cartoes, "alertas": alertas}
