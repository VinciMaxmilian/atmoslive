"""Provedores de integração (FASE 56).

`IntegrationProvider` é o contrato: o provedor diz se está configurado e
recebe eventos. A configuração vem de variáveis de ambiente — segredo de
integração (senha SMTP, URL de webhook do Teams) não mora no banco de dados
de negócio nem passa pela tela.

| provedor | situação |
|---|---|
| e-mail (SMTP) | funcional; também é o canal de e-mail das notificações (FASE 18) |
| Microsoft Teams | funcional via *incoming webhook* do canal |
| SAP / SAP PM / ERP / CRM / SharePoint | declarados; a integração é escrever o provedor |

Para algo sob medida sem escrever provedor, há os webhooks (FASE 55).
"""
import logging
import smtplib
from email.message import EmailMessage
from typing import Optional

import config

logger = logging.getLogger("indoc.integracoes")


class IntegrationProvider:
    nome = "base"
    rotulo = ""
    eventos: tuple[str, ...] = ()

    def configurado(self) -> bool:
        return False

    def ao_evento(self, evento: str, payload: dict) -> None:  # pragma: no cover
        return None

    def status(self) -> dict:
        return {"nome": self.nome, "rotulo": self.rotulo, "configurado": self.configurado(),
                "eventos": list(self.eventos)}


class EmailProvider(IntegrationProvider):
    nome, rotulo = "email", "E-mail (SMTP)"

    def configurado(self) -> bool:
        return bool(config.SMTP_HOST and config.SMTP_REMETENTE)

    def enviar(self, para: str, assunto: str, texto: str) -> bool:
        if not self.configurado() or not para:
            return False
        msg = EmailMessage()
        msg["From"] = config.SMTP_REMETENTE
        msg["To"] = para
        msg["Subject"] = assunto[:200]
        msg.set_content(texto)
        try:
            with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORTA, timeout=15) as s:
                if config.SMTP_TLS:
                    s.starttls()
                if config.SMTP_USUARIO:
                    s.login(config.SMTP_USUARIO, config.SMTP_SENHA or "")
                s.send_message(msg)
            return True
        except Exception:
            logger.exception("Falha ao enviar e-mail para %s", para)
            return False


class TeamsProvider(IntegrationProvider):
    nome, rotulo = "teams", "Microsoft Teams"
    eventos = ("aprovado", "reprovado", "grd_emitida", "processo_concluido")

    def configurado(self) -> bool:
        return bool(config.TEAMS_WEBHOOK_URL)

    def ao_evento(self, evento: str, payload: dict) -> None:
        import httpx

        if not self.configurado() or evento not in self.eventos:
            return
        dados = payload.get("dados", {})
        texto = " · ".join(f"**{k}**: {v}" for k, v in dados.items() if v is not None)
        try:
            httpx.post(config.TEAMS_WEBHOOK_URL, timeout=10, json={
                "@type": "MessageCard", "@context": "https://schema.org/extensions",
                "summary": f"Indoc: {evento}", "title": f"Indoc — {evento.replace('_', ' ')}",
                "text": texto or evento,
            })
        except Exception:
            logger.exception("Falha ao avisar o Teams do evento %s", evento)


class Declarado(IntegrationProvider):
    """Integração prevista, ainda sem implementação."""

    def __init__(self, nome: str, rotulo: str):
        self.nome, self.rotulo = nome, rotulo


PROVEDORES: tuple[IntegrationProvider, ...] = (
    EmailProvider(), TeamsProvider(),
    Declarado("sap", "SAP (ERP)"), Declarado("sap_pm", "SAP PM (manutenção)"),
    Declarado("crm", "CRM"), Declarado("sharepoint", "SharePoint"),
)


def provedor(nome: str) -> Optional[IntegrationProvider]:
    return next((p for p in PROVEDORES if p.nome == nome), None)


def distribuir(evento: str, payload: dict) -> None:
    for p in PROVEDORES:
        if p.configurado() and evento in p.eventos:
            try:
                p.ao_evento(evento, payload)
            except Exception:
                logger.exception("Provedor %s falhou no evento %s", p.nome, evento)


__all__ = ["EmailProvider", "IntegrationProvider", "PROVEDORES", "TeamsProvider", "distribuir", "provedor"]
