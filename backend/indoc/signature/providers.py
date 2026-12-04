"""Provedores de assinatura (FASE 36).

`SignatureProvider` é o contrato. Hoje só a `interna` funciona; os externos
estão declarados para que a integração futura seja escrever o provedor, não
mexer no resto.

## O que a assinatura interna É e o que NÃO É

É uma **assinatura eletrônica simples**: identifica quem assinou (usuário
autenticado que reconfirmou a senha), quando, de onde, e o que exatamente
assinou (o manifesto com os SHA-256). Serve para controle interno de
aprovação e rastreabilidade.

NÃO é assinatura digital qualificada (ICP-Brasil, MP 2.200-2/2001) e o
sistema não afirma o contrário: a resposta da API carrega
`validade_juridica_externa=False` e a tela diz isso. Para efeito perante
terceiros, configura-se um provedor externo.
"""
import hashlib
import hmac
from dataclasses import dataclass
from typing import Optional

import config


@dataclass
class ResultadoAssinatura:
    selo: str
    referencia_externa: Optional[str] = None


class SignatureProvider:
    nome = "base"
    rotulo = ""
    validade_juridica_externa = False
    descricao = ""

    def disponivel(self) -> bool:
        return False

    def assinar(self, manifesto_canonico: bytes, signatario_id: int,
                instante_iso: str) -> ResultadoAssinatura:  # pragma: no cover
        raise NotImplementedError

    def verificar_selo(self, manifesto_canonico: bytes, signatario_id: int,
                       instante_iso: str, selo: str) -> bool:  # pragma: no cover
        raise NotImplementedError


class AssinaturaInterna(SignatureProvider):
    nome = "interna"
    rotulo = "Assinatura eletrônica interna"
    descricao = ("Registro de autoria e integridade dentro do Indoc. Não é "
                 "assinatura digital ICP-Brasil e não tem validade jurídica "
                 "perante terceiros por si só.")

    def disponivel(self) -> bool:
        return True

    def _selo(self, manifesto_canonico: bytes, signatario_id: int, instante_iso: str) -> str:
        msg = manifesto_canonico + f"|{signatario_id}|{instante_iso}".encode()
        # Chave derivada, não a SECRET_KEY crua: um vazamento de selo não
        # ajuda a forjar token de sessão, que usa a mesma chave mestra.
        chave = hashlib.sha256(b"indoc-assinatura|" + config.SECRET_KEY.encode()).digest()
        return hmac.new(chave, msg, hashlib.sha256).hexdigest()

    def assinar(self, manifesto_canonico, signatario_id, instante_iso):
        return ResultadoAssinatura(self._selo(manifesto_canonico, signatario_id, instante_iso))

    def verificar_selo(self, manifesto_canonico, signatario_id, instante_iso, selo):
        return hmac.compare_digest(
            self._selo(manifesto_canonico, signatario_id, instante_iso), selo or "")


class ExternoNaoConfigurado(SignatureProvider):
    """Provedor previsto, ainda sem integração. Aparece na lista como indisponível."""

    validade_juridica_externa = True

    def __init__(self, nome: str, rotulo: str, descricao: str):
        self.nome, self.rotulo, self.descricao = nome, rotulo, descricao


PROVEDORES: dict[str, SignatureProvider] = {
    p.nome: p for p in (
        AssinaturaInterna(),
        ExternoNaoConfigurado("icp_brasil", "ICP-Brasil (certificado A1/A3)",
                              "Assinatura digital qualificada com certificado ICP-Brasil."),
        ExternoNaoConfigurado("clicksign", "Clicksign", "Assinatura eletrônica via Clicksign."),
        ExternoNaoConfigurado("docusign", "DocuSign", "Assinatura eletrônica via DocuSign."),
    )
}


def provedor(nome: str) -> Optional[SignatureProvider]:
    return PROVEDORES.get(nome)


__all__ = ["AssinaturaInterna", "PROVEDORES", "ResultadoAssinatura", "SignatureProvider",
           "provedor"]
