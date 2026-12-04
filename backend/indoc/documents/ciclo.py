"""Ciclo de vida do documento: vigente, substituído, obsoleto, cancelado (FASE 38).

## Um só caminho para mudar o status

Antes, `status_documental` era um campo como outro qualquer no PUT de
metadados — dava para marcar "substituído" sem dizer por qual documento, o
que tornava a informação inútil para quem chega no documento velho. Agora toda
mudança passa por `alterar()`, que aplica as regras:

| para | exige |
|---|---|
| `SUB` substituído | o documento substituto (outro, existente, e que o usuário lê) |
| `OBS` obsoleto / `CAN` cancelado | motivo |
| `VIG` vigente (reativar) | motivo, se vier de outro status |

O PUT de metadados recusa `status_documental` e aponta para cá. A ação
`definir_status` do workflow também passa por aqui, sem exigir motivo — o
motivo é a própria transição, que já está no histórico.

## O que muda para um documento que não está vigente

Ele continua consultável conforme a permissão — o plano é explícito —, mas:

- não recebe revisão nova nem entra em GRD (não se distribui o que saiu de uso);
- não gera cópia controlada nova;
- a cópia não controlada sai carimbada com o status;
- a tela mostra uma faixa com o status e o substituto.

Substituir um documento por outro torna o substituto vigente, se ele não era:
é o que "substituir" quer dizer.
"""
from typing import Optional

from sqlalchemy.orm import Session

from indoc.core.time import utcnow

VIGENTE, SUBSTITUIDO, OBSOLETO, CANCELADO = "VIG", "SUB", "OBS", "CAN"
STATUS = (VIGENTE, SUBSTITUIDO, OBSOLETO, CANCELADO)
ROTULOS = {VIGENTE: "vigente", SUBSTITUIDO: "substituído", OBSOLETO: "obsoleto",
           CANCELADO: "cancelado"}


class MudancaRecusada(ValueError):
    pass


def vigente(doc) -> bool:
    # Nulo é tratado como vigente: documento anterior à FASE 4 nunca teve status.
    return (doc.status_documental or VIGENTE) == VIGENTE


def exigir_vigente(doc, acao: str) -> None:
    if not vigente(doc):
        raise MudancaRecusada(
            f"Documento {doc.codigo} está {ROTULOS.get(doc.status_documental, doc.status_documental)}"
            f" e não pode {acao}. Reative-o antes, se for o caso."
        )


def alterar(db: Session, doc, novo: str, user=None, motivo: Optional[str] = None,
            substituido_por_id: Optional[int] = None, via_workflow: bool = False,
            pode_ler=None) -> dict:
    """Aplica a mudança de status. Devolve {antes, depois} para a auditoria.

    `pode_ler(doc_id) -> bool` confere o substituto com a ACL de quem pede: não
    se aponta para um documento que não se pode ver.
    """
    from indoc.documents.models import Documento

    if novo not in STATUS:
        raise MudancaRecusada(f"Status inválido. Use um de {list(STATUS)}")
    atual = doc.status_documental or VIGENTE
    motivo = (motivo or "").strip() or None

    if novo == atual and novo != SUBSTITUIDO:
        raise MudancaRecusada(f"Documento já está {ROTULOS[novo]}")

    substituto = None
    if novo == SUBSTITUIDO:
        if not substituido_por_id:
            raise MudancaRecusada("Substituído exige informar o documento substituto")
        if substituido_por_id == doc.id:
            raise MudancaRecusada("Um documento não substitui a si mesmo")
        substituto = db.query(Documento).filter(Documento.id == substituido_por_id).first()
        if substituto is None or (pode_ler and not pode_ler(substituto.id)):
            raise MudancaRecusada("Documento substituto não encontrado")
        # Cadeia circular (A substituído por B, B por A) deixaria os dois
        # apontando um para o outro e nenhum vigente.
        cursor, passos = substituto, 0
        while cursor is not None and cursor.substituido_por_id and passos < 50:
            if cursor.substituido_por_id == doc.id:
                raise MudancaRecusada("Substituição circular: o substituto já é substituído por este")
            cursor = db.query(Documento).filter(Documento.id == cursor.substituido_por_id).first()
            passos += 1
    elif not via_workflow and (novo in (OBSOLETO, CANCELADO) or atual != VIGENTE) and not motivo:
        raise MudancaRecusada("Informe o motivo da mudança de status")

    antes = {"status_documental": atual, "substituido_por_id": doc.substituido_por_id}
    doc.status_documental = novo
    doc.substituido_por_id = substituto.id if substituto else None
    doc.status_alterado_em = utcnow()
    doc.motivo_status = motivo

    if substituto is not None and not vigente(substituto):
        substituto.status_documental = VIGENTE
        substituto.substituido_por_id = None
        substituto.status_alterado_em = utcnow()
        substituto.motivo_status = f"Passou a substituir {doc.codigo}"

    return {"antes": antes, "depois": {"status_documental": novo,
                                       "substituido_por_id": doc.substituido_por_id,
                                       "motivo": motivo}}


__all__ = ["CANCELADO", "MudancaRecusada", "OBSOLETO", "ROTULOS", "STATUS", "SUBSTITUIDO",
           "VIGENTE", "alterar", "exigir_vigente", "vigente"]
