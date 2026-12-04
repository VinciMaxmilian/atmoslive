"""Token de acesso do servidor MCP (P6, item 6).

Mesmo desenho do token de BI (`indoc/bi/models.py`), com prefixo e tabela
próprios — e pelo mesmo motivo: um cliente MCP (Claude Desktop, Claude Code,
um agente de outro sistema) não faz login com cookie e CSRF, e um access
token de 15 minutos não serve para uma integração.

- vale **só** em `/mcp` — em qualquer outro endpoint não autentica nada;
- somente leitura: as ferramentas expostas não escrevem;
- enxerga exatamente o que o DONO enxerga (`PermissionService` do dono);
- guardado como SHA-256; o valor aparece uma vez, na criação;
- tem validade, é revogável e registra o último uso.

Tabela separada, e não um "tipo" no token de BI: os dois escopos são
revogados, listados e auditados de forma independente, e um vazamento de um
não abre o outro.
"""
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import relationship

from indoc.core.database import Base
from indoc.core.time import utcnow


class TokenMCP(Base):
    __tablename__ = "tokens_mcp"

    id = Column(Integer, primary_key=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    nome = Column(String(100), nullable=False)
    prefixo = Column(String(20), nullable=False, unique=True)
    hash_sha256 = Column(String(64), nullable=False)
    criado_em = Column(DateTime, default=utcnow, nullable=False)
    expira_em = Column(DateTime, nullable=True)
    revogado_em = Column(DateTime, nullable=True)
    ultimo_uso_em = Column(DateTime, nullable=True)

    usuario = relationship("User")

    @property
    def usuario_nome(self) -> str | None:
        """Login do dono — a listagem do admin mostra de quem é cada token."""
        return self.usuario.username if self.usuario else None


__all__ = ["TokenMCP"]
