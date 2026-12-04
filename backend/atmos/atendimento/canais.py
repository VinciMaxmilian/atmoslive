"""Canais de mensagem: leitura dos webhooks e envio de resposta.

Produção: WhatsApp Cloud API e Instagram Direct (Meta Graph). Testes: Evolution
API (WhatsApp não oficial), usada quando não há token da Meta. O chat do site
não passa por aqui: a resposta volta na própria requisição.

Portado do Automa (`services/meta*.py`, `whatsapp_payload.py`, `evolution.py`)
para cliente HTTP síncrono — roda dentro do worker Celery.
"""
import base64
import hashlib
import hmac
import logging
from dataclasses import dataclass
from typing import Any, Optional

import httpx

import config

logger = logging.getLogger("atmos.atendimento.canais")

_MIDIAS_EVOLUTION = {"imageMessage": "image", "videoMessage": "video", "audioMessage": "audio",
                     "documentMessage": "document", "stickerMessage": "sticker"}


@dataclass
class MensagemRecebida:
    contato: str
    texto: str
    id_externo: Optional[str]
    nome: Optional[str]
    midia_tipo: Optional[str]
    canal: str                 # whatsapp|instagram
    bruto: dict

    def como_dict(self) -> dict:
        return self.__dict__.copy()


# ── leitura ─────────────────────────────────────────────────────────────

def ler_evolution(payload: Any) -> Optional[MensagemRecebida]:
    if not isinstance(payload, dict) or payload.get("event") != "messages.upsert":
        return None
    data = payload.get("data") or {}
    if isinstance(data, list):
        data = data[0] if data else {}
    if not isinstance(data, dict):
        return None
    key = data.get("key") or {}
    if not isinstance(key, dict) or key.get("fromMe"):
        return None
    jid = key.get("remoteJid")
    if not isinstance(jid, str) or not jid or jid.endswith("@g.us"):
        return None
    contato = jid.split("@")[0]
    msg = data.get("message") if isinstance(data.get("message"), dict) else {}
    ext = msg.get("extendedTextMessage")
    img = msg.get("imageMessage")
    texto = (msg.get("conversation")
             or (ext.get("text") if isinstance(ext, dict) else None)
             or (img.get("caption") if isinstance(img, dict) else None) or "")
    midia = next((t for k, t in _MIDIAS_EVOLUTION.items() if msg.get(k)), None)
    if not contato or (not texto and not midia):
        return None
    nome = data.get("pushName")
    return MensagemRecebida(contato, texto if isinstance(texto, str) else "",
                            key.get("id") if isinstance(key.get("id"), str) else None,
                            nome if isinstance(nome, str) else None, midia, "whatsapp", msg)


def ler_whatsapp_cloud(payload: dict) -> Optional[MensagemRecebida]:
    if payload.get("object") != "whatsapp_business_account":
        return None
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            for msg in value.get("messages") or []:
                contato = msg.get("from", "")
                tipo = msg.get("type", "")
                texto, midia = "", None
                if tipo == "text":
                    texto = (msg.get("text") or {}).get("body", "")
                elif tipo in ("image", "video", "audio", "document", "sticker"):
                    midia = tipo
                    texto = (msg.get(tipo) or {}).get("caption", "") or ""
                elif tipo == "button":
                    texto = (msg.get("button") or {}).get("text", "")
                elif tipo == "interactive":
                    inter = msg.get("interactive") or {}
                    texto = ((inter.get("button_reply") or inter.get("list_reply") or {}).get("title", ""))
                else:
                    continue
                if not contato or (not texto and not midia):
                    continue
                contatos = value.get("contacts") or []
                nome = (contatos[0].get("profile") or {}).get("name") if contatos else None
                return MensagemRecebida(contato, texto, msg.get("id"), nome, midia, "whatsapp", msg)
    return None


def ler_instagram(payload: dict) -> Optional[MensagemRecebida]:
    if payload.get("object") != "instagram":
        return None
    for entry in payload.get("entry") or []:
        for evento in entry.get("messaging") or []:
            remetente = (evento.get("sender") or {}).get("id", "")
            message = evento.get("message") or {}
            if message.get("is_echo"):
                continue
            texto = message.get("text", "") or ""
            anexos = message.get("attachments") or []
            midia = (anexos[0].get("type") or None) if anexos else None
            if remetente and (texto or midia):
                return MensagemRecebida(remetente, texto, message.get("mid"), None, midia,
                                        "instagram", message)
    return None


def ler_meta(payload: dict) -> Optional[MensagemRecebida]:
    return ler_whatsapp_cloud(payload) or ler_instagram(payload)


def assinatura_meta_valida(corpo: bytes, cabecalho: Optional[str]) -> bool:
    """X-Hub-Signature-256. Sem META_APP_SECRET configurado aceita (teste local)."""
    if not config.META_APP_SECRET:
        return True
    if not cabecalho or not cabecalho.startswith("sha256="):
        return False
    esperado = hmac.new(config.META_APP_SECRET.encode(), corpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, cabecalho.split("=", 1)[1])


# ── envio ───────────────────────────────────────────────────────────────

def modo() -> str:
    if config.META_ACCESS_TOKEN:
        return "meta"
    if config.EVOLUTION_API_URL:
        return "evolution"
    return "nenhum"


# Substituível nos testes: recebe (contato, texto, canal).
_enviar_forcado = None


def definir_envio(func) -> None:
    global _enviar_forcado
    _enviar_forcado = func


def enviar_texto(contato: str, texto: str, canal: str = "whatsapp") -> bool:
    """Envia pela integração ativa. Nunca levanta: falha de envio vai ao log."""
    if canal in ("web", "interno"):
        return True
    if _enviar_forcado is not None:
        _enviar_forcado(contato, texto, canal)
        return True
    try:
        m = modo()
        if m == "meta":
            headers = {"Authorization": f"Bearer {config.META_ACCESS_TOKEN}"}
            if canal == "instagram":
                url, corpo = f"{config.META_GRAPH_URL}/me/messages", {
                    "recipient": {"id": contato}, "message": {"text": texto}}
            else:
                url, corpo = f"{config.META_GRAPH_URL}/{config.META_PHONE_NUMBER_ID}/messages", {
                    "messaging_product": "whatsapp", "to": contato, "type": "text",
                    "text": {"body": texto}}
            r = httpx.post(url, headers=headers, json=corpo, timeout=30)
        elif m == "evolution":
            r = httpx.post(f"{config.EVOLUTION_API_URL}/message/sendText/{config.EVOLUTION_INSTANCE}",
                           headers={"apikey": config.EVOLUTION_API_KEY},
                           json={"number": contato, "text": texto}, timeout=30)
        else:
            logger.warning("Nenhum canal configurado; resposta para %s não enviada", contato)
            return False
        if r.status_code >= 400:
            logger.error("Envio falhou (%s): %s", r.status_code, r.text[:300])
            return False
        return True
    except httpx.HTTPError:
        logger.exception("Falha ao enviar mensagem para %s (%s)", contato, canal)
        return False


def baixar_imagem(msg: MensagemRecebida) -> Optional[str]:
    """Data URL da imagem recebida, ou None. Usado quando o provedor de IA enxerga imagem."""
    try:
        if modo() == "meta":
            media_id = (msg.bruto.get("image") or {}).get("id")
            if not media_id:
                return None
            headers = {"Authorization": f"Bearer {config.META_ACCESS_TOKEN}"}
            info = httpx.get(f"{config.META_GRAPH_URL}/{media_id}", headers=headers, timeout=30).json()
            if not info.get("url"):
                return None
            conteudo = httpx.get(info["url"], headers=headers, timeout=30).content
            return f"data:{info.get('mime_type') or 'image/jpeg'};base64,{base64.b64encode(conteudo).decode()}"
        if modo() == "evolution":
            r = httpx.post(f"{config.EVOLUTION_API_URL}/chat/getBase64FromMediaMessage/{config.EVOLUTION_INSTANCE}",
                           headers={"apikey": config.EVOLUTION_API_KEY},
                           json={"message": msg.bruto, "convertToMp4": False}, timeout=30)
            dados = r.json()
            if dados.get("base64"):
                return f"data:{dados.get('mimetype') or 'image/jpeg'};base64,{dados['base64']}"
    except Exception:
        logger.exception("Falha ao baixar mídia")
    return None


# ── Evolution: gestão da instância (QR code) ────────────────────────────

def evolution(metodo: str, caminho: str, json: Optional[dict] = None) -> dict:
    if not config.EVOLUTION_API_URL:
        raise RuntimeError("EVOLUTION_API_URL não configurada")
    r = httpx.request(metodo, f"{config.EVOLUTION_API_URL}{caminho}",
                      headers={"apikey": config.EVOLUTION_API_KEY}, json=json, timeout=30)
    r.raise_for_status()
    return r.json()
