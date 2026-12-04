"""Contrato do armazenamento de arquivos (FASE 59).

Todo arquivo de negócio é identificado por uma **chave**: caminho relativo com
`/`, o mesmo valor que já vivia em `DocumentoArquivo.arquivo_path`. Quem grava
e lê passa só a chave; onde ela mora (disco, S3, MinIO…) é problema do
provedor configurado. Trocar de provedor não muda nenhuma outra parte da
aplicação — só migrar os objetos de um lado para o outro.

Fica de fora, de propósito, o que é **área de trabalho local**: a pasta
temporária de upload (`UPLOAD_DIR/tmp`) e os caches de visualização. Esses
são rascunho de processo, não acervo, e continuam em disco.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from fastapi.responses import Response


class ArquivoAusente(FileNotFoundError):
    """A chave não existe no armazenamento."""


class ChaveInvalida(ValueError):
    """Chave que escaparia do armazenamento (absoluta, com `..`, vazia)."""


def normalizar(chave: str) -> str:
    """Valida a chave e devolve a forma canônica (`a/b/c.pdf`).

    Registro antigo ou corrompido no banco nunca pode virar leitura arbitrária:
    a validação é a mesma em todos os provedores.
    """
    if not chave or not isinstance(chave, str):
        raise ChaveInvalida("chave vazia")
    bruta = chave.replace("\\", "/")
    if bruta.startswith("/") or (len(bruta) > 1 and bruta[1] == ":"):
        raise ChaveInvalida(f"chave absoluta: {chave!r}")
    partes = [p for p in PurePosixPath(bruta).parts if p not in ("", ".")]
    if not partes or any(p == ".." for p in partes):
        raise ChaveInvalida(f"chave fora do armazenamento: {chave!r}")
    return "/".join(partes)


def juntar(*partes: str) -> str:
    return normalizar("/".join(p.strip("/") for p in partes if p))


def candidatos(pasta: str, nome: str) -> Iterator[str]:
    """`nome`, `nome (1)`, `nome (2)`… — a mesma regra do disco local."""
    stem, sufixo = PurePosixPath(nome).stem, PurePosixPath(nome).suffix
    i = 0
    while True:
        yield juntar(pasta, nome if i == 0 else f"{stem} ({i}){sufixo}")
        i += 1


class StorageProvider(ABC):
    """O que a aplicação precisa de um armazenamento — e nada além."""

    nome: str = "abstrato"

    @abstractmethod
    def reservar(self, pasta: str, nome: str) -> str:
        """Devolve uma chave livre em `pasta` para `nome` (sem sobrescrever)."""

    @abstractmethod
    def gravar(self, chave: str, origem: Path, mover: bool = True) -> None:
        """Copia (ou move) um arquivo local para a chave."""

    @abstractmethod
    def gravar_bytes(self, chave: str, dados: bytes) -> None: ...

    @abstractmethod
    def abrir(self, chave: str) -> BinaryIO:
        """Fluxo binário de leitura. Levanta `ArquivoAusente`."""

    @abstractmethod
    def existe(self, chave: str) -> bool: ...

    @abstractmethod
    def tamanho(self, chave: str) -> int: ...

    @abstractmethod
    def remover(self, chave: str) -> None:
        """Remove a chave; ausente não é erro."""

    @abstractmethod
    @contextmanager
    def caminho_local(self, chave: str) -> Iterator[Path]:
        """Caminho em disco com o conteúdo da chave, válido dentro do `with`.

        Para bibliotecas que só aceitam arquivo (pypdf, Pillow, ezdxf). O
        provedor local devolve o próprio arquivo; os remotos baixam para um
        temporário que some na saída.
        """

    def ler_bytes(self, chave: str) -> bytes:
        with self.abrir(chave) as f:
            return f.read()

    @abstractmethod
    def resposta(self, chave: str, nome: str, media_type: str,
                 headers: dict | None = None, inline: bool = False) -> Response:
        """Resposta HTTP com o conteúdo, em streaming quando der.

        `inline` exibe no navegador (visualizador); o padrão é anexo.
        """
