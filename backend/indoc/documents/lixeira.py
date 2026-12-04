"""Lixeira e exclusão lógica de documentos (FASE 40).

## Um filtro global, não uma condição em cada consulta

O Indoc tem dezenas de consultas a `Documento` — listagem, busca, LD, GRD,
painéis, relatórios, tarefas. Acrescentar `excluido_em IS NULL` em cada uma
seria esquecer uma, e a que fosse esquecida mostraria documento excluído.

Em vez disso, um evento da sessão (`do_orm_execute`) aplica o critério a todo
SELECT que envolva `Documento`, inclusive por relacionamento. Quem precisa ver
os excluídos — a lixeira, a resolução de permissão, a checagem de que um
projeto está vazio — pede explicitamente com
`.execution_options(incluir_excluidos=True)`.

## Excluir não apaga

Excluir marca `excluido_em`/`excluido_por_id`/`motivo_exclusao`. Arquivos,
revisões, histórico, comentários e auditoria ficam onde estão; restaurar
devolve o documento exatamente como era. Toda exclusão e restauração é
auditada. Remover de vez não é operação deste sistema — se um dia for, passa
pela política de retenção (FASE 39), não por um botão.
"""
from typing import Optional

from sqlalchemy import event
from sqlalchemy.orm import Session, with_loader_criteria

from indoc.core.time import utcnow
from indoc.documents.models import Documento

OPCAO = "incluir_excluidos"


@event.listens_for(Session, "do_orm_execute")
def _esconder_excluidos(estado) -> None:
    if (
        estado.is_select
        and not estado.is_column_load
        and not estado.is_relationship_load
        and not estado.execution_options.get(OPCAO, False)
    ):
        estado.statement = estado.statement.options(
            with_loader_criteria(
                Documento, lambda cls: cls.excluido_em.is_(None), include_aliases=True
            )
        )


class ExclusaoRecusada(ValueError):
    pass


def buscar_incluindo_excluidos(db: Session, doc_id: int) -> Optional[Documento]:
    return db.query(Documento).execution_options(**{OPCAO: True}).filter(
        Documento.id == doc_id).first()


def excluir(doc: Documento, user, motivo: str) -> None:
    if doc.excluido_em is not None:
        raise ExclusaoRecusada("Documento já está na lixeira")
    if not (motivo or "").strip():
        raise ExclusaoRecusada("Informe o motivo da exclusão")
    doc.excluido_em = utcnow()
    doc.excluido_por_id = getattr(user, "id", None)
    doc.motivo_exclusao = motivo.strip()


def restaurar(doc: Documento) -> dict:
    if doc.excluido_em is None:
        raise ExclusaoRecusada("Documento não está na lixeira")
    antes = {"excluido_em": doc.excluido_em.isoformat(), "motivo": doc.motivo_exclusao}
    doc.excluido_em = None
    doc.excluido_por_id = None
    doc.motivo_exclusao = None
    return antes


__all__ = ["ExclusaoRecusada", "OPCAO", "buscar_incluindo_excluidos", "excluir", "restaurar"]
