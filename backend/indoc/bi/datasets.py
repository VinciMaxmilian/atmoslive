"""Datasets de BI (FASE 84).

Cada dataset é uma consulta desnormalizada e ESTÁVEL — as colunas são um
contrato com o painel de quem consome. Mudar nome de coluna quebra o Power BI
de alguém; acrescentar coluna, não.

Duas portas para os mesmos dados:

| | views `bi_*` no MySQL | API `/bi/datasets` |
|---|---|---|
| para quem | analista com usuário de banco read-only | qualquer ferramenta com token de BI |
| ACL do Indoc | **não** — o DBA decide quem lê | **sim** — a do dono do token |
| documento na lixeira | fora (a view filtra) | fora (filtro global) |

O que fica de fora de propósito: texto extraído, e-mail, hash de senha,
selo de assinatura, IP. Analytics não precisa disso, e o que não sai não vaza.
"""
from dataclasses import dataclass
from typing import Callable

from sqlalchemy.orm import Session

from indoc.permissions.service import PermissionService


@dataclass(frozen=True)
class Dataset:
    nome: str
    descricao: str
    colunas: tuple[str, ...]
    linhas: Callable[[Session, PermissionService, int, int], list[tuple]]


def _projetos(perms: PermissionService):
    from indoc.permissions.constants import Permission

    return perms.projetos_legiveis(Permission.READ)


def _restringir(q, coluna, perms):
    projetos = _projetos(perms)
    if projetos is None:
        return q
    return q.filter(coluna.in_(projetos)) if projetos else q.filter(False)


def _documentos(db, perms, desde_id, limite):
    from indoc.documents.models import Documento
    from indoc.documents.revisao import Revisao
    from indoc.hierarchy.models import Area, Projeto
    from indoc.taxonomy.models import TaxonomyItem
    from indoc.workflow.models import Atividade

    disc = TaxonomyItem.__table__.alias("disc")
    tipo = TaxonomyItem.__table__.alias("tipo")
    q = (db.query(Documento.id, Documento.codigo, Documento.nome, Projeto.nome, Area.nome,
                  disc.c.nome, tipo.c.nome, Documento.status_documental, Revisao.rotulo,
                  Atividade.nome, Documento.data_prevista, Documento.data_real,
                  Documento.data_aprovacao_prevista, Documento.data_aprovacao_real,
                  Documento.created_at)
         .join(Projeto, Projeto.id == Documento.projeto_id)
         .join(Area, Area.id == Documento.area_id)
         .outerjoin(disc, disc.c.id == Documento.disciplina_id)
         .outerjoin(tipo, tipo.c.id == Documento.tipo_documental_id)
         .outerjoin(Revisao, Revisao.id == Documento.revisao_atual_id)
         .outerjoin(Atividade, Atividade.id == Documento.atividade_atual_id)
         .filter(Documento.id > desde_id))
    return _restringir(q, Documento.projeto_id, perms).order_by(Documento.id).limit(limite).all()


def _revisoes(db, perms, desde_id, limite):
    from indoc.documents.models import Documento
    from indoc.documents.revisao import Revisao

    q = (db.query(Revisao.id, Revisao.documento_id, Documento.codigo, Revisao.indice,
                  Revisao.rotulo, Revisao.status, Revisao.criada_em, Revisao.emitida_em,
                  Revisao.obsoleta_em)
         .join(Documento, Documento.id == Revisao.documento_id)
         .filter(Revisao.id > desde_id))
    return _restringir(q, Documento.projeto_id, perms).order_by(Revisao.id).limit(limite).all()


def _transicoes(db, perms, desde_id, limite):
    from indoc.documents.models import Documento
    from indoc.workflow.models import Atividade, HistoricoWorkflow

    origem = Atividade.__table__.alias("origem")
    destino = Atividade.__table__.alias("destino")
    q = (db.query(HistoricoWorkflow.id, HistoricoWorkflow.documento_id, Documento.codigo,
                  origem.c.nome, destino.c.nome, HistoricoWorkflow.acao,
                  HistoricoWorkflow.created_at)
         .join(Documento, Documento.id == HistoricoWorkflow.documento_id)
         .outerjoin(origem, origem.c.id == HistoricoWorkflow.atividade_origem_id)
         .outerjoin(destino, destino.c.id == HistoricoWorkflow.atividade_destino_id)
         .filter(HistoricoWorkflow.id > desde_id))
    return _restringir(q, Documento.projeto_id, perms).order_by(HistoricoWorkflow.id).limit(limite).all()


def _prazos(db, perms, desde_id, limite):
    from indoc.documents.models import Documento
    from indoc.workflow.models import Atividade
    from indoc.workflow.prazo import WorkflowDeadline

    q = (db.query(WorkflowDeadline.id, WorkflowDeadline.documento_id, Documento.codigo,
                  Atividade.nome, WorkflowDeadline.iniciado_em, WorkflowDeadline.vence_em,
                  WorkflowDeadline.concluido_em, WorkflowDeadline.escalonamentos)
         .join(Documento, Documento.id == WorkflowDeadline.documento_id)
         .join(Atividade, Atividade.id == WorkflowDeadline.atividade_id)
         .filter(WorkflowDeadline.id > desde_id))
    return _restringir(q, Documento.projeto_id, perms).order_by(WorkflowDeadline.id).limit(limite).all()


def _grds(db, perms, desde_id, limite):
    from indoc.hierarchy.models import Projeto
    from indoc.transmittal.models import Transmittal

    q = (db.query(Transmittal.id, Transmittal.numero, Projeto.nome, Transmittal.destino,
                  Transmittal.status, Transmittal.data_emissao, Transmittal.emitida_em,
                  Transmittal.prazo_resposta)
         .join(Projeto, Projeto.id == Transmittal.projeto_id)
         .filter(Transmittal.id > desde_id))
    return _restringir(q, Transmittal.projeto_id, perms).order_by(Transmittal.id).limit(limite).all()


DATASETS: dict[str, Dataset] = {d.nome: d for d in (
    Dataset("documentos", "Um documento por linha, com classificação, revisão e datas.",
            ("id", "codigo", "titulo", "projeto", "area", "disciplina", "tipo_documental",
             "status_documental", "revisao", "atividade", "data_prevista", "data_real",
             "data_aprovacao_prevista", "data_aprovacao_real", "criado_em"), _documentos),
    Dataset("revisoes", "Todas as revisões, inclusive obsoletas.",
            ("id", "documento_id", "codigo", "indice", "rotulo", "status", "criada_em",
             "emitida_em", "obsoleta_em"), _revisoes),
    Dataset("transicoes", "Histórico de workflow: cada movimentação de documento.",
            ("id", "documento_id", "codigo", "de", "para", "acao", "quando"), _transicoes),
    Dataset("prazos", "Prazos de SLA por atividade, abertos e concluídos.",
            ("id", "documento_id", "codigo", "atividade", "iniciado_em", "vence_em",
             "concluido_em", "escalonamentos"), _prazos),
    Dataset("grds", "Guias de remessa (cabeçalho).",
            ("id", "numero", "projeto", "destino", "status", "data_emissao", "emitida_em",
             "prazo_resposta"), _grds),
)}


__all__ = ["DATASETS", "Dataset"]
