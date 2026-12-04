"""Endpoints de relatório (FASE 44).

Um endpoint serve os sete relatórios nos três formatos. Não há
`/relatorios/ld/pdf`, `/relatorios/atraso/pdf` e assim por diante: a rota é
genérica porque o relatório é dado.

Os filtros chegam como query string livre (`?projeto_id=3&de=2026-01-01`).
Aceitar qualquer chave seria convidativo demais, então só passam adiante as
chaves que o relatório **declarou** — o resto é ignorado em silêncio, que é o
comportamento certo para um link antigo com um filtro que deixou de existir.
"""
import logging
import re
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.permissions.deps import get_permissions
from indoc.permissions.service import PermissionService
from indoc.reports import renderers
from indoc.reports.base import FORMATOS, TIPOS_MIME, Tabela
from indoc.reports.definicoes import RELATORIOS

logger = logging.getLogger("indoc.relatorios")

router = APIRouter(prefix="/relatorios", tags=["relatorios"])

# Usado no nome do arquivo baixado. Sem isso, um título com acento ou barra
# quebraria o Content-Disposition em alguns navegadores.
NAO_SEGURO = re.compile(r"[^A-Za-z0-9._-]+")


@router.get("")
def catalogo(_: PermissionService = Depends(get_permissions)):
    """O que existe, com os filtros de cada um. É daqui que a UI se monta."""
    return {
        "relatorios": [
            {
                "chave": r.chave, "nome": r.nome, "descricao": r.descricao,
                "formatos": list(r.formatos),
                "filtros": [
                    {"nome": f.nome, "rotulo": f.rotulo, "tipo": f.tipo,
                     "obrigatorio": f.obrigatorio}
                    for f in r.filtros
                ],
            }
            for r in RELATORIOS.values()
        ]
    }


@router.get("/{chave}")
def emitir(
    chave: str,
    request: Request,
    formato: str = Query("csv"),
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Emite o relatório no formato pedido.

    A consulta é a mesma para os três formatos — é isso que impede o PDF de
    discordar da tela.
    """
    relatorio = RELATORIOS.get(chave)
    if relatorio is None:
        raise HTTPException(404, f"Relatório desconhecido. Use um de {list(RELATORIOS)}")
    if formato not in FORMATOS:
        raise HTTPException(400, f"Formato inválido. Use um de {list(FORMATOS)}")
    if formato not in relatorio.formatos:
        raise HTTPException(
            400, f"'{relatorio.nome}' não é emitido em {formato}"
        )

    filtros = _filtros_aceitos(relatorio, dict(request.query_params))
    for filtro in relatorio.filtros:
        if filtro.obrigatorio and filtros.get(filtro.nome) is None:
            raise HTTPException(400, f"O filtro '{filtro.rotulo}' é obrigatório")

    tabela = relatorio.consultar(db, perms, filtros)

    registrar(
        db, Action.EXPORTACAO, user=perms.user, entity_type="relatorio",
        project_id=filtros.get("projeto_id"),
        metadata={"relatorio": chave, "formato": formato,
                  "linhas": tabela.total, "filtros": _legivel(filtros)},
    )

    return _resposta(tabela, formato, relatorio.paisagem, chave)


def responder(tabela: Tabela, formato: str, nome: str, paisagem: bool = True) -> Response:
    """Renderiza e embrulha — reusado por `/grds/{id}/pdf` e `/ld/{id}/xlsx`.

    Exposto de propósito: os módulos que já têm o próprio endpoint de download
    montam a `Tabela` e chamam aqui, em vez de repetir a geração do arquivo.
    """
    return _resposta(tabela, formato, paisagem, nome)


# ────────────────────────── apoio ──────────────────────────

def _resposta(tabela: Tabela, formato: str, paisagem: bool, nome: str) -> Response:
    if formato == "csv":
        conteudo = renderers.para_csv(tabela)
    elif formato == "xlsx":
        conteudo = renderers.para_xlsx(tabela)
    else:
        conteudo = renderers.para_pdf(tabela, paisagem=paisagem)

    arquivo = f"{NAO_SEGURO.sub('-', nome).strip('-') or 'relatorio'}.{formato}"
    return Response(
        content=conteudo,
        media_type=TIPOS_MIME[formato],
        headers={"Content-Disposition": f'attachment; filename="{arquivo}"'},
    )


def _filtros_aceitos(relatorio, recebidos: dict[str, str]) -> dict[str, Any]:
    """Só as chaves que o relatório declarou, já convertidas.

    Um filtro desconhecido é ignorado em silêncio: link antigo com filtro que
    deixou de existir deve continuar abrindo o relatório, não dar 400.
    """
    convertidos: dict[str, Any] = {}
    for filtro in relatorio.filtros:
        bruto = recebidos.get(filtro.nome)
        if bruto in (None, ""):
            continue
        try:
            convertidos[filtro.nome] = _converter(bruto, filtro.tipo)
        except ValueError:
            raise HTTPException(
                400, f"Valor inválido para o filtro '{filtro.rotulo}': {bruto!r}"
            ) from None
    return convertidos


def _converter(bruto: str, tipo: str) -> Any:
    if tipo in ("numero", "projeto", "usuario"):
        return int(bruto)
    if tipo == "data":
        # `fromisoformat` aceita a data e também a data-hora; o relatório usa
        # como limite, então o dia inteiro é o que se espera.
        return datetime.fromisoformat(bruto) if "T" in bruto else date.fromisoformat(bruto)
    if tipo == "booleano":
        return bruto.lower() in ("1", "true", "sim")
    return bruto


def _legivel(filtros: dict) -> dict:
    """Filtros em texto, para caber no JSON da auditoria."""
    return {k: (v.isoformat() if isinstance(v, (date, datetime)) else v)
            for k, v in filtros.items()}


__all__ = ["router", "responder"]
