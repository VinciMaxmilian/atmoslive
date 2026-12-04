"""Armazenamento em objeto compatível com S3: AWS S3, MinIO, Ceph, R2…

`boto3` é dependência opcional — só quem configura `STORAGE_PROVIDER=s3`
precisa instalá-la. O cliente pode ser injetado, o que permite testar sem
rede e sem a biblioteca.

Azure Blob tem API própria; quando for preciso, entra como outro provedor
implementando `StorageProvider` (ou via o gateway S3 do próprio Azure).
"""
from __future__ import annotations

import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO
from urllib.parse import quote

from fastapi.responses import Response, StreamingResponse

from indoc.storage.base import ArquivoAusente, StorageProvider, candidatos, normalizar

TAMANHO_BLOCO = 1024 * 1024


def _ausente(exc: Exception) -> bool:
    """Erro de "não existe" do botocore (404/NoSuchKey) ou do cliente falso."""
    if isinstance(exc, (KeyError, FileNotFoundError)):
        return True
    codigo = str(getattr(exc, "response", {}).get("Error", {}).get("Code", ""))
    return codigo in ("404", "NoSuchKey", "NotFound")


class S3StorageProvider(StorageProvider):
    nome = "s3"

    def __init__(self, bucket: str, prefixo: str = "", cliente=None, **opcoes):
        if not bucket:
            raise ValueError("STORAGE_S3_BUCKET é obrigatório com STORAGE_PROVIDER=s3")
        self.bucket = bucket
        self.prefixo = prefixo.strip("/")
        if cliente is None:
            try:
                import boto3
            except ImportError as exc:  # pragma: no cover - depende do ambiente
                raise RuntimeError(
                    "STORAGE_PROVIDER=s3 exige o pacote boto3 (pip install boto3)"
                ) from exc
            cliente = boto3.client("s3", **{k: v for k, v in opcoes.items() if v})
        self.cliente = cliente

    def _objeto(self, chave: str) -> str:
        chave = normalizar(chave)
        return f"{self.prefixo}/{chave}" if self.prefixo else chave

    def reservar(self, pasta: str, nome: str) -> str:
        # S3 não tem criação exclusiva portátil: a reserva é "primeira chave
        # livre". A colisão exigiria dois envios do mesmo nome, no mesmo
        # documento e revisão, no mesmo instante — e o processamento de
        # upload já é serializado por documento.
        for chave in candidatos(pasta, nome):
            if not self.existe(chave):
                return chave
        raise AssertionError("inalcançável")

    def gravar(self, chave: str, origem: Path, mover: bool = True) -> None:
        self.cliente.upload_file(str(origem), self.bucket, self._objeto(chave))
        if mover:
            Path(origem).unlink(missing_ok=True)

    def gravar_bytes(self, chave: str, dados: bytes) -> None:
        self.cliente.put_object(Bucket=self.bucket, Key=self._objeto(chave), Body=dados)

    def _get(self, chave: str):
        try:
            return self.cliente.get_object(Bucket=self.bucket, Key=self._objeto(chave))
        except Exception as exc:
            if _ausente(exc):
                raise ArquivoAusente(chave) from None
            raise

    def abrir(self, chave: str) -> BinaryIO:
        return self._get(chave)["Body"]

    def existe(self, chave: str) -> bool:
        try:
            self.cliente.head_object(Bucket=self.bucket, Key=self._objeto(chave))
            return True
        except Exception as exc:
            if _ausente(exc):
                return False
            raise

    def tamanho(self, chave: str) -> int:
        try:
            cab = self.cliente.head_object(Bucket=self.bucket, Key=self._objeto(chave))
        except Exception as exc:
            if _ausente(exc):
                raise ArquivoAusente(chave) from None
            raise
        return int(cab["ContentLength"])

    def remover(self, chave: str) -> None:
        self.cliente.delete_object(Bucket=self.bucket, Key=self._objeto(chave))

    @contextmanager
    def caminho_local(self, chave: str) -> Iterator[Path]:
        corpo = self.abrir(chave)
        sufixo = Path(chave).suffix
        with tempfile.TemporaryDirectory(prefix="indoc-s3-") as pasta:
            destino = Path(pasta) / f"arquivo{sufixo}"
            with open(destino, "wb") as f:
                while bloco := corpo.read(TAMANHO_BLOCO):
                    f.write(bloco)
            yield destino

    def resposta(self, chave: str, nome: str, media_type: str,
                 headers: dict | None = None, inline: bool = False) -> Response:
        corpo = self.abrir(chave)

        def blocos():
            try:
                while bloco := corpo.read(TAMANHO_BLOCO):
                    yield bloco
            finally:
                fechar = getattr(corpo, "close", None)
                if fechar:
                    fechar()

        tipo = "inline" if inline else "attachment"
        cab = {"Content-Disposition": f"{tipo}; filename*=UTF-8''{quote(nome)}"}
        cab.update(headers or {})
        return StreamingResponse(blocos(), media_type=media_type, headers=cab)
