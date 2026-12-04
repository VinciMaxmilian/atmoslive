"""Token de leitura para ferramentas de BI (FASE 84).

Power BI, Metabase e Grafana não fazem login com cookie e CSRF, e um access
token de 15 minutos não serve para um refresh agendado. O token de BI resolve
isso sem abrir a porta para o resto da API:

- vale **só** em `/bi/datasets` — em qualquer outro endpoint é recusado;
- é somente leitura e enxerga o que o DONO enxerga (mesma ACL);
- guardado como SHA-256: o valor aparece uma vez, na criação;
- tem validade e é revogável; o último uso fica registrado.
"""
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import relationship

from indoc.core.database import Base
from indoc.core.time import utcnow


class TokenBI(Base):
    __tablename__ = "tokens_bi"

    id = Column(Integer, primary_key=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    nome = Column(String(100), nullable=False)
    # Primeiros caracteres do token, em claro: identificam o token na lista e
    # localizam a linha sem varrer a tabela. Não bastam para usá-lo.
    prefixo = Column(String(20), nullable=False, unique=True)
    hash_sha256 = Column(String(64), nullable=False)
    criado_em = Column(DateTime, default=utcnow, nullable=False)
    expira_em = Column(DateTime, nullable=True)
    revogado_em = Column(DateTime, nullable=True)
    ultimo_uso_em = Column(DateTime, nullable=True)

    usuario = relationship("User")


__all__ = ["TokenBI"]
