"""Templates de projeto (FASE 81).

Um template é a configuração de um projeto-modelo, fotografada com o mesmo
motor do versionamento (FASE 82) e reaplicável num projeto novo: codificação,
matriz de distribuição, regras de negócio, pesos de avanço, numeração de GRD,
retenção, ACL por grupo/perfil, requisitos de handover, LDs e — opcionalmente
— os fluxos de workflow e os itens de taxonomia que a configuração usa.

O conteúdo é congelado no momento em que o template é salvo: mudar o projeto
de origem depois não muda o template (salve de novo para atualizar).

`AplicacaoTemplateProjeto` registra cada aplicação e é o que torna aplicar
idempotente: o mesmo template no mesmo projeto não se aplica duas vezes.
"""
from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)

from indoc.core.database import Base
from indoc.core.time import utcnow


class TemplateProjeto(Base):
    __tablename__ = "templates_projeto"

    id = Column(Integer, primary_key=True)
    nome = Column(String(200), nullable=False, unique=True)
    descricao = Column(Text, nullable=True)
    conteudo_json = Column(JSON, nullable=False)
    # Nulo se o projeto de origem foi excluído depois — o template continua valendo.
    origem_projeto_id = Column(Integer, ForeignKey("projetos.id", ondelete="SET NULL"),
                               nullable=True)
    ativo = Column(Boolean, nullable=False, default=True)
    criado_em = Column(DateTime, nullable=False, default=utcnow)
    criado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    atualizado_em = Column(DateTime, nullable=True)


class AplicacaoTemplateProjeto(Base):
    __tablename__ = "aplicacoes_template_projeto"

    id = Column(Integer, primary_key=True)
    template_id = Column(Integer, ForeignKey("templates_projeto.id"), nullable=False)
    projeto_id = Column(Integer, ForeignKey("projetos.id", ondelete="CASCADE"), nullable=False,
                        index=True)
    # O que foi criado, reaproveitado ou mantido — a mesma resposta da aplicação.
    resumo_json = Column(JSON, nullable=True)
    aplicado_em = Column(DateTime, nullable=False, default=utcnow)
    aplicado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)

    __table_args__ = (
        UniqueConstraint("template_id", "projeto_id", name="uq_aplicacao_template_projeto"),
    )


__all__ = ["TemplateProjeto", "AplicacaoTemplateProjeto"]
