"""CSV, XLSX e PDF a partir da mesma `Tabela` (FASE 44).

Nenhum renderizador consulta o banco nem sabe qual relatório está desenhando.
Recebem a `Tabela` pronta e a escrevem — é o que garante que os três formatos
digam a mesma coisa.

## Escolha das bibliotecas

`openpyxl` escreve XLSX sem depender do Excel. `reportlab` gera PDF sem
navegador headless: WeasyPrint e wkhtmltopdf exigiriam um binário do sistema na
imagem da aplicação, que é justamente o que não se quer para emitir uma GRD.
"""
import csv
import io
from typing import Optional

from indoc.reports.base import Tabela, texto_de


def para_csv(tabela: Tabela) -> bytes:
    """CSV com `;` e BOM — é o que o Excel brasileiro abre sem perguntar nada.

    Vírgula como separador quebraria toda célula com decimal em português, que
    numa LD é praticamente toda coluna de avanço.
    """
    buffer = io.StringIO()
    escritor = csv.writer(buffer, delimiter=";", quoting=csv.QUOTE_MINIMAL,
                          lineterminator="\r\n")
    escritor.writerow([c.rotulo for c in tabela.colunas])
    for linha in tabela.linhas:
        escritor.writerow([
            texto_de(linha.get(c.chave), c.tipo) for c in tabela.colunas
        ])
    return b"\xef\xbb\xbf" + buffer.getvalue().encode("utf-8")


def para_xlsx(tabela: Tabela) -> bytes:
    """XLSX com cabeçalho congelado, filtro automático e largura calculada.

    Números e datas vão como número e data de verdade, não como texto: uma
    planilha em que não dá para somar a coluna de páginas não serve de nada.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    # O nome da aba tem limite de 31 caracteres e não aceita alguns símbolos.
    ws.title = _nome_de_aba(tabela.titulo)

    linha_atual = 1
    if tabela.contexto:
        for rotulo, valor in tabela.contexto:
            ws.cell(row=linha_atual, column=1, value=rotulo).font = Font(bold=True)
            ws.cell(row=linha_atual, column=2, value=valor)
            linha_atual += 1
        linha_atual += 1

    cabecalho = linha_atual
    fundo = PatternFill("solid", start_color="FF1F3864")
    for indice, coluna in enumerate(tabela.colunas, start=1):
        celula = ws.cell(row=cabecalho, column=indice, value=coluna.rotulo)
        celula.font = Font(bold=True, color="FFFFFFFF")
        celula.fill = fundo
        celula.alignment = Alignment(vertical="center", wrap_text=True)

    for linha in tabela.linhas:
        linha_atual += 1
        for indice, coluna in enumerate(tabela.colunas, start=1):
            valor = linha.get(coluna.chave)
            celula = ws.cell(row=linha_atual, column=indice,
                             value=_valor_de_planilha(valor, coluna.tipo))
            if coluna.tipo == "data":
                celula.number_format = "DD/MM/YYYY"
            elif coluna.tipo == "datahora":
                celula.number_format = "DD/MM/YYYY HH:MM"
            elif coluna.tipo == "numero":
                celula.alignment = Alignment(horizontal="right")

    ws.freeze_panes = ws.cell(row=cabecalho + 1, column=1)
    if tabela.linhas:
        ultima = get_column_letter(len(tabela.colunas))
        ws.auto_filter.ref = f"A{cabecalho}:{ultima}{linha_atual}"

    for indice, coluna in enumerate(tabela.colunas, start=1):
        ws.column_dimensions[get_column_letter(indice)].width = _largura(tabela, coluna)

    if tabela.truncada:
        ws.cell(row=linha_atual + 2, column=1,
                value=f"Relatório truncado em {tabela.total} linhas.").font = Font(
                    italic=True, color="FFB00000")

    saida = io.BytesIO()
    wb.save(saida)
    return saida.getvalue()


def para_pdf(tabela: Tabela, paisagem: bool = True) -> bytes:
    """PDF paginado, com cabeçalho repetido e numeração de página."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    tamanho = landscape(A4) if paisagem else A4
    saida = io.BytesIO()
    doc = SimpleDocTemplate(
        saida, pagesize=tamanho,
        leftMargin=12 * mm, rightMargin=12 * mm,
        topMargin=12 * mm, bottomMargin=14 * mm,
        title=tabela.titulo,
    )

    estilos = getSampleStyleSheet()
    estilo_celula = ParagraphStyle(
        "celula", parent=estilos["BodyText"], fontSize=7.5, leading=9,
    )
    estilo_cabecalho = ParagraphStyle(
        "cabecalho", parent=estilo_celula, fontSize=7.5, leading=9,
        textColor=colors.white, fontName="Helvetica-Bold",
    )

    elementos = [Paragraph(tabela.titulo, estilos["Title"])]
    if tabela.subtitulo:
        elementos.append(Paragraph(tabela.subtitulo, estilos["Normal"]))
    if tabela.contexto:
        elementos.append(Spacer(1, 4))
        elementos.append(Paragraph(
            " &nbsp;|&nbsp; ".join(f"<b>{r}:</b> {v}" for r, v in tabela.contexto),
            ParagraphStyle("ctx", parent=estilos["Normal"], fontSize=8),
        ))
    elementos.append(Spacer(1, 8))

    if not tabela.linhas:
        elementos.append(Paragraph("Nenhum registro para os filtros aplicados.",
                                   estilos["Italic"]))
    else:
        # Paragraph por célula: sem isso um título longo estoura a margem em
        # vez de quebrar linha, e a coluna seguinte some da página.
        dados = [[Paragraph(c.rotulo, estilo_cabecalho) for c in tabela.colunas]]
        for linha in tabela.linhas:
            dados.append([
                Paragraph(_escapar(texto_de(linha.get(c.chave), c.tipo)), estilo_celula)
                for c in tabela.colunas
            ])

        tabela_pdf = Table(dados, repeatRows=1,
                           colWidths=_larguras_pdf(tabela, doc.width))
        tabela_pdf.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F3864")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#B0B7C3")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1),
             [colors.white, colors.HexColor("#F2F4F8")]),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
        elementos.append(tabela_pdf)

    if tabela.truncada:
        elementos.append(Spacer(1, 6))
        elementos.append(Paragraph(
            f"<i>Relatório truncado em {tabela.total} linhas.</i>", estilos["Normal"]))

    doc.build(elementos, onFirstPage=_rodape, onLaterPages=_rodape)
    return saida.getvalue()


# ────────────────────────── apoio ──────────────────────────

def _rodape(canvas, doc) -> None:
    """Número de página. Um PDF impresso sem isso não se remonta se cair."""
    from reportlab.lib.units import mm

    canvas.saveState()
    canvas.setFont("Helvetica", 7)
    canvas.setFillGray(0.4)
    canvas.drawRightString(doc.pagesize[0] - 12 * mm, 8 * mm, f"Página {doc.page}")
    canvas.restoreState()


def _escapar(texto: str) -> str:
    """Um `<` no título do documento viraria tag no reportlab."""
    return (texto.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _valor_de_planilha(valor, tipo: str):
    """Mantém número e data nativos; o resto vai como texto."""
    from datetime import date, datetime
    from decimal import Decimal

    if valor is None:
        return None
    if isinstance(valor, bool):
        return "Sim" if valor else "Não"
    if isinstance(valor, (int, float, datetime, date)):
        return valor
    if isinstance(valor, Decimal):
        return float(valor)
    return str(valor)


def _largura(tabela: Tabela, coluna) -> int:
    if coluna.largura:
        return coluna.largura
    # Amostra as primeiras linhas: varrer 20 mil para calcular largura custaria
    # mais que gerar o arquivo.
    maior = len(coluna.rotulo)
    for linha in tabela.linhas[:200]:
        maior = max(maior, len(texto_de(linha.get(coluna.chave), coluna.tipo)))
    return min(max(maior + 2, 10), 60)


def _larguras_pdf(tabela: Tabela, disponivel: float) -> Optional[list[float]]:
    """Distribui a largura proporcionalmente ao conteúdo, sem estourar a página."""
    pesos = [_largura(tabela, c) for c in tabela.colunas]
    total = sum(pesos) or 1
    return [disponivel * peso / total for peso in pesos]


def _nome_de_aba(titulo: str) -> str:
    proibidos = set(r"[]:*?/\\")
    limpo = "".join(c for c in titulo if c not in proibidos)
    return (limpo[:31] or "Relatório")


__all__ = ["para_csv", "para_xlsx", "para_pdf"]
