"""Varredura antivírus de arquivos (FASE 60).

O arquivo é verificado **antes** de entrar no acervo, ainda na área
temporária. Desfechos gravados em `DocumentoArquivo.antivirus_status`:

- `limpo`      — liberado;
- `infectado`  — vai para `quarentena/…` no storage e nunca é servido;
- `erro`       — o antivírus não respondeu. Com `ANTIVIRUS_FALHA_BLOQUEIA`
  (padrão) o arquivo fica indisponível até uma nova verificação dar `limpo`:
  um scanner fora do ar não pode virar porta aberta;
- `pendente`   — reservado para varredura assíncrona; hoje a verificação é
  síncrona dentro do processamento do upload.

Nulo significa "não verificado" — antivírus desligado ou arquivo anterior à
fase — e não bloqueia: ligar o antivírus não pode sumir com o acervo antigo.
`POST /antivirus/reverificar` varre esses arquivos quando o admin quiser.

Provedores: `clamav` (clamd por TCP, protocolo INSTREAM — sem dependência
Python) e `eicar`, que só reconhece a assinatura de teste EICAR e serve para
validar o pipeline sem instalar nada.
"""
from __future__ import annotations

import logging
import socket
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import config

logger = logging.getLogger("indoc.antivirus")

BLOCO = 64 * 1024
PASTA_QUARENTENA = "quarentena"

# Assinatura de teste padronizada (eicar.org): inofensiva, todo antivírus a
# reconhece. Montada em partes para este arquivo não ser ele mesmo detectado.
EICAR = (b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$" + b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*")


class StatusAntivirus(StrEnum):
    PENDENTE = "pendente"
    LIMPO = "limpo"
    INFECTADO = "infectado"
    ERRO = "erro"


@dataclass
class Resultado:
    status: StatusAntivirus
    assinatura: str | None = None
    detalhe: str | None = None


class Provedor:
    nome = "base"

    def verificar(self, caminho: Path) -> Resultado:  # pragma: no cover - abstrato
        raise NotImplementedError

    def ping(self) -> bool:
        return True


class EicarProvedor(Provedor):
    """Detector mínimo: só a assinatura EICAR. Para teste e homologação."""

    nome = "eicar"
    assinatura, rotulo = EICAR, "Eicar-Test-Signature"

    def verificar(self, caminho: Path) -> Resultado:
        anterior = b""
        with open(caminho, "rb") as f:
            while bloco := f.read(BLOCO):
                # Guarda o fim do bloco anterior: a assinatura pode cair na emenda.
                if self.assinatura in anterior + bloco:
                    return Resultado(StatusAntivirus.INFECTADO, self.rotulo)
                anterior = bloco[-len(self.assinatura):]
        return Resultado(StatusAntivirus.LIMPO)


class ClamAVProvedor(Provedor):
    """clamd via TCP. O arquivo é enviado em blocos (INSTREAM): o clamd não
    precisa enxergar o filesystem da aplicação."""

    nome = "clamav"

    def __init__(self, host: str, porta: int, timeout: float):
        self.host, self.porta, self.timeout = host, porta, timeout

    def _conectar(self) -> socket.socket:
        return socket.create_connection((self.host, self.porta), timeout=self.timeout)

    @staticmethod
    def _resposta(s: socket.socket) -> str:
        partes = []
        while True:
            dado = s.recv(4096)
            if not dado:
                break
            partes.append(dado)
            if dado.endswith(b"\0"):
                break
        return b"".join(partes).rstrip(b"\0").decode("utf-8", "replace").strip()

    def ping(self) -> bool:
        try:
            with self._conectar() as s:
                s.sendall(b"zPING\0")
                return self._resposta(s) == "PONG"
        except OSError:
            return False

    def verificar(self, caminho: Path) -> Resultado:
        try:
            with self._conectar() as s, open(caminho, "rb") as f:
                s.sendall(b"zINSTREAM\0")
                while bloco := f.read(BLOCO):
                    s.sendall(len(bloco).to_bytes(4, "big") + bloco)
                s.sendall(b"\0\0\0\0")
                resposta = self._resposta(s)
        except OSError as exc:
            logger.warning("ClamAV indisponível: %s", exc)
            return Resultado(StatusAntivirus.ERRO, detalhe=f"clamd indisponível: {exc}")
        return interpretar(resposta)


def interpretar(resposta: str) -> Resultado:
    """`stream: OK` | `stream: <assinatura> FOUND` | `… ERROR`."""
    corpo = resposta.split(":", 1)[1].strip() if ":" in resposta else resposta
    if corpo == "OK":
        return Resultado(StatusAntivirus.LIMPO)
    if corpo.endswith("FOUND"):
        return Resultado(StatusAntivirus.INFECTADO, corpo[: -len("FOUND")].strip())
    return Resultado(StatusAntivirus.ERRO, detalhe=resposta[:300] or "resposta vazia do clamd")


def provedor() -> Provedor | None:
    tipo = config.ANTIVIRUS_PROVIDER
    if tipo in ("", "nenhum"):
        return None
    if tipo == "clamav":
        return ClamAVProvedor(config.CLAMAV_HOST, config.CLAMAV_PORTA, config.CLAMAV_TIMEOUT)
    if tipo == "eicar":
        return EicarProvedor()
    raise ValueError(f"ANTIVIRUS_PROVIDER desconhecido: {tipo!r}")


def verificar(caminho: Path) -> Resultado | None:
    """Varre um arquivo local. `None` quando o antivírus está desligado."""
    p = provedor()
    if p is None:
        return None
    try:
        return p.verificar(caminho)
    except Exception as exc:  # o scanner nunca derruba o upload
        logger.exception("Falha inesperada no antivírus")
        return Resultado(StatusAntivirus.ERRO, detalhe=str(exc)[:300])


def bloqueado(status: str | None) -> bool:
    if status in (None, StatusAntivirus.LIMPO):
        return False
    if status == StatusAntivirus.ERRO:
        return config.ANTIVIRUS_FALHA_BLOQUEIA
    return True  # infectado, pendente


def motivo_bloqueio(status: str | None) -> str:
    if status == StatusAntivirus.INFECTADO:
        return "Arquivo bloqueado: o antivírus encontrou ameaça"
    if status == StatusAntivirus.PENDENTE:
        return "Arquivo aguardando verificação antivírus"
    return "Arquivo bloqueado: a verificação antivírus não pôde ser concluída"


def exigir_disponivel(arquivo) -> None:
    """423 Locked para arquivo que o antivírus não liberou."""
    status = getattr(arquivo, "antivirus_status", None)
    if bloqueado(status):
        from fastapi import HTTPException

        raise HTTPException(423, motivo_bloqueio(status))


def aplicar(arquivo, resultado: Resultado | None) -> None:
    """Grava o desfecho no registro do arquivo."""
    from indoc.core.time import utcnow

    if resultado is None:
        return
    arquivo.antivirus_status = resultado.status.value
    arquivo.antivirus_assinatura = resultado.assinatura
    arquivo.antivirus_detalhe = resultado.detalhe
    arquivo.antivirus_em = utcnow()
