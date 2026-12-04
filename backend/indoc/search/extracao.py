"""Extração de texto por formato (FASE 30).

Um adaptador por formato, registrado pela extensão. O plano pede
explicitamente "arquitetura por adapters, não uma função gigantesca": somar
um formato é somar uma classe, sem tocar nas outras.

## Dependências

| formato | como | licença |
|---|---|---|
| PDF | `pypdf` | BSD-3 |
| DOCX, PPTX | `zipfile` + XML da biblioteca padrão | — |
| XLSX | `openpyxl` (já usado pelos relatórios) | MIT |
| TXT, CSV | leitura direta com detecção de codificação | — |

DOCX e PPTX são ZIPs de XML: lê-los com a biblioteca padrão evita duas
dependências (python-docx, python-pptx) para o que é, no fundo, juntar os nós
de texto. Formatos binários antigos (.doc, .xls, .ppt) não têm extrator —
ficam `nao_suportado`, visivelmente, em vez de fingirem que foram lidos.

## "Sem texto" não é erro

PDF digitalizado abre sem problema e não tem texto: é o caso do OCR (FASE 31).
O extrator devolve `precisa_ocr=True` e quem decide o que fazer é o serviço.
"""
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from xml.etree import ElementTree

# Teto de caracteres guardados por arquivo. Uma planilha de 300 mil linhas não
# pode virar 200 MB numa coluna — o começo basta para achar o documento.
LIMITE_CARACTERES = 2_000_000

# Abaixo disto por página, o PDF é considerado digitalizado.
MINIMO_CARACTERES_POR_PAGINA = 20


@dataclass
class Resultado:
    texto: str
    paginas: Optional[int] = None
    precisa_ocr: bool = False


class Extrator:
    nome = "base"
    extensoes: tuple[str, ...] = ()

    def extrair(self, caminho: Path) -> Resultado:  # pragma: no cover - interface
        raise NotImplementedError


def _limitar(texto: str) -> str:
    return texto[:LIMITE_CARACTERES]


def _normalizar(partes) -> str:
    """Junta os pedaços, colapsando linhas vazias repetidas."""
    linhas = []
    for parte in partes:
        for linha in str(parte).splitlines():
            linha = linha.strip()
            if linha or (linhas and linhas[-1]):
                linhas.append(linha)
    return "\n".join(linhas).strip()


class TextoPuro(Extrator):
    nome = "texto"
    extensoes = (".txt", ".csv", ".md")

    def extrair(self, caminho: Path) -> Resultado:
        bruto = caminho.read_bytes()[: LIMITE_CARACTERES * 4]
        # UTF-8 primeiro; cp1252 é o que o Excel/Bloco de Notas no Windows
        # grava em português. latin-1 nunca falha, então é a rede final.
        for codificacao in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                return Resultado(_limitar(bruto.decode(codificacao)))
            except UnicodeDecodeError:
                continue
        return Resultado("")  # pragma: no cover - latin-1 sempre decodifica


class Pdf(Extrator):
    nome = "pypdf"
    extensoes = (".pdf",)

    def extrair(self, caminho: Path) -> Resultado:
        from pypdf import PdfReader

        leitor = PdfReader(str(caminho))
        partes, total = [], 0
        for pagina in leitor.pages:
            trecho = pagina.extract_text() or ""
            partes.append(trecho)
            total += len(trecho)
            if total > LIMITE_CARACTERES:
                break
        paginas = len(leitor.pages)
        texto = _normalizar(partes)
        precisa_ocr = paginas > 0 and len(texto) < MINIMO_CARACTERES_POR_PAGINA * paginas
        return Resultado(_limitar(texto), paginas, precisa_ocr)


_NS_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_NS_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def _xml(zf: zipfile.ZipFile, nome: str) -> ElementTree.Element:
    # Os XMLs do Office não têm DTD nem entidades externas; ElementTree não
    # resolve entidades externas, então não há XXE aqui.
    return ElementTree.fromstring(zf.read(nome))


class Docx(Extrator):
    nome = "docx"
    extensoes = (".docx",)

    def extrair(self, caminho: Path) -> Resultado:
        with zipfile.ZipFile(caminho) as zf:
            partes = ["word/document.xml"] + sorted(
                n for n in zf.namelist()
                if n.startswith(("word/header", "word/footer")) and n.endswith(".xml")
            )
            paragrafos = []
            for nome in partes:
                if nome not in zf.namelist():
                    continue
                for p in _xml(zf, nome).iter(f"{_NS_W}p"):
                    paragrafos.append("".join(t.text or "" for t in p.iter(f"{_NS_W}t")))
        return Resultado(_limitar(_normalizar(paragrafos)))


class Pptx(Extrator):
    nome = "pptx"
    extensoes = (".pptx",)

    def extrair(self, caminho: Path) -> Resultado:
        with zipfile.ZipFile(caminho) as zf:
            slides = sorted(
                (n for n in zf.namelist()
                 if n.startswith("ppt/slides/slide") and n.endswith(".xml")),
                key=lambda n: int("".join(c for c in n if c.isdigit()) or 0),
            )
            partes = []
            for nome in slides:
                raiz = _xml(zf, nome)
                for p in raiz.iter(f"{_NS_A}p"):
                    partes.append("".join(t.text or "" for t in p.iter(f"{_NS_A}t")))
                partes.append("")
        return Resultado(_limitar(_normalizar(partes)), paginas=len(slides))


class Xlsx(Extrator):
    nome = "openpyxl"
    extensoes = (".xlsx",)

    def extrair(self, caminho: Path) -> Resultado:
        from openpyxl import load_workbook

        livro = load_workbook(str(caminho), read_only=True, data_only=True)
        partes, total = [], 0
        try:
            for planilha in livro.worksheets:
                partes.append(planilha.title)
                for linha in planilha.iter_rows(values_only=True):
                    celulas = [str(v) for v in linha if v is not None and str(v).strip()]
                    if celulas:
                        texto = " ".join(celulas)
                        partes.append(texto)
                        total += len(texto)
                if total > LIMITE_CARACTERES:
                    break
            return Resultado(_limitar(_normalizar(partes)), paginas=len(livro.worksheets))
        finally:
            livro.close()


class Imagem(Extrator):
    """Imagem não tem texto embutido: vai direto para o OCR."""

    nome = "imagem"
    extensoes = (".png", ".jpg", ".jpeg", ".gif", ".tif", ".tiff", ".bmp")

    def extrair(self, caminho: Path) -> Resultado:
        return Resultado("", paginas=1, precisa_ocr=True)


EXTRATORES: tuple[Extrator, ...] = (TextoPuro(), Pdf(), Docx(), Pptx(), Xlsx(), Imagem())
_POR_EXTENSAO = {ext: e for e in EXTRATORES for ext in e.extensoes}


def extrator_para(nome_arquivo: str) -> Optional[Extrator]:
    return _POR_EXTENSAO.get(Path(nome_arquivo).suffix.lower())


def extensoes_suportadas() -> list[str]:
    return sorted(_POR_EXTENSAO)


__all__ = [
    "EXTRATORES", "Extrator", "LIMITE_CARACTERES", "Resultado",
    "extensoes_suportadas", "extrator_para",
]
