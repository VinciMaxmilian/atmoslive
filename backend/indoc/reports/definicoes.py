"""Os relatórios iniciais da FASE 44.

Cada um é uma função que devolve `Tabela`. Nenhum sabe em que formato vai sair
— e nenhum escapa da ACL: todos filtram pelo que o usuário pode ler, porque um
relatório é uma leitura como outra qualquer, e seria o caminho mais curto para
tirar da base o que a tela não mostra.

A lista pedida pelo plano: LD, atraso, workflow, auditoria, transmittals,
revisões e documentos por disciplina.
"""
from datetime import date

from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from indoc.core.time import utcnow
from indoc.permissions.constants import Permission
from indoc.permissions.service import PermissionService, filtrar_por_projetos
from indoc.reports.base import LIMITE_LINHAS, Coluna, Filtro, Relatorio, Tabela

# A regra de "o que este usuário pode ler" é uma só e mora na ACL; aqui só se
# aplica. Ver `filtrar_por_projetos` em `indoc/permissions/service.py`.
_restringir = filtrar_por_projetos


def _cortar(linhas: list[dict]) -> tuple[list[dict], bool]:
    """Aplica o teto. Devolve (linhas, truncada)."""
    if len(linhas) > LIMITE_LINHAS:
        return linhas[:LIMITE_LINHAS], True
    return linhas, False


def _contexto(filtros: dict, db: Session) -> list[tuple[str, str]]:
    """Filtros aplicados, impressos no cabeçalho.

    Um PDF circulando por e-mail precisa dizer de onde veio; sem isso, duas
    versões do mesmo relatório ficam indistinguíveis.
    """
    from indoc.hierarchy.models import Projeto

    itens: list[tuple[str, str]] = [
        ("Emitido em (UTC)", utcnow().strftime("%d/%m/%Y %H:%M")),
    ]
    if filtros.get("projeto_id"):
        projeto = db.query(Projeto.nome).filter(
            Projeto.id == filtros["projeto_id"]
        ).first()
        itens.append(("Projeto", projeto[0] if projeto else str(filtros["projeto_id"])))
    for chave, rotulo in (("de", "De"), ("ate", "Até")):
        if filtros.get(chave):
            valor = filtros[chave]
            itens.append((rotulo, valor.strftime("%d/%m/%Y")
                          if isinstance(valor, date) else str(valor)))
    return itens


# ────────────────────────── 1. Lista de Documentos ──────────────────────────

COLUNAS_LD = [
    Coluna("codigo", "Código"),
    Coluna("titulo", "Título"),
    Coluna("disciplina", "Disciplina"),
    Coluna("tipo_documental", "Tipo"),
    Coluna("revisao", "Rev"),
    Coluna("status_documental", "Status"),
    Coluna("atividade", "Atividade"),
    Coluna("responsavel", "Responsável"),
    Coluna("data_prevista", "Prevista", tipo="data"),
    Coluna("data_real", "Real", tipo="data"),
    Coluna("avanco", "Avanço %", tipo="numero"),
    Coluna("dias_atraso", "Atraso (d)", tipo="numero"),
]


def relatorio_ld(db: Session, perms: PermissionService, filtros: dict) -> Tabela:
    """A mesma consulta da tela da LD.

    Reusa `indoc.ld.service.consultar` de propósito: se o relatório tivesse a
    sua própria query, o XLSX e a tela divergiriam no dia em que uma das duas
    mudasse — e ninguém perceberia até um cliente reclamar.
    """
    from indoc.ld import service as ld

    resultado = ld.consultar(db, perms.user, filtros=filtros, limit=LIMITE_LINHAS + 1)
    linhas, truncada = _cortar(resultado["itens"])
    return Tabela(
        titulo="Lista de Documentos",
        colunas=COLUNAS_LD, linhas=linhas,
        contexto=_contexto(filtros, db), truncada=truncada,
    )


# ────────────────────────── 2. Atraso ──────────────────────────

def relatorio_atraso(db: Session, perms: PermissionService, filtros: dict) -> Tabela:
    """Documentos com entrega vencida e não realizada.

    O atraso do PLANEJAMENTO (data prevista) e o do WORKFLOW (prazo da
    atividade) são coisas diferentes e aparecem em colunas separadas. Somá-los
    num número só esconderia qual dos dois está estourando — que é justamente o
    que o relatório existe para responder.
    """
    from indoc.documents.models import Documento
    from indoc.ld import service as ld
    from indoc.workflow.prazo import WorkflowDeadline

    hoje = date.today()
    q = db.query(Documento).options(
        joinedload(Documento.disciplina),
        joinedload(Documento.responsavel),
        joinedload(Documento.atividade_atual),
        joinedload(Documento.projeto),
    ).filter(
        Documento.data_real.is_(None),
        Documento.data_prevista.isnot(None),
        Documento.data_prevista < hoje,
    )
    if filtros.get("projeto_id"):
        q = q.filter(Documento.projeto_id == filtros["projeto_id"])
    q = _restringir(q, Documento.projeto_id, perms)
    docs = q.order_by(Documento.data_prevista).limit(LIMITE_LINHAS + 1).all()

    prazos = {}
    if docs:
        for prazo in db.query(WorkflowDeadline).filter(
            WorkflowDeadline.documento_id.in_([d.id for d in docs]),
            WorkflowDeadline.concluido_em.is_(None),
        ).all():
            prazos[prazo.documento_id] = prazo

    linhas = []
    for doc in docs:
        prazo = prazos.get(doc.id)
        horas = prazo.horas_restantes() if prazo else None
        linhas.append({
            "codigo": doc.codigo,
            "titulo": doc.nome,
            "projeto": doc.projeto.nome if doc.projeto else None,
            "disciplina": doc.disciplina.nome if doc.disciplina else None,
            "responsavel": doc.responsavel.username if doc.responsavel else None,
            "atividade": doc.atividade_atual.nome if doc.atividade_atual else None,
            "data_prevista": doc.data_prevista,
            "dias_atraso": ld.dias_de_atraso(doc, hoje),
            # Negativo = já venceu. Deixado como veio, sem truncar em zero.
            "horas_sla": horas,
        })

    linhas, truncada = _cortar(linhas)
    return Tabela(
        titulo="Documentos em atraso",
        subtitulo="Entrega prevista vencida e ainda não realizada",
        colunas=[
            Coluna("codigo", "Código"), Coluna("titulo", "Título"),
            Coluna("projeto", "Projeto"), Coluna("disciplina", "Disciplina"),
            Coluna("responsavel", "Responsável"), Coluna("atividade", "Atividade"),
            Coluna("data_prevista", "Prevista", tipo="data"),
            Coluna("dias_atraso", "Atraso (d)", tipo="numero"),
            Coluna("horas_sla", "SLA (h)", tipo="numero"),
        ],
        linhas=linhas, contexto=_contexto(filtros, db), truncada=truncada,
    )


# ────────────────────────── 3. Workflow ──────────────────────────

def relatorio_workflow(db: Session, perms: PermissionService, filtros: dict) -> Tabela:
    """Onde cada documento está parado e há quanto tempo."""
    from indoc.documents.models import Documento
    from indoc.workflow.prazo import WorkflowDeadline

    # `utcnow`, não `datetime.now`: `iniciado_em` é gravado em UTC naïve, e
    # subtrair hora local dele erraria "dias parado" pelo fuso inteiro.
    agora = utcnow()
    q = db.query(Documento).options(
        joinedload(Documento.atividade_atual),
        joinedload(Documento.responsavel),
        joinedload(Documento.projeto),
        joinedload(Documento.revisao_atual),
    ).filter(Documento.atividade_atual_id.isnot(None))
    if filtros.get("projeto_id"):
        q = q.filter(Documento.projeto_id == filtros["projeto_id"])
    if filtros.get("atividade_id"):
        q = q.filter(Documento.atividade_atual_id == filtros["atividade_id"])
    q = _restringir(q, Documento.projeto_id, perms)
    docs = q.limit(LIMITE_LINHAS + 1).all()

    abertos = {}
    if docs:
        for prazo in db.query(WorkflowDeadline).filter(
            WorkflowDeadline.documento_id.in_([d.id for d in docs]),
            WorkflowDeadline.concluido_em.is_(None),
        ).all():
            abertos[prazo.documento_id] = prazo

    linhas = []
    for doc in docs:
        prazo = abertos.get(doc.id)
        parado = None
        if prazo and prazo.iniciado_em:
            parado = round((agora - prazo.iniciado_em).total_seconds() / 86400, 1)
        linhas.append({
            "codigo": doc.codigo,
            "titulo": doc.nome,
            "projeto": doc.projeto.nome if doc.projeto else None,
            "revisao": doc.revisao_atual.rotulo if doc.revisao_atual else None,
            "atividade": doc.atividade_atual.nome if doc.atividade_atual else None,
            "responsavel": doc.responsavel.username if doc.responsavel else None,
            "dias_parado": parado,
            "vence_em": prazo.vence_em if prazo else None,
            # A situação sai do próprio objeto, não é recalculada aqui: dois
            # cálculos da mesma coisa acabam discordando.
            "situacao": str(prazo.situacao()) if prazo else "sem_prazo",
        })

    linhas.sort(key=lambda linha: (linha["dias_parado"] is None,
                                   -(linha["dias_parado"] or 0)))
    linhas, truncada = _cortar(linhas)
    return Tabela(
        titulo="Workflow — documentos em curso",
        colunas=[
            Coluna("codigo", "Código"), Coluna("titulo", "Título"),
            Coluna("projeto", "Projeto"), Coluna("revisao", "Rev"),
            Coluna("atividade", "Atividade"), Coluna("responsavel", "Responsável"),
            Coluna("dias_parado", "Parado (d)", tipo="numero"),
            Coluna("vence_em", "Vence em", tipo="datahora"),
            Coluna("situacao", "Situação"),
        ],
        linhas=linhas, contexto=_contexto(filtros, db), truncada=truncada,
    )


# ────────────────────────── 4. Auditoria ──────────────────────────

def relatorio_auditoria(db: Session, perms: PermissionService, filtros: dict) -> Tabela:
    """Trilha de auditoria. Restrito a quem administra a ACL.

    O log tem IP, sessão e ação de todo mundo — não é leitura de projeto, é
    leitura sobre pessoas. Por isso a barreira aqui é `manage_permissions`, e
    não a ACL de projeto dos outros relatórios.
    """
    from fastapi import HTTPException

    from indoc.audit.models import AuditLog

    if not perms.is_admin and not perms.pode(Permission.MANAGE_PERMISSIONS):
        raise HTTPException(403, "Relatório de auditoria restrito a administradores")

    q = db.query(AuditLog)
    if filtros.get("de"):
        q = q.filter(AuditLog.timestamp >= filtros["de"])
    if filtros.get("ate"):
        q = q.filter(AuditLog.timestamp <= filtros["ate"])
    if filtros.get("acao"):
        q = q.filter(AuditLog.action == filtros["acao"])
    if filtros.get("usuario"):
        q = q.filter(AuditLog.username == filtros["usuario"])
    if filtros.get("projeto_id"):
        q = q.filter(AuditLog.project_id == filtros["projeto_id"])

    eventos = q.order_by(AuditLog.timestamp.desc()).limit(LIMITE_LINHAS + 1).all()
    linhas = [
        {
            "timestamp": e.timestamp, "usuario": e.username, "acao": e.action,
            "entidade": e.entity_type, "entidade_id": e.entity_id,
            "documento_id": e.document_id, "projeto_id": e.project_id,
            "ip": e.ip, "request_id": e.request_id,
        }
        for e in eventos
    ]
    linhas, truncada = _cortar(linhas)
    return Tabela(
        titulo="Trilha de auditoria",
        colunas=[
            Coluna("timestamp", "Quando", tipo="datahora"),
            Coluna("usuario", "Usuário"), Coluna("acao", "Ação"),
            Coluna("entidade", "Entidade"), Coluna("entidade_id", "ID", tipo="numero"),
            Coluna("documento_id", "Documento", tipo="numero"),
            Coluna("projeto_id", "Projeto", tipo="numero"),
            Coluna("ip", "IP"), Coluna("request_id", "Request"),
        ],
        linhas=linhas, contexto=_contexto(filtros, db), truncada=truncada,
    )


# ────────────────────────── 5. Transmittals ──────────────────────────

def relatorio_transmittals(db: Session, perms: PermissionService,
                           filtros: dict) -> Tabela:
    """GRDs emitidas, com quantos documentos e quantos destinatários confirmaram."""
    from indoc.transmittal.models import Transmittal

    q = db.query(Transmittal).options(
        joinedload(Transmittal.projeto),
        joinedload(Transmittal.finalidade),
        joinedload(Transmittal.emitida_por),
        joinedload(Transmittal.itens),
        joinedload(Transmittal.destinatarios),
    )
    if filtros.get("projeto_id"):
        q = q.filter(Transmittal.projeto_id == filtros["projeto_id"])
    if filtros.get("status"):
        q = q.filter(Transmittal.status == filtros["status"])
    if filtros.get("de"):
        q = q.filter(Transmittal.data_emissao >= filtros["de"])
    if filtros.get("ate"):
        q = q.filter(Transmittal.data_emissao <= filtros["ate"])
    q = _restringir(q, Transmittal.projeto_id, perms)

    grds = q.order_by(Transmittal.numero).limit(LIMITE_LINHAS + 1).all()
    linhas = [
        {
            "numero": g.numero,
            "projeto": g.projeto.nome if g.projeto else None,
            "destino": g.destino,
            "finalidade": g.finalidade.nome if g.finalidade else None,
            "status": g.status,
            "data_emissao": g.data_emissao,
            "emitida_por": g.emitida_por.username if g.emitida_por else None,
            "documentos": len(g.itens),
            "confirmacoes": f"{sum(1 for d in g.destinatarios if d.confirmado)}"
                            f"/{len(g.destinatarios)}",
            "prazo_resposta": g.prazo_resposta,
        }
        for g in grds
    ]
    linhas, truncada = _cortar(linhas)
    return Tabela(
        titulo="Transmittals (GRD)",
        colunas=[
            Coluna("numero", "Número"), Coluna("projeto", "Projeto"),
            Coluna("destino", "Destino"), Coluna("finalidade", "Finalidade"),
            Coluna("status", "Status"),
            Coluna("data_emissao", "Emissão", tipo="data"),
            Coluna("emitida_por", "Emitida por"),
            Coluna("documentos", "Docs", tipo="numero"),
            Coluna("confirmacoes", "Confirmadas"),
            Coluna("prazo_resposta", "Prazo", tipo="data"),
        ],
        linhas=linhas, contexto=_contexto(filtros, db), truncada=truncada,
    )


# ────────────────────────── 6. Revisões ──────────────────────────

def relatorio_revisoes(db: Session, perms: PermissionService, filtros: dict) -> Tabela:
    """Histórico de revisões — quem emitiu o quê e quando."""
    from indoc.documents.models import Documento
    from indoc.documents.revisao import Revisao

    q = db.query(Revisao, Documento).join(
        Documento, Documento.id == Revisao.documento_id
    ).options(joinedload(Revisao.criada_por))
    if filtros.get("projeto_id"):
        q = q.filter(Documento.projeto_id == filtros["projeto_id"])
    if filtros.get("documento_id"):
        q = q.filter(Revisao.documento_id == filtros["documento_id"])
    if filtros.get("de"):
        q = q.filter(Revisao.criada_em >= filtros["de"])
    if filtros.get("ate"):
        q = q.filter(Revisao.criada_em <= filtros["ate"])
    q = _restringir(q, Documento.projeto_id, perms)

    pares = q.order_by(Documento.codigo, Revisao.indice).limit(LIMITE_LINHAS + 1).all()
    linhas = [
        {
            "codigo": doc.codigo, "titulo": doc.nome,
            "revisao": rev.rotulo, "status": rev.status,
            "criada_em": rev.criada_em,
            "criada_por": rev.criada_por.username if rev.criada_por else None,
            "emitida_em": rev.emitida_em,
            "obsoleta_em": rev.obsoleta_em,
            "motivo": rev.motivo,
        }
        for rev, doc in pares
    ]
    linhas, truncada = _cortar(linhas)
    return Tabela(
        titulo="Histórico de revisões",
        colunas=[
            Coluna("codigo", "Código"), Coluna("titulo", "Título"),
            Coluna("revisao", "Rev"), Coluna("status", "Status"),
            Coluna("criada_em", "Criada em", tipo="datahora"),
            Coluna("criada_por", "Por"),
            Coluna("emitida_em", "Emitida", tipo="data"),
            Coluna("obsoleta_em", "Obsoleta em", tipo="datahora"),
            Coluna("motivo", "Motivo"),
        ],
        linhas=linhas, contexto=_contexto(filtros, db), truncada=truncada,
    )


# ────────────────────────── 7. Documentos por disciplina ─────────────────────

def relatorio_por_disciplina(db: Session, perms: PermissionService,
                             filtros: dict) -> Tabela:
    """Agregado por disciplina: total, entregues, atrasados.

    Documento sem disciplina aparece como "(sem disciplina)" em vez de sumir —
    um total que não bate com a base é pior que uma linha feia.
    """
    from indoc.documents.models import Documento
    from indoc.taxonomy.models import TaxonomyItem

    hoje = date.today()

    q = db.query(
        TaxonomyItem.nome.label("disciplina"),
        func.count(Documento.id).label("total"),
    ).select_from(Documento).outerjoin(
        TaxonomyItem, TaxonomyItem.id == Documento.disciplina_id
    )
    if filtros.get("projeto_id"):
        q = q.filter(Documento.projeto_id == filtros["projeto_id"])
    q = _restringir(q, Documento.projeto_id, perms)
    totais = dict(
        (nome or "(sem disciplina)", total)
        for nome, total in q.group_by(TaxonomyItem.nome).all()
    )

    def _contar(condicao) -> dict[str, int]:
        sub = db.query(
            TaxonomyItem.nome.label("disciplina"),
            func.count(Documento.id).label("n"),
        ).select_from(Documento).outerjoin(
            TaxonomyItem, TaxonomyItem.id == Documento.disciplina_id
        ).filter(condicao)
        if filtros.get("projeto_id"):
            sub = sub.filter(Documento.projeto_id == filtros["projeto_id"])
        sub = _restringir(sub, Documento.projeto_id, perms)
        return dict(
            (nome or "(sem disciplina)", n)
            for nome, n in sub.group_by(TaxonomyItem.nome).all()
        )

    feitos = _contar(Documento.data_real.isnot(None))
    atrasados = _contar(
        (Documento.data_real.is_(None))
        & (Documento.data_prevista.isnot(None))
        & (Documento.data_prevista < hoje)
    )

    linhas = []
    for disciplina in sorted(totais):
        total = totais[disciplina]
        feito = feitos.get(disciplina, 0)
        linhas.append({
            "disciplina": disciplina,
            "total": total,
            "entregues": feito,
            "pendentes": total - feito,
            "atrasados": atrasados.get(disciplina, 0),
            # Percentual só faz sentido com denominador; com zero seria 0/0.
            "concluido": round(100 * feito / total, 1) if total else None,
        })

    if linhas:
        linhas.append({
            "disciplina": "TOTAL",
            "total": sum(linha["total"] for linha in linhas),
            "entregues": sum(linha["entregues"] for linha in linhas),
            "pendentes": sum(linha["pendentes"] for linha in linhas),
            "atrasados": sum(linha["atrasados"] for linha in linhas),
            "concluido": None,
        })

    return Tabela(
        titulo="Documentos por disciplina",
        colunas=[
            Coluna("disciplina", "Disciplina"),
            Coluna("total", "Total", tipo="numero"),
            Coluna("entregues", "Entregues", tipo="numero"),
            Coluna("pendentes", "Pendentes", tipo="numero"),
            Coluna("atrasados", "Atrasados", tipo="numero"),
            Coluna("concluido", "Concluído %", tipo="numero"),
        ],
        linhas=linhas, contexto=_contexto(filtros, db),
    )


# ────────────────────────── catálogo ──────────────────────────

FILTRO_PROJETO = Filtro("projeto_id", "Projeto", tipo="projeto")
FILTRO_PERIODO = (
    Filtro("de", "De", tipo="data"),
    Filtro("ate", "Até", tipo="data"),
)

RELATORIOS: dict[str, Relatorio] = {
    r.chave: r for r in (
        Relatorio(
            "ld", "Lista de Documentos",
            "Situação documental do projeto: revisão, status, prazo e avanço.",
            relatorio_ld,
            filtros=(FILTRO_PROJETO,
                     Filtro("disciplina_id", "Disciplina", tipo="numero"),
                     Filtro("status_documental", "Status documental")),
        ),
        Relatorio(
            "atraso", "Documentos em atraso",
            "Entrega prevista vencida e ainda não realizada.",
            relatorio_atraso, filtros=(FILTRO_PROJETO,),
        ),
        Relatorio(
            "workflow", "Workflow em curso",
            "Onde cada documento está parado e há quanto tempo.",
            relatorio_workflow,
            filtros=(FILTRO_PROJETO, Filtro("atividade_id", "Atividade", tipo="numero")),
        ),
        Relatorio(
            "auditoria", "Trilha de auditoria",
            "Eventos registrados. Restrito a administradores.",
            relatorio_auditoria,
            filtros=(*FILTRO_PERIODO, Filtro("acao", "Ação"),
                     Filtro("usuario", "Usuário"), FILTRO_PROJETO),
        ),
        Relatorio(
            "transmittals", "Transmittals (GRD)",
            "GRDs emitidas, com documentos e confirmações de recebimento.",
            relatorio_transmittals,
            filtros=(FILTRO_PROJETO, Filtro("status", "Status"), *FILTRO_PERIODO),
        ),
        Relatorio(
            "revisoes", "Histórico de revisões",
            "Quem emitiu qual revisão, quando e por quê.",
            relatorio_revisoes,
            filtros=(FILTRO_PROJETO, Filtro("documento_id", "Documento", tipo="numero"),
                     *FILTRO_PERIODO),
        ),
        Relatorio(
            "documentos_por_disciplina", "Documentos por disciplina",
            "Agregado por disciplina: total, entregues, pendentes e atrasados.",
            relatorio_por_disciplina, filtros=(FILTRO_PROJETO,), paisagem=False,
        ),
    )
}


__all__ = ["RELATORIOS"]
