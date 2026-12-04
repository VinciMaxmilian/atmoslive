"""Relatório de inconsistências do lote (FASES 57 e 83).

Duas formas do mesmo dado:

- **resumo** — as mensagens agrupadas por tipo, com quantas linhas cada uma
  afeta e as primeiras linhas de exemplo. É o que diz "312 linhas citam a
  disciplina 'TUB', que não existe" de uma vez, em vez de 312 erros soltos;
- **CSV** — linha a linha, para abrir no Excel e corrigir a planilha de
  origem. Mesmo formato do Excel pt-BR (`;` e BOM) dos relatórios da FASE 44.

O agrupamento troca o que vem entre aspas por `…`: "projeto 'X' não
encontrado" e "projeto 'Y' não encontrado" são o mesmo problema.
"""
import csv
import io
import re
from collections import defaultdict

from sqlalchemy.orm import Session

from indoc.transfer.models import LinhaImportacao, LoteImportacao

_ENTRE_ASPAS = re.compile(r"'[^']*'")
EXEMPLOS = 10


def _tipo(mensagem: str) -> str:
    return _ENTRE_ASPAS.sub("'…'", mensagem)


def resumo(db: Session, lote: LoteImportacao) -> dict:
    erros: dict[str, list[int]] = defaultdict(list)
    avisos: dict[str, list[int]] = defaultdict(list)
    por_status: dict[str, int] = defaultdict(int)
    linhas = db.query(LinhaImportacao.numero, LinhaImportacao.status, LinhaImportacao.erros_json,
                      LinhaImportacao.avisos_json).filter(
        LinhaImportacao.lote_id == lote.id).order_by(LinhaImportacao.numero).all()
    for numero, status, lista_erros, lista_avisos in linhas:
        por_status[status] += 1
        for m in lista_erros or []:
            erros[_tipo(m)].append(numero)
        for m in lista_avisos or []:
            avisos[_tipo(m)].append(numero)

    def agrupar(mapa):
        return sorted(({"mensagem": m, "linhas": len(ns), "exemplos": ns[:EXEMPLOS]}
                       for m, ns in mapa.items()), key=lambda g: (-g["linhas"], g["mensagem"]))

    return {"lote_id": lote.id, "tipo": lote.tipo, "status": lote.status,
            "total_linhas": len(linhas), "por_status": dict(por_status),
            "erros": agrupar(erros), "avisos": agrupar(avisos)}


def csv_linhas(db: Session, lote: LoteImportacao, apenas_problemas: bool = True) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Linha", "Código", "Título", "Revisão", "Situação", "Documento", "Erros", "Avisos"])
    q = db.query(LinhaImportacao).filter(LinhaImportacao.lote_id == lote.id)
    for linha in q.order_by(LinhaImportacao.numero).yield_per(500):
        if apenas_problemas and not (linha.erros_json or linha.avisos_json):
            continue
        dados = linha.dados_json or {}
        w.writerow([linha.numero, dados.get("codigo", ""), dados.get("nome", ""),
                    dados.get("revisao", ""), linha.status, linha.documento_id or "",
                    " | ".join(linha.erros_json or []), " | ".join(linha.avisos_json or [])])
    return ("﻿" + buf.getvalue()).encode("utf-8")


__all__ = ["csv_linhas", "resumo"]
