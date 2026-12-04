"""Indoc AI (FASES 71–79).

Tudo o que fala com modelo de linguagem passa por `AIService`
(`indoc/ai/service.py`). Router nenhum chama provedor direto — a FASE 71 é
explícita, e é o que permite trocar de provedor, auditar e limitar o uso num
lugar só.

Mapa do pacote:

| módulo | papel |
|---|---|
| `provedores.py` | LLM e embedding plugáveis (`nenhum`, `anthropic`, `openai`, `local`) via httpx |
| `texto.py` | normalização, tokens, fatiamento em trechos, BM25 — Python puro |
| `models.py` | `ia_trechos` (índice RAG no próprio banco) e `ia_sugestoes` |
| `indexacao.py` | texto extraído → trechos → embedding (tarefa Celery na fila `ai`) |
| `recuperacao.py` | recuperação com ACL ANTES de qualquer coisa chegar ao modelo |
| `ferramentas.py` | consultas estruturadas parametrizadas — o LLM escolhe, nunca escreve SQL |
| `sugestoes.py` | extração de metadados e classificação (sugestão revisável) |
| `service.py` | `AIService`: chat, resumo, comparação, indicadores, sugestões |

Ver `docs/ia.md` e `docs/adr/0020-rag-no-banco-e-provedores-plugaveis.md`.
"""
