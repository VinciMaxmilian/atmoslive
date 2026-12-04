"""Integridade de arquivo (FASE 8).

Checksum SHA-256, tamanho, MIME e extensão de cada arquivo, para:

- **verificar** que o que está no disco é o que foi enviado (bit rot, cópia
  malfeita, restauração de backup incompleta);
- **detectar duplicados** — o mesmo conteúdo enviado duas vezes. O plano é
  explícito: avisar, não bloquear. Reenviar o mesmo arquivo é legítimo (um
  desenho que não mudou entre revisões, por exemplo).

SHA-256 e não MD5/SHA-1: os dois têm colisão prática, e um checksum que pode
ser forjado não serve como evidência de integridade.
"""
import hashlib
import mimetypes
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

# 1 MiB: mesmo tamanho de chunk do upload. Arquivo de 2 GB não pode ser lido
# de uma vez para a memória só para calcular o hash.
_BLOCO = 1024 * 1024


def calcular_sha256(caminho: Path) -> str:
    digest = hashlib.sha256()
    with open(caminho, "rb") as f:
        while bloco := f.read(_BLOCO):
            digest.update(bloco)
    return digest.hexdigest()


def detectar_mime(nome: str) -> Optional[str]:
    """MIME pelo nome do arquivo.

    Palpite pela extensão, não inspeção de conteúdo — é metadado para exibição
    e escolha de visualizador. A validação de MIME **real** (magic bytes), que
    é controle de segurança, é da FASE 68 e não deve se apoiar nisto.
    """
    tipo, _ = mimetypes.guess_type(nome)
    return tipo


def metadados(caminho: Path, nome_original: str) -> dict:
    """Tudo que a FASE 8 grava sobre um arquivo recém-chegado."""
    return {
        "checksum_sha256": calcular_sha256(caminho),
        "tamanho_bytes": caminho.stat().st_size,
        "mime_type": detectar_mime(nome_original),
        "extensao": Path(nome_original).suffix.lower() or None,
    }


def duplicados(db: Session, checksum: str, ignorar_id: Optional[int] = None) -> list:
    """Outros arquivos com o mesmo conteúdo. Serve para AVISAR, não barrar."""
    from indoc.documents.models import DocumentoArquivo

    if not checksum:
        return []
    q = db.query(DocumentoArquivo).filter(
        DocumentoArquivo.checksum_sha256 == checksum
    )
    if ignorar_id is not None:
        q = q.filter(DocumentoArquivo.id != ignorar_id)
    return q.all()


def verificar(caminho: Path, esperado: Optional[str]) -> dict:
    """Confere o arquivo em disco contra o checksum gravado.

    Três desfechos distintos, porque significam coisas diferentes:

    - `ausente`     — o registro existe mas o arquivo sumiu do storage;
    - `sem_registro`— arquivo anterior à FASE 8, nunca teve checksum;
    - `integro` / `corrompido`.
    """
    if not caminho.is_file():
        return {"situacao": "ausente", "integro": False,
                "checksum_esperado": esperado, "checksum_atual": None}

    atual = calcular_sha256(caminho)
    if not esperado:
        return {"situacao": "sem_registro", "integro": None,
                "checksum_esperado": None, "checksum_atual": atual,
                "tamanho_bytes": caminho.stat().st_size}

    integro = atual == esperado
    return {
        "situacao": "integro" if integro else "corrompido",
        "integro": integro,
        "checksum_esperado": esperado,
        "checksum_atual": atual,
        "tamanho_bytes": caminho.stat().st_size,
    }


def verificar_chave(chave: str, esperado: Optional[str]) -> dict:
    """`verificar` sobre a chave no storage (FASE 59).

    Chave inválida conta como ausente: um registro que aponta para fora do
    acervo não tem arquivo nenhum que possa ser conferido.
    """
    from indoc import storage

    try:
        with storage.obter().caminho_local(chave) as caminho:
            return verificar(caminho, esperado)
    except (storage.ArquivoAusente, storage.ChaveInvalida):
        return {"situacao": "ausente", "integro": False,
                "checksum_esperado": esperado, "checksum_atual": None}


__all__ = [
    "calcular_sha256",
    "verificar_chave",
    "detectar_mime",
    "metadados",
    "duplicados",
    "verificar",
]
