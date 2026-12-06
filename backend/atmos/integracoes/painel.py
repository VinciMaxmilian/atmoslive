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

    if "comercial" in ativos:
        from datetime import date as _date

        from atmos.comercial.models import Cliente, Estabelecimento, Representante, Rota
        from atmos.plataforma.permissoes import COMERCIAL_GERIR, COMERCIAL_USAR

        rep = db.query(Representante).filter_by(usuario_id=user.id, ativo=True).first()
        gerir = pode(db, user, COMERCIAL_GERIR)
        if gerir or (rep and pode(db, user, COMERCIAL_USAR)):
            qc = db.query(Cliente)
            qr = db.query(Rota).filter(Rota.data == _date.today())
            if not gerir:
                qc = qc.filter(Cliente.representante_id == rep.id)
                qr = qr.filter(Rota.representante_id == rep.id)
            cartoes["comercial"] = {
                "clientes": qc.filter(Cliente.status == "cliente").count(),
                "prospects": qc.filter(Cliente.status.in_(["prospect", "contatado"])).count(),
                "rotas_hoje": qr.count(),
                "base_receita": db.query(Estabelecimento).count(),
            }
            if gerir and cartoes["comercial"]["base_receita"] == 0:
                alertas.append({"modulo": "comercial", "tipo": "base_vazia",
                                "texto": "Importe a base de empresas da Receita para prospectar",
                                "link": "/comercial/base"})

    plano = plataforma.plano_atual(db)
    return {"modulos": ativos, "plano": plano.chave if plano else None,
            "ia": plataforma.ia_ativa(db), "cartoes": cartoes, "alertas": alertas}
