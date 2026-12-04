from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ConfigIn(BaseModel):
    nome_assistente: Optional[str] = Field(default=None, max_length=80)
    prompt_sistema: Optional[str] = None
    ia_ativa: Optional[bool] = None
    usar_base_conhecimento: Optional[bool] = None
    usar_documentos: Optional[bool] = None
    usuario_documentos_id: Optional[int] = None
    usar_cadastro_pessoas: Optional[bool] = None
    mensagem_fallback: Optional[str] = None
    mensagem_transferencia: Optional[str] = None
    mensagem_escalada: Optional[str] = None
    mensagem_despedida: Optional[str] = None
    pedir_avaliacao: Optional[bool] = None
    mensagem_avaliacao: Optional[str] = None
    mensagem_agradecimento: Optional[str] = None
    temperatura: Optional[float] = Field(default=None, ge=0, le=2)


class ConfigOut(_Base):
    nome_assistente: str
    prompt_sistema: str
    ia_ativa: bool
    usar_base_conhecimento: bool
    usar_documentos: bool
    usuario_documentos_id: Optional[int] = None
    usar_cadastro_pessoas: bool
    mensagem_fallback: str
    mensagem_transferencia: str
    mensagem_escalada: str
    mensagem_despedida: str
    pedir_avaliacao: bool
    mensagem_avaliacao: str
    mensagem_agradecimento: str
    temperatura: float


class EquipeIn(BaseModel):
    nome: str = Field(min_length=1, max_length=100)
    descricao_para_ia: str = ""
    ativo: bool = True
    membros: list[int] = Field(default_factory=list)


class EquipeOut(_Base):
    id: int
    nome: str
    descricao_para_ia: str
    ativo: bool
    membros: list[int] = []


class MensagemOut(_Base):
    id: int
    papel: str
    conteudo: str
    midia_tipo: Optional[str] = None
    autor_id: Optional[int] = None
    fontes: Optional[list] = None
    criado_em: datetime


class ConversaOut(_Base):
    id: int
    contato: str
    nome_contato: Optional[str] = None
    canal: str
    status: str
    assunto: Optional[str] = None
    motivo_escalada: Optional[str] = None
    equipe_id: Optional[int] = None
    atendente_id: Optional[int] = None
    pessoa_id: Optional[int] = None
    pessoa_nome: Optional[str] = None
    avaliacao: Optional[int] = None
    aguardando_avaliacao: bool = False
    criado_em: datetime
    atualizado_em: datetime
    resolvido_em: Optional[datetime] = None
    ultima_mensagem: Optional[str] = None


class ConversaDetalhe(ConversaOut):
    mensagens: list[MensagemOut] = []
    pedidos: list[dict] = []


class PaginaConversas(BaseModel):
    total: int
    itens: list[ConversaOut]


class RespostaIn(BaseModel):
    texto: str = Field(min_length=1, max_length=4000)


class AtribuirIn(BaseModel):
    equipe_id: Optional[int] = None
    atendente_id: Optional[int] = None


class VincularPessoaIn(BaseModel):
    pessoa_id: Optional[int] = None


class ConhecimentoIn(BaseModel):
    titulo: str = Field(min_length=1, max_length=200)
    texto: str = Field(min_length=1)


class ConhecimentoOut(_Base):
    id: int
    titulo: str
    status: str
    erro: Optional[str] = None
    criado_em: datetime
    trechos: int = 0


class PedidoUpdate(BaseModel):
    status: Literal["aberto", "concluido", "cancelado"]


class PedidoOut(_Base):
    id: int
    conversa_id: int
    pessoa_id: Optional[int] = None
    tipo: str
    descricao: str
    dados: Optional[dict] = None
    status: str
    criado_em: datetime
    concluido_em: Optional[datetime] = None


class TesteIn(BaseModel):
    texto: str = Field(min_length=1, max_length=4000)
    contato: str = Field(default="teste", max_length=60)


class ChatPublicoIn(BaseModel):
    mensagem: str = Field(min_length=1, max_length=4000)
    conversa_id: Optional[str] = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    nome: Optional[str] = Field(default=None, max_length=140)


class ChatPublicoOut(BaseModel):
    conversa_id: str
    respostas: list[str]
    status: str
