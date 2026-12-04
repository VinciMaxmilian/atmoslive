"""Provedor OpenAI-compatível com servidores locais (LM Studio, vLLM, Ollama)."""
import httpx
import pytest

from indoc.ai import provedores


def _resposta(mensagem: dict, finish="stop"):
    return httpx.Response(200, json={
        "model": "google/gemma-4-e2b",
        "choices": [{"message": mensagem, "finish_reason": finish}],
        "usage": {"prompt_tokens": 30, "completion_tokens": 300},
    }, request=httpx.Request("POST", "http://x/v1/chat/completions"))


@pytest.fixture
def lmstudio():
    # Servidor local: sem chave, URL própria.
    return provedores.OpenAICompativel(chave="", modelo="google/gemma-4-e2b",
                                       url="http://192.168.0.10:1234/v1")


def test_servidor_local_dispensa_chave(lmstudio, monkeypatch):
    enviados = {}

    def post(url, json, headers, timeout):
        enviados.update(url=url, headers=headers, json=json)
        return _resposta({"content": "Olá.", "reasoning_content": "pensando…"})

    monkeypatch.setattr(httpx, "post", post)
    assert lmstudio.disponivel()
    r = lmstudio.gerar("sistema", [{"role": "user", "content": "oi"}])
    assert r.texto == "Olá."
    assert enviados["url"] == "http://192.168.0.10:1234/v1/chat/completions"
    assert "authorization" not in enviados["headers"]
    assert enviados["json"]["messages"][0] == {"role": "system", "content": "sistema"}


def test_modelo_de_raciocinio_que_nao_chega_a_responder(lmstudio, monkeypatch):
    """Gemma 4 / Qwen3 pensam antes; se o limite acaba no raciocínio, `content`
    vem vazio — isso precisa ser erro claro, não resposta em branco."""
    monkeypatch.setattr(httpx, "post", lambda *a, **k: _resposta(
        {"content": "", "reasoning_content": "Thinking Process: 1. Analyze…"}, "length"))
    with pytest.raises(provedores.ErroProvedor, match="IA_MAX_TOKENS_RESPOSTA"):
        lmstudio.gerar("sistema", [{"role": "user", "content": "oi"}])


def test_openai_de_verdade_continua_exigindo_chave():
    p = provedores.OpenAICompativel(chave="", modelo="gpt-x", url="https://api.openai.com/v1")
    assert not p.disponivel() and "IA_OPENAI_API_KEY" in p.motivo_indisponivel()
