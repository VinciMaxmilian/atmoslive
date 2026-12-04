"""Provedores de LLM e de embedding (FASES 71 e 72).

Plugáveis por configuração, sem SDK: as duas APIs (Anthropic Messages e o
formato "chat completions" da OpenAI) são uma chamada HTTP cada, e `httpx` já
é dependência. SDK traria dependência transitiva, versão para acompanhar e
nada que estas cem linhas não façam.

| `IA_PROVIDER` | o que é |
|---|---|
| `nenhum` (padrão) | IA desligada: os recursos respondem 503 com o motivo |
| `anthropic` | Messages API (`claude-sonnet-5-5` por padrão, `IA_MODELO` troca) |
| `openai` | chat completions; com `IA_OPENAI_URL` serve a servidor compatível (vLLM, Ollama) |
| `local` | determinístico e offline: o `AIService` usa as versões extrativas |

`openai` exige `IA_MODELO`. `local` não gera texto livre: responde com
trechos, regras e contagens — é o modo dos testes e de quem quer o RAG sem
mandar dado para fora.

| `IA_EMBEDDING_PROVIDER` | o que é |
|---|---|
| `nenhum` (padrão) | sem vetor: a recuperação é só lexical (BM25) |
| `openai` | `/embeddings` de servidor compatível, `IA_EMBEDDING_MODELO` |
| `local` | hashing de tokens em 256 dimensões — sem semântica real; serve para exercitar o pipeline sem rede |

Testes trocam o provedor com `definir_provedor()` / `definir_embedding()` —
nenhum teste fala com API paga.
"""
from __future__ import annotations

import hashlib
import logging
import math
from dataclasses import dataclass

import httpx

import config
from indoc.ai import texto

logger = logging.getLogger("indoc.ai")

MODELO_PADRAO_ANTHROPIC = "claude-sonnet-5-5"
VERSAO_API_ANTHROPIC = "2023-06-01"
# Recusa do classificador de segurança vira nova tentativa no modelo que a
# Anthropic indica para a categoria, no próprio servidor (`fallbacks: default`).
BETA_FALLBACK_ANTHROPIC = "server-side-fallback-2026-07-01"
DIMENSAO_LOCAL = 256


class IAIndisponivel(Exception):
    """A IA não está configurada ou o recurso exige algo que falta. Vira 503."""


class ErroProvedor(Exception):
    """O provedor respondeu erro, recusou ou não respondeu. Vira 502."""


@dataclass
class Resposta:
    texto: str
    provedor: str
    modelo: str
    tokens_entrada: int | None = None
    tokens_saida: int | None = None


# ────────────────────────── LLM ──────────────────────────

class ProvedorLLM:
    nome = "base"
    # Determinístico = não gera texto livre; o serviço usa o caminho extrativo.
    deterministico = False
    modelo = ""

    def motivo_indisponivel(self) -> str | None:
        return None

    def disponivel(self) -> bool:
        return self.motivo_indisponivel() is None

    def gerar(self, sistema: str, mensagens: list[dict], max_tokens: int | None = None
              ) -> Resposta:  # pragma: no cover - interface
        raise NotImplementedError


class Nenhum(ProvedorLLM):
    nome = "nenhum"

    def motivo_indisponivel(self) -> str | None:
        return "IA desativada nesta instalação (IA_PROVIDER=nenhum)."

    def gerar(self, sistema, mensagens, max_tokens=None):
        raise IAIndisponivel(self.motivo_indisponivel())


class Local(ProvedorLLM):
    """Sem modelo: respostas extrativas e regras. Offline e reprodutível."""

    nome = "local"
    deterministico = True
    modelo = "extrativo"

    def gerar(self, sistema, mensagens, max_tokens=None):
        raise ErroProvedor("O provedor local não gera texto livre")


def _erro_http(provedor: str, r: httpx.Response) -> ErroProvedor:
    # A mensagem do provedor pode ecoar parte da requisição; vai só para o log.
    logger.warning("%s respondeu %s: %s", provedor, r.status_code, r.text[:500])
    if r.status_code == 429:
        return ErroProvedor(f"{provedor}: limite de uso do provedor atingido, tente mais tarde")
    if r.status_code in (401, 403):
        return ErroProvedor(f"{provedor}: credencial recusada — confira a chave configurada")
    return ErroProvedor(f"{provedor}: erro {r.status_code}")


class Anthropic(ProvedorLLM):
    nome = "anthropic"

    def __init__(self, chave: str | None = None, modelo: str | None = None,
                 url: str | None = None):
        self.chave = chave if chave is not None else config.IA_ANTHROPIC_API_KEY
        self.modelo = modelo or config.IA_MODELO or MODELO_PADRAO_ANTHROPIC
        self.url = (url or config.IA_ANTHROPIC_URL).rstrip("/")

    def motivo_indisponivel(self):
        if not self.chave:
            return "IA_PROVIDER=anthropic sem chave: defina IA_ANTHROPIC_API_KEY."
        return None

    def gerar(self, sistema, mensagens, max_tokens=None):
        if not self.disponivel():
            raise IAIndisponivel(self.motivo_indisponivel())
        corpo: dict = {
            "model": self.modelo,
            "max_tokens": max_tokens or config.IA_MAX_TOKENS_RESPOSTA,
            "system": sistema,
            "messages": [{"role": m["role"], "content": m["content"]} for m in mensagens],
        }
        headers = {"x-api-key": self.chave, "anthropic-version": VERSAO_API_ANTHROPIC,
                   "content-type": "application/json"}
        if config.IA_ANTHROPIC_ESFORCO:
            corpo["output_config"] = {"effort": config.IA_ANTHROPIC_ESFORCO}
        if config.IA_ANTHROPIC_FALLBACK:
            corpo["fallbacks"] = "default"
            headers["anthropic-beta"] = BETA_FALLBACK_ANTHROPIC
        try:
            r = httpx.post(f"{self.url}/v1/messages", json=corpo, headers=headers,
                           timeout=config.IA_TIMEOUT_SEGUNDOS)
        except httpx.HTTPError as e:
            raise ErroProvedor(f"anthropic: sem resposta ({type(e).__name__})") from None
        if r.status_code >= 400:
            raise _erro_http("anthropic", r)
        dados = r.json()
        if dados.get("stop_reason") == "refusal":
            categoria = (dados.get("stop_details") or {}).get("category")
            logger.warning("anthropic recusou a solicitação (categoria=%s)", categoria)
            raise ErroProvedor("O modelo recusou responder a esta solicitação")
        # Só os blocos de texto: blocos de raciocínio (thinking) não são resposta.
        saida = "".join(b.get("text", "") for b in dados.get("content", [])
                        if b.get("type") == "text")
        if not saida.strip() and dados.get("stop_reason") == "max_tokens":
            raise ErroProvedor("O modelo esgotou IA_MAX_TOKENS_RESPOSTA antes de responder; "
                               "aumente o limite ou reduza IA_ANTHROPIC_ESFORCO")
        uso = dados.get("usage") or {}
        return Resposta(saida.strip(), self.nome, dados.get("model", self.modelo),
                        uso.get("input_tokens"), uso.get("output_tokens"))


class OpenAICompativel(ProvedorLLM):
    nome = "openai"

    def __init__(self, chave: str | None = None, modelo: str | None = None,
                 url: str | None = None):
        self.chave = chave if chave is not None else config.IA_OPENAI_API_KEY
        self.modelo = modelo or config.IA_MODELO
        self.url = (url or config.IA_OPENAI_URL).rstrip("/")

    def motivo_indisponivel(self):
        if not self.modelo:
            return "IA_PROVIDER=openai exige IA_MODELO."
        if not self.chave and "api.openai.com" in self.url:
            return "IA_PROVIDER=openai sem chave: defina IA_OPENAI_API_KEY."
        return None

    def gerar(self, sistema, mensagens, max_tokens=None):
        if not self.disponivel():
            raise IAIndisponivel(self.motivo_indisponivel())
        corpo = {
            "model": self.modelo,
            "max_tokens": max_tokens or config.IA_MAX_TOKENS_RESPOSTA,
            "messages": [{"role": "system", "content": sistema}]
            + [{"role": m["role"], "content": m["content"]} for m in mensagens],
        }
        headers = {"content-type": "application/json"}
        if self.chave:
            headers["authorization"] = f"Bearer {self.chave}"
        try:
            r = httpx.post(f"{self.url}/chat/completions", json=corpo, headers=headers,
                           timeout=config.IA_TIMEOUT_SEGUNDOS)
        except httpx.HTTPError as e:
            raise ErroProvedor(f"openai: sem resposta ({type(e).__name__})") from None
        if r.status_code >= 400:
            raise _erro_http("openai", r)
        dados = r.json()
        escolhas = dados.get("choices") or [{}]
        mensagem = escolhas[0].get("message") or {}
        saida = mensagem.get("content") or ""
        # Modelos de raciocínio servidos por LM Studio/vLLM (Gemma 4, Qwen3…)
        # pensam em `reasoning_content` antes de responder em `content`. Se o
        # limite de tokens acaba no meio do raciocínio, `content` vem vazio —
        # devolver isso como resposta seria um "não sei" silencioso.
        if not saida.strip() and mensagem.get("reasoning_content"):
            raise ErroProvedor(
                "openai: o modelo gastou o limite de tokens raciocinando e não chegou a "
                "responder; aumente IA_MAX_TOKENS_RESPOSTA")
        uso = dados.get("usage") or {}
        return Resposta(saida.strip(), self.nome, dados.get("model", self.modelo),
                        uso.get("prompt_tokens"), uso.get("completion_tokens"))


# ────────────────────────── embedding ──────────────────────────

class ProvedorEmbedding:
    nome = "nenhum"
    modelo = ""

    def disponivel(self) -> bool:
        return False

    def vetores(self, textos: list[str]) -> list[list[float]]:  # pragma: no cover
        raise IAIndisponivel("Sem provedor de embedding (IA_EMBEDDING_PROVIDER=nenhum)")


class EmbeddingLocal(ProvedorEmbedding):
    """Hashing trick: cada token cai numa das 256 posições. Sem rede, sem modelo."""

    nome = "local"
    modelo = f"hash-{DIMENSAO_LOCAL}"

    def disponivel(self) -> bool:
        return True

    def vetores(self, textos):
        saida = []
        for t in textos:
            v = [0.0] * DIMENSAO_LOCAL
            for tok in texto.tokens(t):
                h = int.from_bytes(hashlib.blake2b(tok.encode(), digest_size=4).digest(), "big")
                v[h % DIMENSAO_LOCAL] += 1.0 if h & 1 else -1.0
            norma = math.sqrt(sum(x * x for x in v)) or 1.0
            saida.append([x / norma for x in v])
        return saida


class EmbeddingOpenAI(ProvedorEmbedding):
    nome = "openai"
    LOTE = 64

    def __init__(self):
        self.chave = config.IA_OPENAI_API_KEY
        self.modelo = config.IA_EMBEDDING_MODELO
        self.url = (config.IA_EMBEDDING_URL or config.IA_OPENAI_URL).rstrip("/")

    def disponivel(self) -> bool:
        return bool(self.modelo)

    def vetores(self, textos):
        headers = {"content-type": "application/json"}
        if self.chave:
            headers["authorization"] = f"Bearer {self.chave}"
        saida: list[list[float]] = []
        for i in range(0, len(textos), self.LOTE):
            lote = textos[i:i + self.LOTE]
            try:
                r = httpx.post(f"{self.url}/embeddings", headers=headers,
                               json={"model": self.modelo, "input": lote},
                               timeout=config.IA_TIMEOUT_SEGUNDOS)
            except httpx.HTTPError as e:
                raise ErroProvedor(f"embedding: sem resposta ({type(e).__name__})") from None
            if r.status_code >= 400:
                raise _erro_http("embedding", r)
            dados = sorted(r.json().get("data", []), key=lambda d: d.get("index", 0))
            saida.extend(d["embedding"] for d in dados)
        return saida


# ────────────────────────── seleção ──────────────────────────

_forcado: ProvedorLLM | None = None
_embedding_forcado: ProvedorEmbedding | None = None


def definir_provedor(p: ProvedorLLM | None) -> None:
    """Injeta um provedor (testes). `None` volta a ler a configuração."""
    global _forcado
    _forcado = p


def definir_embedding(e: ProvedorEmbedding | None) -> None:
    global _embedding_forcado
    _embedding_forcado = e


def provedor() -> ProvedorLLM:
    if _forcado is not None:
        return _forcado
    nome = config.IA_PROVIDER
    if nome == "anthropic":
        return Anthropic()
    if nome == "openai":
        return OpenAICompativel()
    if nome == "local":
        return Local()
    if nome not in ("", "nenhum"):
        logger.warning("IA_PROVIDER desconhecido '%s'; IA desativada", nome)
    return Nenhum()


def embedding() -> ProvedorEmbedding:
    if _embedding_forcado is not None:
        return _embedding_forcado
    nome = config.IA_EMBEDDING_PROVIDER
    if nome == "openai":
        return EmbeddingOpenAI()
    if nome == "local":
        return EmbeddingLocal()
    return ProvedorEmbedding()


__all__ = ["Anthropic", "EmbeddingLocal", "EmbeddingOpenAI", "ErroProvedor", "IAIndisponivel",
           "Local", "Nenhum", "OpenAICompativel", "ProvedorEmbedding", "ProvedorLLM", "Resposta",
           "definir_embedding", "definir_provedor", "embedding", "provedor"]
