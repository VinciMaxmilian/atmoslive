from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from indoc.core.database import Base
from indoc.core.time import utcnow


class Fluxo(Base):
    __tablename__ = "fluxos"
    id = Column(Integer, primary_key=True)
    numero = Column(Integer, nullable=False, unique=True)
    nome = Column(String(200), nullable=False)
    descricao = Column(Text, nullable=True)
    atividades = relationship(
        "Atividade", back_populates="fluxo",
        cascade="all, delete-orphan", order_by="(Atividade.ordem, Atividade.id)"
    )


class Atividade(Base):
    """Um nó do fluxo (FASE 9).

    Antes da FASE 9 toda atividade era um ponto de parada que esperava alguém
    clicar. Agora o `tipo` distingue nós que PARAM (atividade, aprovação,
    revisão) dos que o motor ATRAVESSA sozinho (decisão, gateway, automática) —
    ver `NOS_AUTOMATICOS` em `indoc/workflow/tipos.py`.

    `atividade` é o default, e é o que as atividades existentes recebem na
    migração: o comportamento anterior é preservado.
    """

    __tablename__ = "atividades"
    id = Column(Integer, primary_key=True)
    nome = Column(String(200), nullable=False)
    fluxo_id = Column(Integer, ForeignKey("fluxos.id"), nullable=False, index=True)
    ordem = Column(Integer, default=0, nullable=False)

    # Papel exigido para transitar a partir desta atividade.
    # NULL = qualquer usuário autenticado. Admin/dev sempre podem.
    # Legado: a FASE 11 traz responsáveis de verdade; as duas checagens
    # convivem e ambas precisam passar.
    role_requerido = Column(String(20), nullable=True)

    # ── FASE 9 ──
    tipo = Column(String(20), nullable=False, default="atividade")
    descricao = Column(Text, nullable=True)

    # ── FASE 11: quem detém a atividade ──
    modo_responsavel = Column(String(30), nullable=False, default="qualquer")
    responsavel_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    grupo_id = Column(Integer, ForeignKey("grupos.id"), nullable=True)
    perfil_id = Column(Integer, ForeignKey("perfis.id"), nullable=True)

    # ── FASE 12: SLA ──
    # Prazo contado em dias ÚTEIS pelo calendário, quando houver um.
    prazo_horas = Column(Integer, nullable=True)
    aviso_antecedencia_horas = Column(Integer, nullable=True)
    calendario_id = Column(Integer, ForeignKey("calendarios.id"), nullable=True)

    # ── FASE 10: posição no editor visual ──
    # Só apresentação: o motor não lê. Nulo = o editor escolhe a posição.
    pos_x = Column(Integer, nullable=True)
    pos_y = Column(Integer, nullable=True)

    fluxo = relationship("Fluxo", back_populates="atividades")
    responsavel = relationship("User", foreign_keys=[responsavel_id])
    grupo = relationship("Grupo", foreign_keys=[grupo_id])
    perfil = relationship("Perfil", foreign_keys=[perfil_id])
    calendario = relationship("Calendario", foreign_keys=[calendario_id])
    transicoes = relationship(
        "ConfigTransicao", foreign_keys="ConfigTransicao.atividade_origem_id",
        back_populates="atividade_origem", cascade="all, delete-orphan",
        order_by="(ConfigTransicao.prioridade, ConfigTransicao.id)",
    )


class ConfigTransicao(Base):
    """Uma aresta do fluxo (FASE 9).

    A unique passou a incluir `prioridade` porque a mesma ação pode ter VÁRIOS
    destinos, escolhidos por condição:

        aprovado + disciplina==MEC  -> Engenharia Mecânica
        aprovado + disciplina==ELE  -> Engenharia Elétrica
        aprovado (sem condição)     -> Análise Geral

    O motor avalia por `prioridade` crescente e segue a primeira que bate. A
    transição sem condição funciona como "senão" — por isso convém deixá-la com
    a prioridade mais alta.
    """

    __tablename__ = "config_transicoes"
    id = Column(Integer, primary_key=True)
    atividade_origem_id = Column(Integer, ForeignKey("atividades.id"), nullable=False)
    acao = Column(String(30), nullable=False)  # aprovado, reprovado, automatico...
    atividade_destino_id = Column(Integer, ForeignKey("atividades.id"), nullable=False)
    gera_nova_revisao = Column(Boolean, default=False)

    # ── FASE 9 ──
    nome = Column(String(200), nullable=True)
    prioridade = Column(Integer, nullable=False, default=100)
    # Condição no formato de `indoc/rules/engine.py`. NULL = incondicional.
    condicao_json = Column(JSON, nullable=True)
    # Lista de {"tipo": ..., ...} — efeitos aplicados ao seguir a transição.
    acoes_json = Column(JSON, nullable=True)

    atividade_origem = relationship("Atividade", foreign_keys=[atividade_origem_id], back_populates="transicoes")
    atividade_destino = relationship("Atividade", foreign_keys=[atividade_destino_id])

    __table_args__ = (
        UniqueConstraint(
            "atividade_origem_id", "acao", "prioridade",
            name="uq_transicao_origem_acao_prioridade",
        ),
        Index("ix_transicao_origem_acao", "atividade_origem_id", "acao", "prioridade"),
        # Criado na migração 0008 para sustentar a FK no MySQL; declarado aqui
        # para o `alembic check` não acusar diferença.
        Index("ix_config_transicoes_atividade_origem_id", "atividade_origem_id"),
    )


class HistoricoWorkflow(Base):
    __tablename__ = "historico_workflow"
    id = Column(Integer, primary_key=True)
    documento_id = Column(Integer, ForeignKey("documentos.id"), nullable=False, index=True)
    atividade_origem_id = Column(Integer, ForeignKey("atividades.id"), nullable=True)
    atividade_destino_id = Column(Integer, ForeignKey("atividades.id"), nullable=False)
    acao = Column(String(50))
    user_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False)
    observacao = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utcnow)
    # FASE 82: versão do fluxo em que a transição aconteceu. Preenchida pelo
    # evento do ORM (indoc/configversions/ganchos.py), não por quem grava —
    # nula no histórico anterior à fase.
    versao_config_id = Column(Integer, ForeignKey("config_versoes.id"), nullable=True)
    documento = relationship("Documento", back_populates="historico")
    user = relationship("User")
    versao_config = relationship("ConfigVersao", foreign_keys=[versao_config_id])
    atividade_origem = relationship("Atividade", foreign_keys=[atividade_origem_id])
    atividade_destino = relationship("Atividade", foreign_keys=[atividade_destino_id])
