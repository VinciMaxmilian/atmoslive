"""Módulo Atendimento — o Automa na stack do núcleo.

    Automa                    Atmos
    ------------------------  -----------------------------------------
    Ticket                    Conversa (+ pessoa_id: integração com Pessoas)
    Message                   Mensagem
    Team                      Equipe (+ membros: usuários do núcleo)
    AIConfig (por provedor)   ConfiguracaoAtendimento (prompt e textos); o
                              provedor de IA é o do núcleo (IA_PROVIDER)
    KnowledgeDoc / Chunk      BaseConhecimento / TrechoConhecimento (BM25 +
                              embedding opcional) — e, com a integração, os
                              documentos do módulo Documentos
    Notification              central de notificações do núcleo
    Role (RBAC próprio)       perfis do núcleo (atendimento:*)
"""
from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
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

ABERTA = "aberta"
ESCALADA = "escalada"
RESOLVIDA = "resolvida"
STATUS = (ABERTA, ESCALADA, RESOLVIDA)

CLIENTE = "cliente"
ASSISTENTE = "assistente"
ATENDENTE = "atendente"
SISTEMA = "sistema"


class ConfiguracaoAtendimento(Base):
    """Linha única: como o assistente se comporta."""

    __tablename__ = "atendimento_config"
    id = Column(Integer, primary_key=True)
    nome_assistente = Column(String(80), nullable=False, default="Assistente")
    prompt_sistema = Column(Text, nullable=False, default="")
    ia_ativa = Column(Boolean, nullable=False, default=True)
    usar_base_conhecimento = Column(Boolean, nullable=False, default=True)
    # Integração atendimento_documentos: consulta o acervo com a ACL deste
    # usuário de serviço — o assistente só "lê" o que ele puder ler.
    usar_documentos = Column(Boolean, nullable=False, default=True)
    usuario_documentos_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    # Integração atendimento_pessoas: identifica a pessoa pelo telefone.
    usar_cadastro_pessoas = Column(Boolean, nullable=False, default=True)
    mensagem_fallback = Column(Text, nullable=False,
                               default="Recebemos sua mensagem! Um atendente irá responder em breve.")
    mensagem_transferencia = Column(Text, nullable=False, default=(
        "Entendi! Estou te transferindo para um atendente humano. Aguarde um instante."))
    mensagem_escalada = Column(Text, nullable=False, default=(
        "Sua mensagem foi encaminhada para um atendente. Em breve alguém responde por aqui."))
    mensagem_despedida = Column(Text, nullable=False,
                                default="Fico feliz em ajudar! Qualquer coisa é só chamar.")
    pedir_avaliacao = Column(Boolean, nullable=False, default=True)
    mensagem_avaliacao = Column(Text, nullable=False,
                                default="De 1 a 5, como você avalia o atendimento? (responda só o número)")
    mensagem_agradecimento = Column(Text, nullable=False, default="Obrigado pela sua avaliação!")
    temperatura = Column(Float, nullable=False, default=0.4)
    atualizado_em = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class Equipe(Base):
    __tablename__ = "atendimento_equipes"
    id = Column(Integer, primary_key=True)
    nome = Column(String(100), nullable=False, unique=True)
    # O assistente lê esta descrição para decidir para onde transferir.
    descricao_para_ia = Column(Text, nullable=False, default="")
    ativo = Column(Boolean, nullable=False, default=True)


class EquipeMembro(Base):
    __tablename__ = "atendimento_equipes_membros"
    __table_args__ = (UniqueConstraint("equipe_id", "usuario_id", name="uq_equipe_membro"),)
    id = Column(Integer, primary_key=True)
    equipe_id = Column(Integer, ForeignKey("atendimento_equipes.id"), nullable=False, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)


class Conversa(Base):
    __tablename__ = "atendimento_conversas"
    __table_args__ = (Index("ix_conversa_contato_status", "contato", "status"),)

    id = Column(Integer, primary_key=True)
    # Telefone (WhatsApp), id do Instagram ou "web:<id>" (chat do site).
    contato = Column(String(120), nullable=False, index=True)
    nome_contato = Column(String(140), nullable=True)
    canal = Column(String(20), nullable=False, default="whatsapp")   # whatsapp|instagram|web|interno
    status = Column(String(15), nullable=False, default=ABERTA, index=True)
    assunto = Column(String(200), nullable=True)
    motivo_escalada = Column(String(40), nullable=True)
    equipe_id = Column(Integer, ForeignKey("atendimento_equipes.id"), nullable=True, index=True)
    atendente_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True, index=True)
    pessoa_id = Column(Integer, ForeignKey("pessoas.id"), nullable=True, index=True)
    avaliacao = Column(Integer, nullable=True)
    comentario_avaliacao = Column(Text, nullable=True)
    aguardando_avaliacao = Column(Boolean, nullable=False, default=False)
    criado_em = Column(DateTime, default=utcnow, nullable=False, index=True)
    atualizado_em = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)
    resolvido_em = Column(DateTime, nullable=True)

    mensagens = relationship("Mensagem", back_populates="conversa", order_by="Mensagem.id",
                             cascade="all, delete-orphan")


class Mensagem(Base):
    __tablename__ = "atendimento_mensagens"
    id = Column(Integer, primary_key=True)
    conversa_id = Column(Integer, ForeignKey("atendimento_conversas.id"), nullable=False, index=True)
    papel = Column(String(15), nullable=False)        # cliente|assistente|atendente|sistema
    conteudo = Column(Text, nullable=False)
    midia_tipo = Column(String(20), nullable=True)
    id_externo = Column(String(200), nullable=True, index=True)   # dedupe de webhook
    autor_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    # Fontes que a IA usou (referências a trechos/documentos), para auditoria.
    fontes = Column(JSON, nullable=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)

    conversa = relationship("Conversa", back_populates="mensagens")


class PedidoAtendimento(Base):
    """Pedido registrado durante a conversa (reembolso, segunda via, agendamento).

    Com a integração atendimento_pessoas, fica também na ficha da pessoa."""

    __tablename__ = "atendimento_pedidos"
    id = Column(Integer, primary_key=True)
    conversa_id = Column(Integer, ForeignKey("atendimento_conversas.id"), nullable=False, index=True)
    pessoa_id = Column(Integer, ForeignKey("pessoas.id"), nullable=True, index=True)
    tipo = Column(String(40), nullable=False)
    descricao = Column(Text, nullable=False)
    dados = Column(JSON, nullable=True)
    status = Column(String(15), nullable=False, default="aberto")   # aberto|concluido|cancelado
    criado_em = Column(DateTime, default=utcnow, nullable=False)
    concluido_em = Column(DateTime, nullable=True)


class BaseConhecimento(Base):
    __tablename__ = "atendimento_conhecimento"
    id = Column(Integer, primary_key=True)
    titulo = Column(String(200), nullable=False)
    texto = Column(Text, nullable=False)
    status = Column(String(15), nullable=False, default="pendente")   # pendente|pronto|erro
    erro = Column(Text, nullable=True)
    criado_em = Column(DateTime, default=utcnow, nullable=False)


class TrechoConhecimento(Base):
    __tablename__ = "atendimento_conhecimento_trechos"
    id = Column(Integer, primary_key=True)
    base_id = Column(Integer, ForeignKey("atendimento_conhecimento.id", ondelete="CASCADE"),
                     nullable=False, index=True)
    ordem = Column(Integer, nullable=False, default=0)
    texto = Column(Text, nullable=False)
    tokens = Column(Text, nullable=False, default="")     # tokens normalizados (BM25)
    embedding = Column(JSON, nullable=True)
