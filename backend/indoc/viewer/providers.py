"""`DocumentViewerProvider`: como cada formato é mostrado sem download.

Um provedor por família de formato. O router não sabe nada de PDF, DXF ou STL:
pergunta ao registro qual provedor atende a extensão e entrega o que ele
preparar. Somar um formato é somar um provedor (FASE 33 pede exatamente esta
camada).

| modo | formatos | o que o servidor entrega | quem desenha |
|---|---|---|---|
| `pdf` | .pdf | o original, inline | visualizador do navegador |
| `imagem` | .png .jpg .jpeg .gif | o original, inline | `<img>` |
| `texto` | .txt .csv .md | o texto decodificado (UTF-8) | `<pre>` |
| `texto` | .docx .pptx .xlsx | o texto JÁ EXTRAÍDO (FASE 30) | `<pre>` |
| `cad2d` | .dxf | SVG gerado pelo ezdxf (MIT), em cache | `<img>` |
| `cad2d` | .dwg | DXF via conversor externo configurável → SVG | `<img>` |
| `modelo3d` | .stl .obj .glb | o original | three.js (MIT), WebGL |
| `modelo3d` | .ifc | o original | web-ifc (MPL-2.0, WASM) + three.js |
| `modelo3d` | .step .stp | malha via conversor externo configurável, em cache | three.js |

## Licenças (FASE 97)

- **DWG**: não há parser DWG livre com licença compatível com produto
  comercial. LibreDWG é GPL-3; o ODA File Converter é gratuito mas
  proprietário, com termos próprios. Por isso o DWG passa por um conversor
  EXTERNO configurado pelo administrador (`DWG_CONVERSOR_CMD`), como processo
  separado — a escolha e a licença dele ficam com quem instala. Sem conversor,
  o DWG é declarado indisponível, com o motivo.
- **IFC**: web-ifc (MPL-2.0 — copyleft por ARQUIVO, usado sem modificação)
  roda no navegador, num chunk carregado só ao abrir um IFC (ADR 0010).
- **STEP**: occt-import-js é LGPL-2.1 com ~8 MB de WASM; o pythonocc/OCCT no
  servidor é LGPL e pesado. STEP segue o caminho do DWG — conversor externo
  configurável (`STEP_CONVERSOR_CMD`) que grava STL/OBJ/GLB (ADR 0010).
- **Office com formatação**: exigiria LibreOffice (MPL-2.0) headless no
  servidor. Até lá, a prévia é o texto extraído — honesto sobre o que mostra.
"""
import logging
import shlex
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import config

logger = logging.getLogger("indoc.viewer")


@dataclass
class Visualizacao:
    modo: Optional[str]           # pdf | imagem | texto | cad2d | modelo3d | None
    provedor: str
    disponivel: bool
    mime: Optional[str] = None
    motivo: Optional[str] = None  # por que não está disponível
    aviso: Optional[str] = None   # o que a prévia NÃO mostra


class ConversaoIndisponivel(RuntimeError):
    pass


class DocumentViewerProvider:
    nome = "base"
    modo: Optional[str] = None
    extensoes: tuple[str, ...] = ()
    mime: Optional[str] = None
    # Serve o arquivo original, sem conversão: o router entrega direto do
    # storage (FASE 59) em vez de baixá-lo para depois reenviar.
    original = False

    def descrever(self, arquivo) -> Visualizacao:
        return Visualizacao(self.modo, self.nome, True, self.mime)

    def conteudo(self, db, arquivo, caminho: Path) -> tuple[bytes | Path, str]:
        """(bytes ou caminho do arquivo a servir, mime)."""
        return caminho, self.mime or "application/octet-stream"


class PdfProvider(DocumentViewerProvider):
    nome, modo, extensoes, mime = "pdf", "pdf", (".pdf",), "application/pdf"
    original = True


class ImagemProvider(DocumentViewerProvider):
    nome, modo, extensoes = "imagem", "imagem", (".png", ".jpg", ".jpeg", ".gif")
    _MIMES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
              ".gif": "image/gif"}
    original = True

    def descrever(self, arquivo):
        return Visualizacao(self.modo, self.nome, True, self._mime(arquivo.arquivo_nome))

    def _mime(self, nome: str) -> str:
        return self._MIMES[Path(nome).suffix.lower()]

    def conteudo(self, db, arquivo, caminho):
        return caminho, self._mime(arquivo.arquivo_nome)


class TextoProvider(DocumentViewerProvider):
    nome, modo, extensoes, mime = "texto", "texto", (".txt", ".csv", ".md"), \
        "text/plain; charset=utf-8"

    def conteudo(self, db, arquivo, caminho):
        from indoc.search.extracao import TextoPuro

        # Reaproveita a detecção de codificação do extrator: um CSV salvo pelo
        # Excel em cp1252 aparece com os acentos certos.
        return TextoPuro().extrair(caminho).texto.encode("utf-8"), self.mime


class OfficeTextoProvider(DocumentViewerProvider):
    """Office pelo texto extraído — sem formatação, e a tela diz isso."""

    nome, modo, extensoes, mime = "office-texto", "texto", (".docx", ".pptx", ".xlsx"), \
        "text/plain; charset=utf-8"

    def descrever(self, arquivo):
        return Visualizacao(
            self.modo, self.nome, True, self.mime,
            aviso="Prévia do texto, sem formatação, tabelas ou imagens. "
                  "Baixe o arquivo para vê-lo como foi diagramado.",
        )

    def conteudo(self, db, arquivo, caminho):
        from indoc.search import service as busca
        from indoc.search.models import ConteudoArquivo

        c = db.query(ConteudoArquivo).filter(ConteudoArquivo.arquivo_id == arquivo.id).first()
        if c is None or c.status == "pendente":
            c = busca.processar_arquivo(db, arquivo.id)
        return (c.texto or "").encode("utf-8"), self.mime


def _cache(arquivo, sufixo: str) -> Path:
    """Arquivo de cache da conversão, chaveado pelo checksum.

    O checksum (FASE 8) muda se o conteúdo mudar; um arquivo novo nunca
    reaproveita a conversão de outro.
    """
    pasta = config.UPLOAD_DIR / ".cache" / "visualizacao"
    pasta.mkdir(parents=True, exist_ok=True)
    chave = arquivo.checksum_sha256 or f"id{arquivo.id}"
    return pasta / f"{arquivo.id}-{chave[:16]}{sufixo}"


def dxf_para_svg(origem: Path) -> bytes:
    import ezdxf
    from ezdxf.addons.drawing import Frontend, RenderContext, layout, svg
    from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration

    doc = ezdxf.readfile(str(origem))
    msp = doc.modelspace()
    backend = svg.SVGBackend()
    cfg = Configuration(background_policy=BackgroundPolicy.WHITE,
                        color_policy=ColorPolicy.BLACK)
    Frontend(RenderContext(doc), backend, config=cfg).draw_layout(msp)
    pagina = layout.Page(0, 0, layout.Units.mm, margins=layout.Margins.all(5))
    return backend.get_string(pagina).encode("utf-8")


class DxfProvider(DocumentViewerProvider):
    nome, modo, extensoes, mime = "ezdxf", "cad2d", (".dxf",), "image/svg+xml"

    def conteudo(self, db, arquivo, caminho):
        destino = _cache(arquivo, ".svg")
        if not destino.is_file():
            destino.write_bytes(dxf_para_svg(caminho))
        return destino, self.mime


class DwgProvider(DocumentViewerProvider):
    """DWG → DXF por conversor externo → SVG. Ver a nota de licença no topo.

    `DWG_CONVERSOR_CMD` é um comando com os marcadores `{entrada}` (o DWG) e
    `{saida}` (o DXF a gerar) — tipicamente um script do instalador que chama
    o conversor escolhido por ele, ex.: `dwg2dxf.sh {entrada} {saida}`.
    """

    nome, modo, extensoes, mime = "dwg-externo", "cad2d", (".dwg",), "image/svg+xml"

    def descrever(self, arquivo):
        if not config.DWG_CONVERSOR_CMD:
            return Visualizacao(
                self.modo, self.nome, False, self.mime,
                motivo="Prévia de DWG exige um conversor externo configurado "
                       "(DWG_CONVERSOR_CMD). Baixe o arquivo para abri-lo.",
            )
        return Visualizacao(self.modo, self.nome, True, self.mime)

    def conteudo(self, db, arquivo, caminho):
        if not config.DWG_CONVERSOR_CMD:
            raise ConversaoIndisponivel("conversor de DWG não configurado")
        destino = _cache(arquivo, ".svg")
        if destino.is_file():
            return destino, self.mime
        with tempfile.TemporaryDirectory() as tmp:
            dxf = Path(tmp) / "convertido.dxf"
            _executar_conversor(config.DWG_CONVERSOR_CMD, caminho, dxf, timeout=120)
            destino.write_bytes(dxf_para_svg(dxf))
        return destino, self.mime


def _executar_conversor(cmd: str, entrada: Path, saida: Path, timeout: int) -> None:
    """Roda um conversor externo (DWG, STEP) configurado pelo administrador."""
    comando = [p.format(entrada=str(entrada), saida=str(saida)) for p in shlex.split(cmd)]
    # Lista de argumentos, sem shell: o nome do arquivo não vira comando.
    subprocess.run(comando, check=True, timeout=timeout,
                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if not saida.is_file():
        raise ConversaoIndisponivel(f"o conversor não produziu o {saida.suffix[1:].upper()}")


class Modelo3dProvider(DocumentViewerProvider):
    nome, modo = "webgl", "modelo3d"
    extensoes = (".stl", ".obj", ".glb")
    _MIMES = {".stl": "model/stl", ".obj": "model/obj", ".glb": "model/gltf-binary"}
    # O STEP convertido (StepProvider) reaproveita os mesmos formatos.
    _MIMES_POR_FORMATO = {ext[1:]: mime for ext, mime in _MIMES.items()}
    original = True

    def descrever(self, arquivo):
        return Visualizacao(self.modo, self.nome, True,
                            self._MIMES[Path(arquivo.arquivo_nome).suffix.lower()])

    def conteudo(self, db, arquivo, caminho):
        return caminho, self._MIMES[Path(arquivo.arquivo_nome).suffix.lower()]


class IfcProvider(DocumentViewerProvider):
    """IFC (BIM) desenhado no navegador pelo web-ifc (MPL-2.0) — ADR 0010.

    O servidor entrega o original, como no STL: a geometria do IFC (extrusões,
    booleanas, B-rep) é calculada pelo WASM do web-ifc no cliente, carregado
    só por quem abre um IFC. Sem dependência nova no servidor.
    """

    nome, modo, extensoes = "web-ifc", "modelo3d", (".ifc",)
    # ISO 10303-21 (o "STEP físico" em que o IFC é escrito). Não há tipo
    # registrado para IFC; este é o que os exportadores usam.
    mime = "application/x-step"
    original = True

    def descrever(self, arquivo):
        return Visualizacao(
            self.modo, self.nome, True, self.mime,
            aviso="Modelo IFC processado no navegador: modelos grandes podem levar "
                  "alguns segundos. Propriedades BIM não são exibidas na prévia.",
        )


class StepProvider(DocumentViewerProvider):
    """STEP (AP203/AP214/AP242) → malha por conversor externo. Ver ADR 0010.

    Não há leitor STEP de B-rep leve com licença tranquila para embutir
    (OCCT/occt-import-js é LGPL-2.1 e ~8 MB de WASM). Por isso o caminho é o
    do DWG: `STEP_CONVERSOR_CMD` com `{entrada}` e `{saida}`, escolhido por
    quem instala (FreeCAD, gmsh, script OCCT…), que grava a malha no formato
    de `STEP_CONVERSOR_SAIDA` — e o visualizador WebGL que já existe a desenha.
    """

    nome, modo, extensoes = "step-externo", "modelo3d", (".step", ".stp")

    def _saida(self) -> str:
        fmt = config.STEP_CONVERSOR_SAIDA
        return fmt if fmt in Modelo3dProvider._MIMES_POR_FORMATO else "stl"

    def descrever(self, arquivo):
        if not config.STEP_CONVERSOR_CMD:
            return Visualizacao(
                self.modo, self.nome, False,
                motivo="Prévia de STEP exige um conversor externo configurado "
                       "(STEP_CONVERSOR_CMD). Baixe o arquivo para abri-lo.",
            )
        return Visualizacao(self.modo, self.nome, True,
                            Modelo3dProvider._MIMES_POR_FORMATO[self._saida()],
                            aviso="Malha convertida do STEP: a prévia mostra a forma, "
                                  "sem a precisão do sólido original.")

    def conteudo(self, db, arquivo, caminho):
        if not config.STEP_CONVERSOR_CMD:
            raise ConversaoIndisponivel("conversor de STEP não configurado")
        fmt = self._saida()
        destino = _cache(arquivo, f".{fmt}")
        if not destino.is_file():
            with tempfile.TemporaryDirectory() as tmp:
                malha = Path(tmp) / f"convertido.{fmt}"
                _executar_conversor(config.STEP_CONVERSOR_CMD, caminho, malha, timeout=300)
                destino.write_bytes(malha.read_bytes())
        return destino, Modelo3dProvider._MIMES_POR_FORMATO[fmt]


PROVEDORES: tuple[DocumentViewerProvider, ...] = (
    PdfProvider(), ImagemProvider(), TextoProvider(), OfficeTextoProvider(),
    DxfProvider(), DwgProvider(), Modelo3dProvider(), IfcProvider(), StepProvider(),
)
_POR_EXTENSAO = {ext: p for p in PROVEDORES for ext in p.extensoes}


def provedor_para(nome_arquivo: str) -> Optional[DocumentViewerProvider]:
    return _POR_EXTENSAO.get(Path(nome_arquivo).suffix.lower())


def descrever(arquivo) -> Visualizacao:
    p = provedor_para(arquivo.arquivo_nome)
    if p is None:
        return Visualizacao(None, "nenhum", False,
                            motivo="Sem prévia para este formato. Baixe o arquivo para abri-lo.")
    return p.descrever(arquivo)


__all__ = [
    "ConversaoIndisponivel", "DocumentViewerProvider", "PROVEDORES", "Visualizacao",
    "descrever", "dxf_para_svg", "provedor_para",
]
