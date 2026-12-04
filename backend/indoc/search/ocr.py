"""OCR plugável (FASE 31).

## Provedor, não biblioteca espalhada

`OcrProvider` é a interface; o serviço nunca importa Tesseract direto. Trocar
por PaddleOCR (ou um serviço externo) é escrever outro provedor e mudar
`OCR_PROVIDER` — nada mais muda.

## Por que Tesseract primeiro

| | Tesseract | PaddleOCR |
|---|---|---|
| licença | Apache-2.0 | Apache-2.0 |
| instalação | um binário do sistema | PaddlePaddle (~500 MB) + modelos |
| CPU | leve | pesado sem GPU |
| português | `por.traineddata` oficial | bom |

Para um worker de upload que roda ao lado da aplicação, o custo de instalação e
CPU do PaddleOCR não se justifica como padrão. O `pytesseract` (Apache-2.0) só
chama o binário.

## OCR ausente não é erro

Sem o binário instalado, o provedor se declara indisponível e o arquivo fica
`ocr_indisponivel` — o que é diferente de "não tem texto". Instalado o
Tesseract, `POST /busca/reprocessar` refaz só esses.

## PDF digitalizado sem poppler

Em vez de rasterizar a página (pdf2image exigiria o poppler no sistema), o
provedor lê as IMAGENS embutidas em cada página com o `pypdf`. Um PDF
digitalizado é exatamente isto: uma imagem por página.
"""
import logging
import shutil
from pathlib import Path
from typing import Optional

import config

logger = logging.getLogger("indoc.ocr")

# Uma planta A0 digitalizada vira dezenas de páginas de imagem: teto para o
# OCR não ocupar o worker por uma hora num arquivo só.
MAX_PAGINAS_OCR = 50


class OcrIndisponivel(RuntimeError):
    pass


class OcrProvider:
    nome = "nenhum"

    def disponivel(self) -> bool:
        return False

    def imagem(self, caminho_ou_imagem) -> str:  # pragma: no cover - interface
        raise OcrIndisponivel("nenhum provedor de OCR configurado")

    def pdf(self, caminho: Path) -> tuple[str, int]:
        """Texto das imagens embutidas no PDF. Devolve (texto, páginas lidas)."""
        from io import BytesIO

        from PIL import Image
        from pypdf import PdfReader

        leitor = PdfReader(str(caminho))
        partes, lidas = [], 0
        for pagina in leitor.pages[:MAX_PAGINAS_OCR]:
            lidas += 1
            for imagem in pagina.images:
                try:
                    with Image.open(BytesIO(imagem.data)) as img:
                        partes.append(self.imagem(img))
                except OcrIndisponivel:
                    raise
                except Exception:
                    # Uma imagem com codificação exótica não derruba o arquivo.
                    logger.warning("Imagem ilegível na página %s de %s", lidas, caminho.name)
        return "\n".join(p.strip() for p in partes if p and p.strip()), lidas


class NenhumOcr(OcrProvider):
    pass


class Tesseract(OcrProvider):
    nome = "tesseract"

    def __init__(self, comando: Optional[str] = None, idiomas: Optional[str] = None):
        self.comando = comando or config.TESSERACT_CMD or shutil.which("tesseract")
        self._idiomas_pedidos = idiomas or config.OCR_IDIOMAS
        self._idiomas: Optional[str] = None

    def disponivel(self) -> bool:
        return bool(self.comando) and Path(self.comando).exists()

    def _pytesseract(self):
        import pytesseract

        pytesseract.pytesseract.tesseract_cmd = self.comando
        return pytesseract

    def idiomas(self) -> str:
        """Os idiomas pedidos que estão instalados; `eng` se nenhum estiver.

        Pedir `por` sem o `por.traineddata` faz o Tesseract falhar em todo
        arquivo. Melhor ler em inglês (acentos à parte, os códigos e números de
        engenharia saem certos) e registrar no log o que falta instalar.
        """
        if self._idiomas is None:
            try:
                instalados = set(self._pytesseract().get_languages(config=""))
            except Exception:
                instalados = {"eng"}
            pedidos = [i for i in self._idiomas_pedidos.split("+") if i]
            usaveis = [i for i in pedidos if i in instalados]
            faltando = [i for i in pedidos if i not in instalados]
            if faltando:
                logger.warning("Idiomas de OCR não instalados: %s", ", ".join(faltando))
            self._idiomas = "+".join(usaveis) or ("eng" if "eng" in instalados else "")
        return self._idiomas

    def imagem(self, caminho_ou_imagem) -> str:
        if not self.disponivel():
            raise OcrIndisponivel("binário do Tesseract não encontrado")
        from PIL import Image

        pytesseract = self._pytesseract()
        if isinstance(caminho_ou_imagem, (str, Path)):
            with Image.open(caminho_ou_imagem) as img:
                return pytesseract.image_to_string(img, lang=self.idiomas() or None)
        return pytesseract.image_to_string(caminho_ou_imagem, lang=self.idiomas() or None)


_PROVEDORES = {"tesseract": Tesseract, "nenhum": NenhumOcr, "none": NenhumOcr}


def provedor() -> OcrProvider:
    classe = _PROVEDORES.get((config.OCR_PROVIDER or "nenhum").lower(), NenhumOcr)
    return classe()


__all__ = ["MAX_PAGINAS_OCR", "NenhumOcr", "OcrIndisponivel", "OcrProvider", "Tesseract",
           "provedor"]
