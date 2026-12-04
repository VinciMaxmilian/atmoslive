"""Montagem da Lista de Documentos (FASES 20, 21 e 22)."""
from datetime import date
from typing import Optional

from sqlalchemy import false, or_
from sqlalchemy.orm import Session, joinedload

from indoc.documents.models import Documento
from indoc.ld.models import LDItem, PesoAvanco
from indoc.permissions.constants import Permission
from indoc.permissions.service import PermissionService

# Colunas que a LD sabe montar. A UI escolhe quais exibir; a ordem é a daqui.
COLUNAS = (
    "codigo", "titulo", "disciplina", "tipo_documental", "originador",
    "revisao", "status_documental", "atividade", "responsavel",
    "data_prevista", "data_real", "avanco", "dias_atraso",
)

COLUNAS_PADRAO = (
    "codigo", "titulo", "disciplina", "revisao",
    "status_documental", "atividade", "data_prevista", "dias_atraso",
)


def pesos_do_projeto(db: Session, projeto_id: Optional[int]) -> dict[str, int]:
    """Pesos do projeto, caindo nos globais quando não houver específicos."""
    globais = {
        p.chave: p.peso for p in db.query(PesoAvanco).filter(
            PesoAvanco.projeto_id.is_(None)
        ).all()
    }
    if projeto_id is None:
        return globais
    do_projeto = {
        p.chave: p.peso for p in db.query(PesoAvanco).filter(
            PesoAvanco.projeto_id == projeto_id
        ).all()
    }
    return {**globais, **do_projeto}


def avanco_de(doc: Documento, pesos: dict[str, int]) -> Optional[int]:
    """Percentual de avanço do documento (FASE 22).

    Procura primeiro pelo nome da atividade atual, depois pelo status
    documental. Sem peso configurado devolve None — melhor não informar do que
    inventar um número que alimentaria dashboard e relatório.
    """
    if not pesos:
        return None
    if doc.atividade_atual and doc.atividade_atual.nome in pesos:
        return pesos[doc.atividade_atual.nome]
    if doc.status_documental and doc.status_documental in pesos:
        return pesos[doc.status_documental]
    return None


def dias_de_atraso(doc: Documento, hoje: Optional[date] = None) -> Optional[int]:
    """Atraso em dias corridos.

    Se já houve entrega (`data_real`), mede o atraso **da entrega**; senão,
    mede contra hoje. Negativo significa adiantamento, e é informação útil —
    por isso não é truncado em zero.
    """
    if not doc.data_prevista:
        return None
    referencia = doc.data_real or (hoje or date.today())
    return (referencia - doc.data_prevista).days


def consultar(
    db: Session,
    user,
    filtros: Optional[dict] = None,
    ordenar_por: str = "codigo",
    descendente: bool = False,
    skip: int = 0,
    limit: int = 50,
) -> dict:
    """Linhas da LD, já filtradas pela ACL do usuário."""
    filtros = filtros or {}
    q = db.query(Documento).options(
        joinedload(Documento.disciplina),
        joinedload(Documento.tipo_documental),
        joinedload(Documento.responsavel),
        joinedload(Documento.originador),
        joinedload(Documento.atividade_atual),
        joinedload(Documento.revisao_atual),
        joinedload(Documento.projeto),
    )

    if filtros.get("projeto_id"):
        q = q.filter(Documento.projeto_id == filtros["projeto_id"])
    if filtros.get("area_id"):
        q = q.filter(Documento.area_id == filtros["area_id"])
    if filtros.get("ambiente_id"):
        q = q.filter(Documento.ambiente_id == filtros["ambiente_id"])
    if filtros.get("disciplina_id"):
        q = q.filter(Documento.disciplina_id == filtros["disciplina_id"])
    if filtros.get("tipo_documental_id"):
        q = q.filter(Documento.tipo_documental_id == filtros["tipo_documental_id"])
    if filtros.get("status_documental"):
        q = q.filter(Documento.status_documental == filtros["status_documental"])
    if filtros.get("responsavel_id"):
        q = q.filter(Documento.responsavel_id == filtros["responsavel_id"])
    if filtros.get("atividade_id"):
        q = q.filter(Documento.atividade_atual_id == filtros["atividade_id"])
    if filtros.get("nome"):
        q = q.filter(Documento.nome.ilike(f"%{filtros['nome']}%"))
    if filtros.get("prevista_ate"):
        q = q.filter(Documento.data_prevista <= filtros["prevista_ate"])
    if filtros.get("prevista_de"):
        q = q.filter(Documento.data_prevista >= filtros["prevista_de"])
    if filtros.get("apenas_atrasados"):
        # Sem data real e já passou do previsto.
        q = q.filter(
            Documento.data_prevista.isnot(None),
            Documento.data_real.is_(None),
            Documento.data_prevista < date.today(),
        )

    q = _somente_legiveis(q, PermissionService(db, user))

    coluna = {
        "codigo": Documento.codigo,
        "titulo": Documento.nome,
        "data_prevista": Documento.data_prevista,
        "data_real": Documento.data_real,
        "status_documental": Documento.status_documental,
    }.get(ordenar_por, Documento.codigo)
    q = q.order_by(coluna.desc() if descendente else coluna.asc())

    total = q.count()
    docs = q.offset(skip).limit(limit).all()

    projeto_id = filtros.get("projeto_id")
    pesos = pesos_do_projeto(db, projeto_id)
    return {
        "total": total, "skip": skip, "limit": limit,
        "itens": [linha(d, pesos) for d in docs],
    }


def _somente_legiveis(q, perms: PermissionService):
    """Mesma regra da listagem de documentos — a LD não fura a ACL."""
    projetos = perms.projetos_legiveis(Permission.READ)
    if projetos is None:
        return q
    concedidos, negados = perms.documentos_com_regra_propria(Permission.READ)
    condicao = Documento.projeto_id.in_(projetos) if projetos else false()
    if negados:
        condicao = condicao & ~Documento.id.in_(negados)
    if concedidos:
        condicao = or_(condicao, Documento.id.in_(concedidos))
    return q.filter(condicao)


def linha(doc: Documento, pesos: dict[str, int]) -> dict:
    """Uma linha da LD a partir do documento vivo."""
    return {
        "documento_id": doc.id,
        "codigo": doc.codigo,
        "titulo": doc.nome,
        "disciplina": doc.disciplina.nome if doc.disciplina else None,
        "tipo_documental": doc.tipo_documental.nome if doc.tipo_documental else None,
        "originador": doc.originador.username if doc.originador else None,
        "responsavel": doc.responsavel.username if doc.responsavel else None,
        "revisao": doc.revisao_atual.rotulo if doc.revisao_atual
                   else str((doc.revisao_indice or 0) + 1),
        "status_documental": doc.status_documental,
        "atividade": doc.atividade_atual.nome if doc.atividade_atual else None,
        "data_prevista": doc.data_prevista,
        "data_real": doc.data_real,
        "avanco": avanco_de(doc, pesos),
        "dias_atraso": dias_de_atraso(doc),
    }


def congelar(db: Session, lista, user, filtros: Optional[dict] = None) -> int:
    """Grava a fotografia dos documentos na LD.

    Depois disto a lista não muda mais: os valores ficam copiados em `LDItem`.
    Ver a nota no topo de `indoc/ld/models.py`.
    """
    from indoc.ld.models import StatusLD

    dados = consultar(db, user, filtros or lista.filtros_json or {}, limit=100000)

    # Congelar de novo substitui a fotografia anterior da MESMA lista; para
    # manter as duas, emite-se uma nova versão (ver o router).
    db.query(LDItem).filter(LDItem.lista_id == lista.id).delete()

    for ordem, item in enumerate(dados["itens"]):
        db.add(LDItem(
            lista_id=lista.id, ordem=ordem,
            documento_id=item["documento_id"],
            codigo=item["codigo"], titulo=item["titulo"],
            disciplina=item["disciplina"], tipo_documental=item["tipo_documental"],
            originador=item["originador"], responsavel=item["responsavel"],
            revisao=item["revisao"], status_documental=item["status_documental"],
            atividade=item["atividade"],
            data_prevista=item["data_prevista"], data_real=item["data_real"],
            avanco=item["avanco"], dias_atraso=item["dias_atraso"],
        ))

    from indoc.core.time import utcnow

    lista.status = StatusLD.CONGELADA.value
    lista.congelada_em = utcnow()
    lista.congelada_por_id = user.id
    db.commit()
    return len(dados["itens"])


def para_csv(itens: list[dict], colunas: Optional[list[str]] = None) -> str:
    """CSV da LD.

    Separador `;` e BOM UTF-8: é o que o Excel em português abre sem pedir
    assistente de importação, que é onde a planilha costuma terminar.
    """
    import csv
    import io

    colunas = [c for c in (colunas or COLUNAS_PADRAO) if c in COLUNAS]
    buffer = io.StringIO()
    escritor = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    escritor.writerow(colunas)
    for item in itens:
        escritor.writerow(["" if item.get(c) is None else item.get(c) for c in colunas])
    return "﻿" + buffer.getvalue()


__all__ = [
    "consultar", "congelar", "linha", "para_csv",
    "avanco_de", "dias_de_atraso", "pesos_do_projeto",
    "COLUNAS", "COLUNAS_PADRAO",
]
