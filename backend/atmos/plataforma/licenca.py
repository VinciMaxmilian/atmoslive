"""Licença da instalação.

A instalação roda na máquina do cliente, com o banco do cliente: qualquer
coisa gravada só no banco (módulos ligados, limites) o próprio cliente poderia
mudar. Por isso, quando há uma chave pública configurada, módulos e limites
vêm de um token assinado pelo fornecedor (JWT EdDSA/Ed25519). A chave privada
nunca está na instalação — fica com quem emite (ver `scripts/licenca.py`).

Sem `ATMOS_LICENCA_CHAVE_PUBLICA` a instalação está em **modo livre**: o
administrador liga e desliga módulos à vontade (desenvolvimento, demonstração,
instalação própria).
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

import jwt

import config
from atmos.plataforma.catalogo import LIMITES, MODULOS

EMISSOR = "atmos"


class LicencaInvalida(ValueError):
    pass


@dataclass
class Licenca:
    organizacao: str
    modulos: list[str]
    limites: dict[str, int] = field(default_factory=dict)
    integracoes: Optional[bool] = None
    expira_em: Optional[datetime] = None
    emitida_em: Optional[datetime] = None

    def publica(self) -> dict:
        return {
            "organizacao": self.organizacao,
            "modulos": self.modulos,
            "limites": self.limites,
            "integracoes": self.integracoes,
            "expira_em": self.expira_em.isoformat() if self.expira_em else None,
            "emitida_em": self.emitida_em.isoformat() if self.emitida_em else None,
        }


def modo_livre() -> bool:
    return not config.ATMOS_LICENCA_CHAVE_PUBLICA


def ler(token: str, chave_publica: Optional[str] = None) -> Licenca:
    chave = chave_publica or config.ATMOS_LICENCA_CHAVE_PUBLICA
    if not chave:
        raise LicencaInvalida("Nenhuma chave pública de licença configurada")
    try:
        dados = jwt.decode(token, chave, algorithms=["EdDSA"], issuer=EMISSOR,
                           options={"require": ["exp", "iat", "iss"]})
    except jwt.ExpiredSignatureError:
        raise LicencaInvalida("Licença expirada") from None
    except jwt.PyJWTError as e:
        raise LicencaInvalida(f"Licença inválida: {e}") from None

    modulos = [m for m in dados.get("modulos", []) if m in MODULOS]
    if not modulos:
        raise LicencaInvalida("Licença sem módulos válidos")
    limites = {k: int(v) for k, v in (dados.get("limites") or {}).items() if k in LIMITES}
    return Licenca(
        organizacao=str(dados.get("org", "")),
        modulos=modulos,
        limites=limites,
        integracoes=dados.get("integracoes"),
        expira_em=datetime.fromtimestamp(dados["exp"], tz=timezone.utc).replace(tzinfo=None),
        emitida_em=datetime.fromtimestamp(dados["iat"], tz=timezone.utc).replace(tzinfo=None),
    )


def emitir(chave_privada_pem: str, *, organizacao: str, modulos: list[str],
           limites: dict[str, int] | None = None, integracoes: Optional[bool] = None,
           validade_dias: int = 365) -> str:
    """Lado do fornecedor. Fica aqui para os testes e o script usarem a mesma regra."""
    agora = int(datetime.now(timezone.utc).timestamp())
    corpo = {
        "iss": EMISSOR, "org": organizacao, "modulos": modulos,
        "limites": limites or {}, "iat": agora, "exp": agora + validade_dias * 86400,
    }
    if integracoes is not None:
        corpo["integracoes"] = integracoes
    return jwt.encode(corpo, chave_privada_pem, algorithm="EdDSA")


def gerar_par_de_chaves() -> tuple[str, str]:
    """(privada_pem, publica_pem) Ed25519."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    priv = Ed25519PrivateKey.generate()
    priv_pem = priv.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()).decode()
    pub_pem = priv.public_key().public_bytes(serialization.Encoding.PEM,
                                             serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    return priv_pem, pub_pem
