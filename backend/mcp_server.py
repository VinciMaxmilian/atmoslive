"""Servidor MCP do Indoc por stdio (P6, item 6).

Para clientes que iniciam o servidor como processo local (Claude Desktop,
Claude Code) na MESMA máquina que tem acesso ao banco do Indoc:

    INDOC_MCP_TOKEN=indoc_mcp_... python mcp_server.py

Uma mensagem JSON-RPC por linha em stdin, uma resposta por linha em stdout
(transporte stdio do MCP). Log só em stderr — stdout é do protocolo.

A autenticação é a MESMA do transporte HTTP: o token MCP do usuário, que
define a ACL. Rodar o processo com acesso ao banco não dá acesso a mais nada:
sem token válido, o processo nem começa a atender. Quando o cliente está em
outra máquina, use o transporte HTTP (`/api/v1/mcp`) — ver docs/mcp.md.
"""
import json
import logging
import os
import sys


def _sessao_e_permissoes(token_bruto: str):
    import models  # noqa: F401 — registra todos os mapeamentos
    from database import SessionLocal
    from indoc.mcp import tokens
    from indoc.permissions.service import PermissionService

    db = SessionLocal()
    token = tokens.validar(db, token_bruto)
    user = tokens.dono(db, token) if token else None
    if user is None:
        db.close()
        raise SystemExit("INDOC_MCP_TOKEN ausente, inválido, expirado, revogado ou de dono inativo")
    return db, PermissionService(db, user), token.id


def atender_linha(servidor, linha: str) -> str | None:
    """Uma linha de entrada → uma linha de saída (ou None para notificação)."""
    from indoc.mcp import servidor as protocolo

    linha = linha.strip()
    if not linha:
        return None
    try:
        mensagem = json.loads(linha)
    except ValueError:
        return json.dumps(protocolo.erro(None, protocolo.PARSE_ERROR, "JSON inválido"))
    resposta = servidor.processar(mensagem)
    return None if resposta is None else json.dumps(resposta, ensure_ascii=False, default=str)


def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
    from indoc.mcp import tokens
    from indoc.mcp.servidor import Servidor

    bruto = os.getenv("INDOC_MCP_TOKEN", "")
    db, perms, token_id = _sessao_e_permissoes(bruto)
    servidor = Servidor(db, perms, canal="mcp-stdio", token_id=token_id)
    try:
        for linha in sys.stdin:
            # Token revogado ou vencido — ou dono desativado/bloqueado — no meio
            # do caminho encerra o processo.
            token = tokens.validar(db, bruto)
            if token is None or tokens.dono(db, token) is None:
                logging.getLogger("indoc.mcp").warning("Token MCP revogado, expirado ou de dono inativo")
                break
            saida = atender_linha(servidor, linha)
            if saida is not None:
                sys.stdout.write(saida + "\n")
                sys.stdout.flush()
            # Sessão curta por mensagem: nada de cache de ACL envelhecendo
            # enquanto o cliente fica aberto o dia inteiro.
            db.expire_all()
            servidor.perms = type(perms)(db, perms.user)
    finally:
        db.close()


if __name__ == "__main__":
    main()
