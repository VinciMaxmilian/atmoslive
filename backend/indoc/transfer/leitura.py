"""Leitura de CSV, XLSX e ZIP para a importação (FASE 57).

Saída comum: `Tabela(colunas, linhas)`, em que cada linha é
`(numero_na_planilha, {coluna: texto})`. Daqui para frente ninguém sabe de
que formato o dado veio.

## CSV

Planilha exportada pelo Excel em pt-BR chega em UTF-8 com BOM **ou** em
Windows-1252, separada por `;`. Planilha de sistema chega em UTF-8 separada
por `,`. O leitor tenta UTF-8 (com e sem BOM) e cai para cp1252; o separador
é farejado entre `;`, `,`, tab e `|`.

## XLSX

`openpyxl` em modo somente leitura, valores calculados (não a fórmula). Data
vira ISO; número inteiro vira inteiro ("12", não "12.0"). O cabeçalho é a
primeira linha não vazia.

## ZIP

Um ZIP traz a planilha que descreve os documentos e os arquivos que ela cita
(coluna mapeada para `arquivo`, caminho relativo à raiz do ZIP). A planilha é
`metadados.csv` / `indice.csv` / `.xlsx` na raiz — é o mesmo layout que a
exportação (FASE 58) gera, então exportar de uma instalação e importar em
outra funciona sem ajuste.

Defesas, porque o ZIP vem de fora:

- caminho absoluto ou com `..` não é aceito como arquivo (zip slip);
- a soma dos tamanhos declarados é limitada (`IMPORTACAO_MAX_MB`) antes de
  descompactar qualquer coisa — zip bomb não chega a encher o disco;
- cada arquivo respeita o limite do upload comum (`MAX_UPLOAD_MB`).
"""
import csv
import io
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from typing import Optional

import config

FORMATOS = ("csv", "xlsx", "zip")
NOMES_PLANILHA_ZIP = ("metadados", "indice", "index", "manifesto", "documentos")


class ArquivoInvalido(ValueError):
    """O arquivo não pode ser lido como planilha de importação."""


@dataclass
class Tabela:
    colunas: list[str]
    linhas: list[tuple[int, dict[str, str]]] = field(default_factory=list)
    planilha: Optional[str] = None
    # Só no ZIP: caminho normalizado (minúsculo) -> nome real do membro.
    membros: dict[str, str] = field(default_factory=dict)
    # Só no ZIP: nome real do membro -> tamanho descompactado declarado.
    tamanhos: dict[str, int] = field(default_factory=dict)


def formato_de(nome: str) -> str:
    ext = Path(nome).suffix.lower().lstrip(".")
    if ext in ("csv", "txt"):
        return "csv"
    if ext in ("xlsx", "xlsm"):
        return "xlsx"
    if ext == "zip":
        return "zip"
    raise ArquivoInvalido("Formato não suportado: envie CSV, XLSX ou ZIP")


def _texto(valor) -> str:
    """Valor de célula como texto canônico."""
    if valor is None:
        return ""
    if isinstance(valor, datetime):
        if valor.hour == valor.minute == valor.second == 0:
            return valor.date().isoformat()
        return valor.replace(microsecond=0).isoformat()
    if isinstance(valor, date):
        return valor.isoformat()
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    return str(valor).strip()


def _cabecalho(bruto: list) -> list[str]:
    """Nomes de coluna limpos e únicos — duas colunas "Data" viram "Data" e
    "Data (2)", senão a segunda sumiria do mapeamento sem aviso."""
    colunas, vistos = [], {}
    for i, c in enumerate(bruto):
        nome = _texto(c).replace("﻿", "").strip() or f"Coluna {i + 1}"
        if nome in vistos:
            vistos[nome] += 1
            nome = f"{nome} ({vistos[nome]})"
        else:
            vistos[nome] = 1
        colunas.append(nome)
    return colunas


def _montar(linhas_brutas, max_linhas: int) -> tuple[list[str], list[tuple[int, dict[str, str]]]]:
    colunas: Optional[list[str]] = None
    linhas: list[tuple[int, dict[str, str]]] = []
    for numero, bruta in linhas_brutas:
        valores = [_texto(v) for v in bruta]
        if colunas is None:
            if not any(valores):
                continue
            colunas = _cabecalho(list(bruta))
            continue
        if not any(valores):
            continue
        if len(linhas) >= max_linhas:
            raise ArquivoInvalido(
                f"A planilha passa de {max_linhas} linhas (IMPORTACAO_MAX_LINHAS). "
                "Divida-a em lotes menores.")
        linha = {c: (valores[i] if i < len(valores) else "") for i, c in enumerate(colunas)}
        linhas.append((numero, linha))
    if colunas is None:
        raise ArquivoInvalido("A planilha está vazia")
    return colunas, linhas


def _decodificar(conteudo: bytes) -> str:
    for codificacao in ("utf-8-sig", "cp1252"):
        try:
            return conteudo.decode(codificacao)
        except UnicodeDecodeError:
            continue
    raise ArquivoInvalido("Não foi possível ler o CSV (use UTF-8 ou Windows-1252)")


def ler_csv(conteudo: bytes, max_linhas: int) -> Tabela:
    texto = _decodificar(conteudo)
    amostra = texto[:8192]
    try:
        dialeto = csv.Sniffer().sniff(amostra, delimiters=";,\t|")
    except csv.Error:
        # Subclasse, não `csv.excel` direto: mudar o atributo da classe global
        # trocaria o separador de todo CSV escrito pelo processo depois.
        class dialeto(csv.excel):
            delimiter = ";" if amostra.count(";") >= amostra.count(",") else ","
    leitor = csv.reader(io.StringIO(texto), dialeto)
    colunas, linhas = _montar(((i + 1, linha) for i, linha in enumerate(leitor)), max_linhas)
    return Tabela(colunas, linhas)


def ler_xlsx(origem, max_linhas: int, aba: Optional[str] = None) -> Tabela:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(origem, read_only=True, data_only=True)
    except Exception as e:
        raise ArquivoInvalido(f"XLSX ilegível: {e}") from None
    try:
        if aba:
            if aba not in wb.sheetnames:
                raise ArquivoInvalido(f"A aba '{aba}' não existe. Abas: {', '.join(wb.sheetnames)}")
            ws = wb[aba]
        else:
            ws = wb.worksheets[0]
        linhas_brutas = ((i + 1, list(r)) for i, r in enumerate(ws.iter_rows(values_only=True)))
        colunas, linhas = _montar(linhas_brutas, max_linhas)
        return Tabela(colunas, linhas, planilha=ws.title)
    finally:
        wb.close()


def normalizar_membro(nome: str) -> Optional[str]:
    """Caminho de membro de ZIP comparável, ou None se for perigoso."""
    nome = (nome or "").strip().replace("\\", "/")
    while nome.startswith("./"):
        nome = nome[2:]
    if not nome or nome.startswith("/") or ":" in nome.split("/")[0]:
        return None
    partes = PurePosixPath(nome).parts
    if any(p in ("..", "") for p in partes):
        return None
    return "/".join(partes).lower()


def _escolher_planilha(nomes: list[str], pedida: Optional[str]) -> str:
    if pedida:
        alvo = normalizar_membro(pedida)
        for n in nomes:
            if normalizar_membro(n) == alvo:
                return n
        raise ArquivoInvalido(f"'{pedida}' não está no ZIP")
    candidatas = [n for n in nomes if "/" not in n.strip("/")
                  and Path(n).suffix.lower() in (".csv", ".xlsx")]
    if not candidatas:
        raise ArquivoInvalido(
            "O ZIP precisa de uma planilha (.csv ou .xlsx) na raiz descrevendo os "
            "documentos — por exemplo metadados.csv")

    def peso(n: str) -> tuple[int, str]:
        base = Path(n).stem.lower()
        return (0 if base in NOMES_PLANILHA_ZIP else 1, n.lower())

    return sorted(candidatas, key=peso)[0]


def ler_zip(caminho: Path, max_linhas: int, planilha: Optional[str] = None) -> Tabela:
    try:
        zf = zipfile.ZipFile(caminho)
    except zipfile.BadZipFile:
        raise ArquivoInvalido("ZIP corrompido ou inválido") from None
    with zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        total = sum(i.file_size for i in infos)
        limite = config.IMPORTACAO_MAX_MB * 1024 * 1024
        if total > limite:
            raise ArquivoInvalido(
                f"O conteúdo do ZIP passa de {config.IMPORTACAO_MAX_MB} MB descompactado "
                "(IMPORTACAO_MAX_MB)")
        nome = _escolher_planilha([i.filename for i in infos], planilha)
        conteudo = zf.read(nome)
        if Path(nome).suffix.lower() == ".xlsx":
            tabela = ler_xlsx(io.BytesIO(conteudo), max_linhas)
        else:
            tabela = ler_csv(conteudo, max_linhas)
        tabela.planilha = nome
        for i in infos:
            chave = normalizar_membro(i.filename)
            if chave and i.filename != nome:
                tabela.membros[chave] = i.filename
                tabela.tamanhos[i.filename] = i.file_size
        return tabela


def ler(caminho: Path, formato: str, planilha: Optional[str] = None,
        max_linhas: Optional[int] = None) -> Tabela:
    max_linhas = max_linhas or config.IMPORTACAO_MAX_LINHAS
    if formato == "csv":
        return ler_csv(caminho.read_bytes(), max_linhas)
    if formato == "xlsx":
        # Por objeto de arquivo: o openpyxl recusa caminho sem extensão .xlsx,
        # e o storage/temporário não guarda o nome original.
        with open(caminho, "rb") as f:
            return ler_xlsx(f, max_linhas, planilha)
    if formato == "zip":
        return ler_zip(caminho, max_linhas, planilha)
    raise ArquivoInvalido(f"Formato desconhecido: {formato}")


def separar_arquivos(valor: str) -> list[str]:
    """Uma célula pode citar vários arquivos, separados por `;` ou `|`."""
    texto = (valor or "").replace("|", ";")
    return [p.strip() for p in texto.split(";") if p.strip()]


__all__ = ["ArquivoInvalido", "Tabela", "FORMATOS", "formato_de", "ler", "ler_csv",
           "ler_xlsx", "ler_zip", "normalizar_membro", "separar_arquivos"]
