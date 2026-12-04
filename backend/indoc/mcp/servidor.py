"""Protocolo MCP (Model Context Protocol) — o subconjunto que o Indoc usa.

JSON-RPC 2.0 com os métodos de um servidor de FERRAMENTAS:

| método | o que faz |
|---|---|
| `initialize` | negocia a versão e anuncia a capacidade `tools` |
| `notifications/initialized` (e qualquer `notifications/*`) | aceita e não responde |
| `ping` | `{}` |
| `tools/list` | o catálogo de `indoc.ai.ferramentas` com JSON Schema |
| `tools/call` | executa UMA ferramenta com a ACL do dono do token |

Sem `resources`, `prompts`, `sampling` nem notificações do servidor: o
servidor não tem estado por sessão e não abre stream (ver ADR 0021 — por que
implementar à mão em vez do SDK `mcp`).

Este módulo não sabe de HTTP nem de stdio: recebe a mensagem já decodificada
e devolve a resposta (ou `None` para notificação). `router.py` (HTTP
"streamable", só a parte de POST com resposta JSON) e `backend/mcp_server.py`
(stdio) são só transporte.

## Erros

Erro de protocolo (método inexistente, ferramenta inexistente, JSON
inválido) é erro JSON-RPC. Erro da FERRAMENTA (argumento inválido, documento
não encontrado, cota) volta como resultado com `isError: true` — é o que a
especificação pede, para o modelo do cliente poder ler e corrigir a chamada.
"""
import hashlib
import json
import logging
from datetime import timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

import config
from indoc.ai import ferramentas
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.core.time import utcnow

logger = logging.getLogger("indoc.mcp")

# A primeira é a preferida. As diferenças entre elas não tocam o subconjunto
# implementado aqui (initialize/ping/tools); a lista existe para responder com
# a versão que o cliente pediu quando a conhecemos.
VERSOES = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
NOME_SERVIDOR = "indoc"
VERSAO_SERVIDOR = "1.0.0"
ENTIDADE = "mcp"
CHAVES_TEXTO_LIVRE = ("texto", "pergunta")

INSTRUCOES = (
    "Servidor MCP do GED Indoc. Ferramentas somente de leitura sobre documentos, "
    "revisões, tarefas e KPIs. Tudo é filtrado pela permissão do usuário dono do "
    "token: documento que ele não pode ler não aparece, e 'não encontrado' vale tanto "
    "para o inexistente quanto para o proibido. Use buscar_documentos ou buscar_trechos "
    "para localizar e obter_documento para detalhes; cite o código do documento e a "
    "revisão ao usar o conteúdo."
)

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS, INTERNAL_ERROR = (
    -32700, -32600, -32601, -32602, -32603)


class ErroRPC(Exception):
    def __init__(self, codigo: int, mensagem: str, dados=None):
        super().__init__(mensagem)
        self.codigo, self.mensagem, self.dados = codigo, mensagem, dados


def erro(id_, codigo: int, mensagem: str, dados=None) -> dict:
    corpo = {"code": codigo, "message": mensagem}
    if dados is not None:
        corpo["data"] = dados
    return {"jsonrpc": "2.0", "id": id_, "error": corpo}


def negociar(pedida) -> str:
    return pedida if pedida in VERSOES else VERSOES[0]


def _json_seguro(valor):
    return json.loads(json.dumps(valor, ensure_ascii=False, default=str))


def ferramentas_mcp() -> list[dict]:
    return [{
        "name": f.nome,
        "title": f.nome.replace("_", " ").capitalize(),
        "description": f.descricao,
        "inputSchema": f.esquema(),
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
    } for f in ferramentas.catalogo().values()]


class Servidor:
    """Atende mensagens MCP de UM usuário (o dono do token)."""

    def __init__(self, db: Session, perms, canal: str = "mcp-http", token_id: int | None = None):
        self.db = db
        self.perms = perms
        self.canal = canal
        self.token_id = token_id

    def processar(self, mensagem):
        """Resposta (dict), lista de respostas (lote) ou None (só notificações)."""
        if isinstance(mensagem, list):
            if not mensagem:
                return erro(None, INVALID_REQUEST, "Lote vazio")
            respostas = [r for m in mensagem if (r := self._uma(m)) is not None]
            return respostas or None
        return self._uma(mensagem)

    def _uma(self, m):
        if not isinstance(m, dict):
            return erro(None, INVALID_REQUEST, "Mensagem JSON-RPC inválida")
        if "method" not in m and ("result" in m or "error" in m):
            return None                           # resposta do cliente: nada pedimos
        id_ = m.get("id")
        if m.get("jsonrpc") != "2.0" or not isinstance(m.get("method"), str):
            return erro(id_, INVALID_REQUEST, "Mensagem JSON-RPC inválida")
        notificacao = "id" not in m
        params = m.get("params") or {}
        try:
            if not isinstance(params, dict):
                raise ErroRPC(INVALID_PARAMS, "params deve ser um objeto")
            resultado = self._despachar(m["method"], params)
        except ErroRPC as e:
            return None if notificacao else erro(id_, e.codigo, e.mensagem, e.dados)
        except Exception:
            logger.exception("Falha ao atender %s", m.get("method"))
            self.db.rollback()
            return None if notificacao else erro(id_, INTERNAL_ERROR, "Erro interno")
        return None if notificacao else {"jsonrpc": "2.0", "id": id_, "result": resultado}

    def _despachar(self, metodo: str, params: dict):
        if metodo == "initialize":
            return {
                "protocolVersion": negociar(params.get("protocolVersion")),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": NOME_SERVIDOR, "title": "Indoc GED",
                               "version": VERSAO_SERVIDOR},
                "instructions": INSTRUCOES,
            }
        if metodo == "ping" or metodo.startswith("notifications/"):
            return {}
        if metodo == "tools/list":
            return {"tools": ferramentas_mcp()}
        if metodo == "tools/call":
            return self._chamar(params)
        raise ErroRPC(METHOD_NOT_FOUND, f"Método não suportado: {metodo}")

    # ────────────────────────── tools/call ──────────────────────────

    def _cota_esgotada(self) -> bool:
        from indoc.audit.models import AuditLog

        limite = config.MCP_LIMITE_POR_HORA
        if limite <= 0:
            return False
        usados = self.db.query(func.count(AuditLog.id)).filter(
            AuditLog.user_id == self.perms.user.id, AuditLog.action == Action.IA.value,
            AuditLog.entity_type == ENTIDADE,
            AuditLog.timestamp >= utcnow() - timedelta(hours=1)).scalar()
        return usados >= limite

    def _chamar(self, params: dict) -> dict:
        nome, argumentos = params.get("name"), params.get("arguments") or {}
        if not isinstance(nome, str) or nome not in ferramentas.catalogo():
            raise ErroRPC(INVALID_PARAMS, f"Ferramenta desconhecida: {nome}")
        if not isinstance(argumentos, dict):
            raise ErroRPC(INVALID_PARAMS, "arguments deve ser um objeto")
        if self._cota_esgotada():
            return self._erro_ferramenta(
                f"Limite de {config.MCP_LIMITE_POR_HORA} chamadas por hora atingido.")
        try:
            resultado = ferramentas.executar(self.db, self.perms, nome, argumentos)
        except ferramentas.ErroFerramenta as e:
            self._auditar(nome, argumentos, ok=False)
            return self._erro_ferramenta(str(e))
        seguro = _json_seguro(resultado)
        self._auditar(nome, argumentos, ok=True, referencias=resultado.get("referencias"))
        return {"content": [{"type": "text", "text": json.dumps(seguro, ensure_ascii=False)}],
                "structuredContent": seguro, "isError": False}

    @staticmethod
    def _erro_ferramenta(mensagem: str) -> dict:
        return {"content": [{"type": "text", "text": mensagem}], "isError": True}

    def _auditar(self, nome: str, argumentos: dict, ok: bool, referencias=None) -> None:
        args = {}
        for k, v in list(argumentos.items())[:20]:
            if k in CHAVES_TEXTO_LIVRE and not config.IA_AUDITAR_TEXTO:
                bruto = str(v)
                args[f"{k}_sha256"] = hashlib.sha256(bruto.encode("utf-8")).hexdigest()
                args[f"{k}_tamanho"] = len(bruto)
            else:
                args[k] = v if isinstance(v, int | float | bool) or v is None else str(v)[:200]
        meta = {"operacao": "mcp_ferramenta", "canal": self.canal, "ferramenta": nome,
                "argumentos": args, "ok": ok, "token_id": self.token_id}
        if referencias:
            meta["documentos"] = [r for r in referencias if isinstance(r, int)][:50]
        registrar(self.db, Action.IA, user=self.perms.user, entity_type=ENTIDADE,
                  entity_id=self.token_id, metadata=meta)


__all__ = ["ErroRPC", "PARSE_ERROR", "Servidor", "VERSOES", "erro", "ferramentas_mcp", "negociar"]
