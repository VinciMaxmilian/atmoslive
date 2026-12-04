"""Comparação do CONTEÚDO de duas revisões (FASE 35, segunda etapa).

A primeira etapa (metadados e checksum) diz SE um arquivo mudou. Esta diz O
QUE mudou no texto: trechos adicionados, removidos e alterados, e a variação
no número de páginas. Usa o texto já extraído pela FASE 30 — nada de reabrir
PDF aqui —, e por isso funciona igual para PDF, DOCX, XLSX e o que tiver OCR.

## Pareamento de arquivos

Revisões costumam trocar o nome do arquivo (`memorial_revB.pdf` →
`memorial_revC.pdf`). Pareia-se primeiro por nome idêntico; o que sobra é
pareado por extensão quando há exatamente um candidato de cada lado. O resto
fica como "sem par" — inventar um par seria comparar documentos diferentes.

## Limites

Diff de texto é quadrático no pior caso. Linhas além de `MAX_LINHAS` ficam de
fora (e a resposta diz isso), e no máximo `MAX_TRECHOS` trechos são
devolvidos. CAD gráfico fica para quando houver provedor que o permita.
"""
import difflib
from collections import defaultdict
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

MAX_LINHAS = 20_000
MAX_TRECHOS = 200
MAX_CARACTERES_LINHA = 300


def parear(arquivos_a: list, arquivos_b: list) -> tuple[list[tuple], list, list]:
    """Devolve (pares, só_em_a, só_em_b)."""
    por_nome_b = {a.arquivo_nome: a for a in arquivos_b}
    pares, resto_a = [], []
    usados_b = set()
    for arq in arquivos_a:
        par = por_nome_b.get(arq.arquivo_nome)
        if par is not None and par.id not in usados_b:
            pares.append((arq, par))
            usados_b.add(par.id)
        else:
            resto_a.append(arq)
    resto_b = [a for a in arquivos_b if a.id not in usados_b]

    def ext(a) -> str:
        return Path(a.arquivo_nome).suffix.lower()

    grupos_a, grupos_b = defaultdict(list), defaultdict(list)
    for a in resto_a:
        grupos_a[ext(a)].append(a)
    for b in resto_b:
        grupos_b[ext(b)].append(b)

    so_a, so_b = [], []
    for extensao in sorted(set(grupos_a) | set(grupos_b)):
        la, lb = grupos_a.get(extensao, []), grupos_b.get(extensao, [])
        if len(la) == 1 and len(lb) == 1:
            pares.append((la[0], lb[0]))
        else:
            so_a.extend(la)
            so_b.extend(lb)
    return pares, so_a, so_b


def _linhas(texto: Optional[str]) -> list[str]:
    linhas = [" ".join(linha.split()) for linha in (texto or "").splitlines()]
    return [linha for linha in linhas if linha]


def _cortar(linhas: list[str]) -> list[str]:
    return [linha[:MAX_CARACTERES_LINHA] for linha in linhas]


def diff_texto(texto_a: Optional[str], texto_b: Optional[str]) -> dict:
    la, lb = _linhas(texto_a), _linhas(texto_b)
    truncado = len(la) > MAX_LINHAS or len(lb) > MAX_LINHAS
    la, lb = la[:MAX_LINHAS], lb[:MAX_LINHAS]

    trechos, adicionadas, removidas, total = [], 0, 0, 0
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, la, lb, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        total += 1
        removidas += i2 - i1
        adicionadas += j2 - j1
        if len(trechos) < MAX_TRECHOS:
            trechos.append({
                "tipo": {"insert": "adicionado", "delete": "removido",
                         "replace": "alterado"}[op],
                "linha_a": i1 + 1, "linha_b": j1 + 1,
                "de": _cortar(la[i1:i2]), "para": _cortar(lb[j1:j2]),
            })
    return {
        "linhas_adicionadas": adicionadas, "linhas_removidas": removidas,
        "identico": adicionadas == 0 and removidas == 0,
        "trechos": trechos, "trechos_omitidos": total - len(trechos),
        "truncado": truncado,
    }


def comparar(db: Session, revisao_a, revisao_b, excluir_bloqueados: bool = False) -> dict:
    """`excluir_bloqueados` (usado pela IA, FASE 76): arquivo barrado pelo
    antivírus conta como "sem texto" — o conteúdo dele não sai daqui."""
    from indoc import antivirus
    from indoc.search.models import ConteudoArquivo, StatusConteudo

    pares, so_a, so_b = parear(list(revisao_a.arquivos), list(revisao_b.arquivos))
    ids = [a.id for par in pares for a in par]
    conteudos = {c.arquivo_id: c for c in db.query(ConteudoArquivo).filter(
        ConteudoArquivo.arquivo_id.in_(ids)).all()} if ids else {}
    com_texto = (StatusConteudo.EXTRAIDO.value, StatusConteudo.OCR.value)

    saida = []
    for arq_a, arq_b in pares:
        ca, cb = conteudos.get(arq_a.id), conteudos.get(arq_b.id)
        if excluir_bloqueados:
            ca = None if antivirus.bloqueado(arq_a.antivirus_status) else ca
            cb = None if antivirus.bloqueado(arq_b.antivirus_status) else cb
        base = {
            "arquivo_a": arq_a.arquivo_nome, "arquivo_b": arq_b.arquivo_nome,
            "arquivo_a_id": arq_a.id, "arquivo_b_id": arq_b.id,
            "paginas_a": ca.paginas if ca else None, "paginas_b": cb.paginas if cb else None,
            "mesmo_checksum": bool(arq_a.checksum_sha256)
            and arq_a.checksum_sha256 == arq_b.checksum_sha256,
        }
        if base["mesmo_checksum"]:
            saida.append({**base, "situacao": "identico", "linhas_adicionadas": 0,
                          "linhas_removidas": 0, "trechos": []})
            continue
        if not (ca and cb and ca.status in com_texto and cb.status in com_texto):
            # Sem texto de um dos lados não há o que comparar — e dizer
            # "idêntico" seria mentir. A situação aponta o motivo.
            faltando = [n for n, c in ((arq_a.arquivo_nome, ca), (arq_b.arquivo_nome, cb))
                        if not c or c.status not in com_texto]
            saida.append({**base, "situacao": "sem_texto", "sem_texto": faltando,
                          "linhas_adicionadas": None, "linhas_removidas": None, "trechos": []})
            continue
        resultado = diff_texto(ca.texto, cb.texto)
        saida.append({**base, "situacao": "identico" if resultado["identico"] else "alterado",
                      **resultado})

    return {
        "pares": saida,
        "sem_par_a": [a.arquivo_nome for a in so_a],
        "sem_par_b": [b.arquivo_nome for b in so_b],
    }


def itens_de_mudanca(resultado: dict, maximo: int = 80) -> list[dict]:
    """Achata o resultado de `comparar` numa lista numerada de mudanças (FASE 76).

    Cada item tem uma referência estável (`M1`, `M2`…) com arquivo e linha dos
    dois lados: é o que o resumo com IA cita, e o que a tela usa para levar o
    leitor ao trecho original. Arquivo sem par entra como adicionado/removido
    inteiro.
    """
    itens: list[dict] = []

    def novo(**campos) -> None:
        if len(itens) < maximo:
            itens.append({"ref": f"M{len(itens) + 1}", **campos})

    for par in resultado.get("pares", []):
        for t in par.get("trechos") or []:
            novo(tipo=t["tipo"], arquivo_a=par["arquivo_a"], arquivo_b=par["arquivo_b"],
                 linha_a=t["linha_a"], linha_b=t["linha_b"],
                 de="\n".join(t["de"]), para="\n".join(t["para"]))
    for nome in resultado.get("sem_par_a", []):
        novo(tipo="removido", arquivo_a=nome, arquivo_b=None, linha_a=None, linha_b=None,
             de=f"(arquivo {nome} não existe na revisão nova)", para="")
    for nome in resultado.get("sem_par_b", []):
        novo(tipo="adicionado", arquivo_a=None, arquivo_b=nome, linha_a=None, linha_b=None,
             de="", para=f"(arquivo {nome} incluído na revisão nova)")
    return itens


__all__ = ["comparar", "diff_texto", "itens_de_mudanca", "parear"]
