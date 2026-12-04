"""Carimbo de cópia em PDF e imagem (FASE 37).

PDF: cada página recebe por cima uma camada gerada pelo reportlab (texto
diagonal translúcido + rodapé com quem, quando e qual revisão) e mesclada pelo
pypdf — o conteúdo original não é rasterizado nem perde o texto pesquisável.

Imagem: faixa translúcida com o mesmo texto, desenhada pelo Pillow.

Outros formatos não são carimbados: a função levanta `FormatoSemMarca` e quem
chama decide (o download de cópia não controlada recusa, para não entregar
sem marca algo que se pediu marcado).
"""
import io
from pathlib import Path

EXTENSOES_PDF = (".pdf",)
EXTENSOES_IMAGEM = (".png", ".jpg", ".jpeg")


class FormatoSemMarca(ValueError):
    pass


def suporta(nome: str) -> bool:
    return Path(nome).suffix.lower() in EXTENSOES_PDF + EXTENSOES_IMAGEM


def _camada_pdf(largura: float, altura: float, titulo: str, rodape: str) -> bytes:
    from reportlab.lib.colors import Color
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(largura, altura))
    c.saveState()
    c.setFillColor(Color(0.75, 0.1, 0.1, alpha=0.18))
    tamanho = max(18, min(largura, altura) / 11)
    c.setFont("Helvetica-Bold", tamanho)
    c.translate(largura / 2, altura / 2)
    c.rotate(35)
    c.drawCentredString(0, 0, titulo)
    c.restoreState()
    c.setFillColor(Color(0.6, 0.05, 0.05, alpha=0.85))
    c.setFont("Helvetica", 7)
    c.drawString(18, 10, rodape[:220])
    c.showPage()
    c.save()
    return buf.getvalue()


def pdf(caminho: Path, titulo: str, rodape: str) -> bytes:
    from pypdf import PdfReader, PdfWriter

    leitor = PdfReader(str(caminho))
    escritor = PdfWriter()
    cache: dict[tuple, object] = {}
    for pagina in leitor.pages:
        caixa = pagina.mediabox
        dims = (float(caixa.width), float(caixa.height))
        if dims not in cache:
            cache[dims] = PdfReader(io.BytesIO(_camada_pdf(*dims, titulo, rodape))).pages[0]
        pagina.merge_page(cache[dims])
        escritor.add_page(pagina)
    saida = io.BytesIO()
    escritor.write(saida)
    return saida.getvalue()


def imagem(caminho: Path, titulo: str, rodape: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    with Image.open(caminho) as original:
        formato = original.format or "PNG"
        base = original.convert("RGBA")
    camada = Image.new("RGBA", base.size, (0, 0, 0, 0))
    desenho = ImageDraw.Draw(camada)
    altura_faixa = max(28, base.height // 12)
    try:
        fonte = ImageFont.truetype("arial.ttf", int(altura_faixa * 0.45))
        fonte_rodape = ImageFont.truetype("arial.ttf", max(10, altura_faixa // 4))
    except OSError:
        fonte = ImageFont.load_default(size=int(altura_faixa * 0.45))
        fonte_rodape = ImageFont.load_default(size=max(10, altura_faixa // 4))
    meio = base.height // 2
    desenho.rectangle([0, meio - altura_faixa // 2, base.width, meio + altura_faixa // 2],
                      fill=(190, 25, 25, 70))
    desenho.text((10, meio - altura_faixa // 3), titulo, fill=(150, 10, 10, 200), font=fonte)
    desenho.text((6, base.height - altura_faixa // 3 - 4), rodape, fill=(150, 10, 10, 220),
                 font=fonte_rodape)
    final = Image.alpha_composite(base, camada)
    saida = io.BytesIO()
    if formato.upper() in ("JPEG", "JPG"):
        final.convert("RGB").save(saida, "JPEG", quality=92)
    else:
        final.save(saida, "PNG")
    return saida.getvalue()


def carimbar(caminho: Path, nome: str, titulo: str, rodape: str) -> bytes:
    ext = Path(nome).suffix.lower()
    if ext in EXTENSOES_PDF:
        return pdf(caminho, titulo, rodape)
    if ext in EXTENSOES_IMAGEM:
        return imagem(caminho, titulo, rodape)
    raise FormatoSemMarca(f"formato {ext or '(sem extensão)'} não recebe marca d'água")


__all__ = ["FormatoSemMarca", "carimbar", "suporta"]
