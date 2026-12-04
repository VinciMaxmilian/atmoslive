"""Armazenamento em disco local — o comportamento histórico do `UPLOAD_DIR`."""
from __future__ import annotations

import os
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

from fastapi.responses import FileResponse, Response

from indoc.storage.base import ArquivoAusente, ChaveInvalida, StorageProvider, candidatos, normalizar


class LocalStorageProvider(StorageProvider):
    nome = "local"

    def __init__(self, raiz: Path):
        self.raiz = Path(raiz).resolve()

    def _caminho(self, chave: str) -> Path:
        alvo = (self.raiz / normalizar(chave)).resolve()
        # Defesa em profundidade: normalizar já recusa `..`, mas um link
        # simbólico dentro da raiz ainda poderia apontar para fora.
        if alvo != self.raiz and self.raiz not in alvo.parents:
            raise ChaveInvalida(f"chave fora do armazenamento: {chave!r}")
        return alvo

    def reservar(self, pasta: str, nome: str) -> str:
        # O_EXCL torna a reserva atômica: duas gravações concorrentes nunca
        # recebem a mesma chave.
        for chave in candidatos(pasta, nome):
            alvo = self._caminho(chave)
            alvo.parent.mkdir(parents=True, exist_ok=True)
            try:
                fd = os.open(alvo, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                continue
            os.close(fd)
            return chave
        raise AssertionError("inalcançável")

    def gravar(self, chave: str, origem: Path, mover: bool = True) -> None:
        alvo = self._caminho(chave)
        alvo.parent.mkdir(parents=True, exist_ok=True)
        if mover:
            try:
                # Mesmo filesystem (tmp fica sob a raiz): rename barato.
                os.replace(origem, alvo)
                return
            except OSError:
                shutil.move(str(origem), str(alvo))
                return
        shutil.copyfile(origem, alvo)

    def gravar_bytes(self, chave: str, dados: bytes) -> None:
        alvo = self._caminho(chave)
        alvo.parent.mkdir(parents=True, exist_ok=True)
        alvo.write_bytes(dados)

    def _existente(self, chave: str) -> Path:
        alvo = self._caminho(chave)
        if not alvo.is_file():
            raise ArquivoAusente(chave)
        return alvo

    def abrir(self, chave: str) -> BinaryIO:
        return open(self._existente(chave), "rb")

    def existe(self, chave: str) -> bool:
        try:
            return self._caminho(chave).is_file()
        except ChaveInvalida:
            return False

    def tamanho(self, chave: str) -> int:
        return self._existente(chave).stat().st_size

    def remover(self, chave: str) -> None:
        self._caminho(chave).unlink(missing_ok=True)

    @contextmanager
    def caminho_local(self, chave: str) -> Iterator[Path]:
        yield self._existente(chave)

    def resposta(self, chave: str, nome: str, media_type: str,
                 headers: dict | None = None, inline: bool = False) -> Response:
        return FileResponse(self._existente(chave), filename=nome,
                            media_type=media_type, headers=headers,
                            content_disposition_type="inline" if inline else "attachment")
