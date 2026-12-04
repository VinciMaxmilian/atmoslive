"""Arquivos guardados pelo módulo Pessoas, no mesmo storage do núcleo
(disco local ou S3/MinIO — ver `indoc.storage`)."""
import mimetypes
from typing import Optional

from fastapi import HTTPException, UploadFile
from sqlalchemy.orm import Session

import config
from atmos.pessoas.models import Pessoa, PessoaArquivo
from atmos.plataforma import service as plataforma
from indoc import storage

TIPOS_IMAGEM = ("image/jpeg", "image/png", "image/webp", "image/gif")
EXTENSOES_PERMITIDAS = {".pdf", ".jpg", ".jpeg", ".png", ".webp", ".gif", ".doc", ".docx",
                        ".xls", ".xlsx", ".odt", ".txt"}


def salvar(db: Session, pessoa: Pessoa, arquivo: UploadFile, usuario_id: Optional[int],
           so_imagem: bool = False) -> PessoaArquivo:
    nome = (arquivo.filename or "arquivo").replace("\\", "/").split("/")[-1][:200]
    ext = ("." + nome.rsplit(".", 1)[-1].lower()) if "." in nome else ""
    if ext not in EXTENSOES_PERMITIDAS:
        raise HTTPException(415, f"Extensão não permitida: {ext or '(nenhuma)'}")
    mime = arquivo.content_type or mimetypes.guess_type(nome)[0] or "application/octet-stream"
    if so_imagem and mime not in TIPOS_IMAGEM:
        raise HTTPException(415, "A foto precisa ser uma imagem (JPG, PNG, WEBP ou GIF)")
    dados = arquivo.file.read(config.MAX_UPLOAD_BYTES + 1)
    if len(dados) > config.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Arquivo acima do limite de upload")
    try:
        plataforma.verificar_limite(db, "armazenamento_mb", len(dados) // (1024 * 1024))
    except plataforma.LimiteAtingido as e:
        raise HTTPException(402, str(e)) from None
    st = storage.obter()
    chave = st.reservar(f"pessoas/{pessoa.id}", nome)
    st.gravar_bytes(chave, dados)
    a = PessoaArquivo(pessoa_id=pessoa.id, nome=nome, chave=chave, mime=mime,
                      tamanho_bytes=len(dados), criado_por_id=usuario_id)
    db.add(a)
    db.commit()
    db.refresh(a)
    return a


def resposta(a: Optional[PessoaArquivo], inline: bool = False):
    if a is None:
        raise HTTPException(404, "Arquivo não encontrado")
    try:
        return storage.obter().resposta(a.chave, a.nome, a.mime or "application/octet-stream",
                                        inline=inline)
    except storage.ArquivoAusente:
        raise HTTPException(410, "Arquivo não está mais no armazenamento") from None
