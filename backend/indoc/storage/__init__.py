"""Armazenamento de arquivos (FASE 59). Uso:

    from indoc import storage
    st = storage.obter()
    chave = st.reservar(pasta, nome)
    st.gravar(chave, arquivo_temporario)
    with st.caminho_local(chave) as caminho: ...

O provedor vem de `STORAGE_PROVIDER` (`local` | `s3`) e é criado uma vez por
processo. Testes trocam com `definir(...)`.
"""
from __future__ import annotations

from indoc.storage.base import (  # noqa: F401 - API pública do pacote
    ArquivoAusente,
    ChaveInvalida,
    StorageProvider,
    juntar,
    normalizar,
)

_atual: StorageProvider | None = None


def _criar() -> StorageProvider:
    import config

    tipo = config.STORAGE_PROVIDER
    if tipo == "local":
        from indoc.storage.local import LocalStorageProvider

        return LocalStorageProvider(config.UPLOAD_DIR)
    if tipo == "s3":
        from indoc.storage.s3 import S3StorageProvider

        return S3StorageProvider(
            config.STORAGE_S3_BUCKET, prefixo=config.STORAGE_S3_PREFIXO,
            endpoint_url=config.STORAGE_S3_ENDPOINT, region_name=config.STORAGE_S3_REGIAO,
        )
    raise ValueError(f"STORAGE_PROVIDER desconhecido: {tipo!r} (use local ou s3)")


def obter() -> StorageProvider:
    global _atual
    if _atual is None:
        _atual = _criar()
    return _atual


def definir(provedor: StorageProvider | None) -> None:
    """Troca o provedor do processo (testes); `None` volta ao configurado."""
    global _atual
    _atual = provedor


def pasta_revisao(amb: str, area: str, proj: str, doc_nome: str, rev_label: str) -> str:
    """Prefixo da revisão: `{Ambiente}/{Área}/{Projeto}/{Documento}/Rev {N}`.

    Mesmo desenho de pastas de sempre — no disco local o acervo continua
    navegável por quem abre o diretório.
    """
    from utils import slugify

    return juntar(slugify(amb), slugify(area), slugify(proj), slugify(doc_nome),
                  f"Rev {slugify(rev_label)}")
