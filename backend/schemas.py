"""Schemas Pydantic: entrada (validação) e saída (response_model)."""
from datetime import datetime, timezone
from typing import Annotated, Literal, Optional

import email_validator
from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    computed_field,
    field_serializer,
    field_validator,
)

# GED corporativo costuma rodar em rede interna: domínios como "empresa.local"
# são legítimos aqui, embora o email-validator os rejeite por padrão.
email_validator.SPECIAL_USE_DOMAIN_NAMES = [
    d for d in email_validator.SPECIAL_USE_DOMAIN_NAMES if d != "local"
]

Role = Literal["user", "admin", "dev"]
# A FASE 9 permite ações configuráveis além de aprovado/reprovado; o padrão
# `^[a-z][a-z0-9_]*$` mantém o valor utilizável como chave e em URL.
Acao = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{1,29}$")]
# FASE 47: o form builder ampliou os tipos — ver indoc/forms/validacao.py.
TipoCampo = Literal[
    "text", "textarea", "number", "moeda", "date", "datetime", "select", "multiselect",
    "checkbox", "usuario", "grupo", "taxonomia", "documento",
]


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class _ComData(_Base):
    created_at: datetime

    @field_serializer("created_at")
    def _serialize_created_at(self, dt: datetime) -> str:
        """Datas são gravadas em UTC naïve; explicita o fuso para o cliente."""
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.isoformat()


class _ComRevisao(_Base):
    revisao_indice: int

    @computed_field
    @property
    def revisao_label(self) -> str:
        """Revisão exibida ao usuário é 1-based; o índice interno é 0-based."""
        return str(self.revisao_indice + 1)


# ══════════════════════ Entrada ══════════════════════

class UsuarioCreate(BaseModel):
    username: str = Field(min_length=3, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    role: Role = "user"


class UsuarioUpdate(BaseModel):
    role: Optional[Role] = None
    is_active: Optional[bool] = None


class AmbienteCreate(BaseModel):
    nome: str = Field(min_length=1, max_length=200)


class AreaCreate(BaseModel):
    nome: str = Field(min_length=1, max_length=200)
    ambiente_id: int


class ProjetoCreate(BaseModel):
    nome: str = Field(min_length=1, max_length=200)
    area_id: int


class TipoDocumentoCreate(BaseModel):
    nome: str = Field(min_length=1, max_length=200)


class CampoFormularioCreate(BaseModel):
    # tipo_documento_id vem pela URL; mantido opcional por compatibilidade do cliente.
    tipo_documento_id: Optional[int] = None
    nome: str = Field(min_length=1, max_length=200)
    tipo: TipoCampo = "text"
    opcoes: Optional[list[str]] = None
    ordem: int = 0


class FluxoCreate(BaseModel):
    nome: str = Field(min_length=1, max_length=200)
    descricao: Optional[str] = None


class AtividadeCreate(BaseModel):
    nome: str = Field(min_length=1, max_length=200)
    fluxo_id: int
    ordem: int = 0
    role_requerido: Optional[Role] = None

    # ── FASE 9 ──
    tipo: str = "atividade"
    descricao: Optional[str] = None

    # ── FASE 11 ──
    modo_responsavel: str = "qualquer"
    responsavel_id: Optional[int] = None
    grupo_id: Optional[int] = None
    perfil_id: Optional[int] = None

    # ── FASE 12 ──
    prazo_horas: Optional[int] = Field(default=None, ge=1)
    aviso_antecedencia_horas: Optional[int] = Field(default=None, ge=1)
    calendario_id: Optional[int] = None

    # ── FASE 10 ──
    pos_x: Optional[int] = None
    pos_y: Optional[int] = None


class AtividadeUpdate(BaseModel):
    """Atualização parcial de um nó do fluxo."""

    nome: Optional[str] = Field(default=None, min_length=1, max_length=200)
    ordem: Optional[int] = None
    role_requerido: Optional[Role] = None
    tipo: Optional[str] = None
    descricao: Optional[str] = None
    modo_responsavel: Optional[str] = None
    responsavel_id: Optional[int] = None
    grupo_id: Optional[int] = None
    perfil_id: Optional[int] = None
    prazo_horas: Optional[int] = Field(default=None, ge=1)
    aviso_antecedencia_horas: Optional[int] = Field(default=None, ge=1)
    calendario_id: Optional[int] = None

    # ── FASE 10 ──
    pos_x: Optional[int] = None
    pos_y: Optional[int] = None


class EscalonamentoCreate(BaseModel):
    """Um degrau do escalonamento de SLA (FASE 12).

    `apos_horas` conta a partir do VENCIMENTO, não do início: é o atraso que
    escala. Zero significa "assim que vencer".
    """

    apos_horas: int = Field(ge=0)
    destino: str
    usuario_id: Optional[int] = None
    grupo_id: Optional[int] = None
    perfil_id: Optional[int] = None
    ativo: bool = True

    @field_validator("destino")
    @classmethod
    def _destino_conhecido(cls, v: str) -> str:
        from indoc.workflow.escalonamento import DESTINOS_ESCALONAMENTO

        if v not in DESTINOS_ESCALONAMENTO:
            raise ValueError(f"destino inválido. Use um de {list(DESTINOS_ESCALONAMENTO)}")
        return v


class EscalonamentoOut(_Base):
    id: int
    atividade_id: int
    apos_horas: int
    destino: str
    usuario_id: Optional[int] = None
    grupo_id: Optional[int] = None
    perfil_id: Optional[int] = None
    ativo: bool


class ConfigTransicaoCreate(BaseModel):
    atividade_origem_id: int
    acao: Acao
    atividade_destino_id: int
    gera_nova_revisao: bool = False

    # ── FASE 9 ──
    nome: Optional[str] = Field(default=None, max_length=200)
    prioridade: int = 100
    condicao_json: Optional[dict] = None
    acoes_json: Optional[list[dict]] = None


class ConfigTransicaoUpdate(BaseModel):
    """Edição parcial de uma transição (FASE 10).

    Até aqui a única forma de alterar uma transição era o upsert do POST por
    (origem, ação, prioridade) — trocar a ação ou a prioridade criava outra
    transição e deixava a antiga para trás. No editor visual, mudar o rótulo
    de uma seta é uma edição, não uma segunda seta.
    """

    acao: Optional[Acao] = None
    atividade_destino_id: Optional[int] = None
    gera_nova_revisao: Optional[bool] = None
    nome: Optional[str] = Field(default=None, max_length=200)
    prioridade: Optional[int] = None
    condicao_json: Optional[dict] = None
    acoes_json: Optional[list[dict]] = None


class PosicaoNo(BaseModel):
    id: int
    x: int
    y: int


class LayoutUpdate(BaseModel):
    posicoes: list[PosicaoNo]


class TransicaoRequest(BaseModel):
    acao: Acao
    observacao: Optional[str] = None


class ValorCampoItem(BaseModel):
    campo_id: int
    valor: str


class CamposUpdate(BaseModel):
    valores: list[ValorCampoItem]


# ══════════════════════ Saída ══════════════════════

class OkOut(BaseModel):
    ok: bool = True


class UsuarioOut(_Base):
    id: int
    username: str
    email: str
    role: str


class UsuarioAdminOut(UsuarioOut):
    is_active: bool


class TokenOut(BaseModel):
    access_token: str
    token_type: str
    user: UsuarioOut


class UserRefOut(_Base):
    id: int
    username: str


class AmbienteOut(_Base):
    id: int
    nome: str


class AreaOut(_Base):
    id: int
    nome: str
    ambiente_id: int


class ProjetoOut(_Base):
    id: int
    nome: str
    area_id: int


class AreaTreeOut(AreaOut):
    projetos: list[ProjetoOut] = []


class AmbienteTreeOut(AmbienteOut):
    areas: list[AreaTreeOut] = []


class TipoDocumentoOut(_Base):
    id: int
    nome: str


class CampoFormularioOut(_Base):
    id: int
    nome: str
    tipo: str
    opcoes: Optional[list[str]] = None
    ordem: int


class AtividadeOut(_Base):
    id: int
    nome: str
    fluxo_id: int
    ordem: int = 0
    role_requerido: Optional[str] = None
    tipo: str = "atividade"
    descricao: Optional[str] = None
    modo_responsavel: str = "qualquer"
    responsavel_id: Optional[int] = None
    grupo_id: Optional[int] = None
    perfil_id: Optional[int] = None
    prazo_horas: Optional[int] = None
    aviso_antecedencia_horas: Optional[int] = None
    calendario_id: Optional[int] = None
    pos_x: Optional[int] = None
    pos_y: Optional[int] = None


class FluxoRefOut(_Base):
    id: int
    numero: int
    nome: str


class FluxoOut(FluxoRefOut):
    descricao: Optional[str] = None
    atividades: list[AtividadeOut] = []


class AtividadeDocOut(AtividadeOut):
    fluxo: FluxoRefOut


class AtividadeRefOut(_Base):
    id: int
    nome: str


class HistoricoAtividadeOut(_Base):
    id: int
    nome: str
    fluxo_id: int


class TransicaoOut(_Base):
    id: int
    atividade_origem_id: int
    atividade_origem_nome: str
    acao: str
    atividade_destino_id: int
    atividade_destino_nome: str
    gera_nova_revisao: bool
    nome: Optional[str] = None
    prioridade: int = 100
    condicao_json: Optional[dict] = None
    acoes_json: Optional[list[dict]] = None
    # Condição em português, para a tela e a auditoria.
    condicao_descrita: str = "sempre"


class ProblemaFluxoOut(BaseModel):
    nivel: str
    codigo: str
    mensagem: str
    atividade_id: Optional[int] = None
    transicao_id: Optional[int] = None


class GrafoFluxoOut(BaseModel):
    fluxo: FluxoRefOut
    nos: list[AtividadeOut]
    transicoes: list[TransicaoOut]
    entradas_externas: list[TransicaoOut] = []
    problemas: list[ProblemaFluxoOut] = []


class DocumentoOut(_ComRevisao, _ComData):
    id: int
    codigo: str
    nome: str
    ambiente_id: int
    area_id: int
    projeto_id: int
    tipo_documento_id: int
    responsavel: UserRefOut
    atividade_atual: Optional[AtividadeDocOut] = None


class ArquivoOut(_ComRevisao, _ComData):
    id: int
    arquivo_nome: str
    # FASE 60: nulo = não verificado; infectado/erro/pendente = bloqueado.
    antivirus_status: Optional[str] = None
    revisao_id: Optional[int] = None
    observacao: Optional[str] = None
    atividade: Optional[AtividadeRefOut] = None
    uploaded_by: UserRefOut


class HistoricoOut(_ComData):
    id: int
    atividade_origem: Optional[HistoricoAtividadeOut] = None
    atividade_destino: HistoricoAtividadeOut
    acao: Optional[str] = None
    observacao: Optional[str] = None
    user: UserRefOut


class ValorCampoOut(BaseModel):
    campo_id: int
    campo_nome: str
    campo_tipo: str
    opcoes: Optional[list[str]] = None
    valor: Optional[str] = None
    # FASE 47
    obrigatorio: bool = False
    ajuda: Optional[str] = None
    secao: Optional[str] = None
    taxonomia_slug: Optional[str] = None


class CamposSalvosOut(BaseModel):
    ok: bool = True
    avisos: list[str] = []


class DocumentoDetalheOut(DocumentoOut):
    arquivos: list[ArquivoOut] = []
    historico: list[HistoricoOut] = []
    # O alias impede que `from_attributes` tente ler a relação ORM homônima
    # (ValorCampo não tem campo_nome/campo_tipo). O router preenche depois,
    # cruzando os valores com a definição do formulário.
    valores_campos: list[ValorCampoOut] = Field(
        default=[], validation_alias="_valores_campos_montados"
    )


class PaginaDocumentosOut(BaseModel):
    total: int
    skip: int
    limit: int
    itens: list[DocumentoOut]


class UploadAceitoOut(BaseModel):
    job_id: str
    status: str
    total_arquivos: int


class JobOut(_ComData):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    job_id: str = Field(validation_alias="id")
    status: str
    documento_id: Optional[int] = None
    erro_msg: Optional[str] = None
