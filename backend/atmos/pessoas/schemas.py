"""Contratos da API do módulo Pessoas."""
import re
from datetime import date, datetime, time
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def so_digitos(v: Optional[str]) -> str:
    return re.sub(r"\D", "", v or "")


def normalizar_cpf(valor: Optional[str]) -> Optional[str]:
    """CPF em 11 dígitos, validado. Vazio vira None (estrangeiro sem CPF)."""
    d = so_digitos(valor)
    if not d:
        return None
    if len(d) != 11 or d == d[0] * 11:
        raise ValueError("CPF inválido")
    for tam in (9, 10):
        soma = sum(int(x) * p for x, p in zip(d, range(tam + 1, 1, -1)))
        dv = (soma * 10) % 11
        if dv == 10:
            dv = 0
        if dv != int(d[tam]):
            raise ValueError("CPF inválido")
    return d


Situacao = Literal["ativo", "inativo", "desligado"]
Genero = Literal["masculino", "feminino", "outro"]
EstadoCivil = Literal["solteiro", "casado", "uniao_estavel", "divorciado", "viuvo", "separado"]

TIPOS_VINCULO = ("conjuge", "pai_mae", "filho", "irmao", "avo", "neto",
                 "responsavel", "dependente", "outro")
REVERSO_VINCULO = {
    "conjuge": "conjuge", "irmao": "irmao", "outro": "outro",
    "pai_mae": "filho", "filho": "pai_mae", "avo": "neto", "neto": "avo",
    "responsavel": "dependente", "dependente": "responsavel",
}


# ── categorias / unidades / grupos ──────────────────────────────────────

class CategoriaIn(BaseModel):
    nome: str = Field(min_length=1, max_length=80)
    descricao: Optional[str] = Field(default=None, max_length=300)
    ativo: bool = True


class CategoriaOut(_Base, CategoriaIn):
    id: int


class UnidadeIn(BaseModel):
    nome: str = Field(min_length=1, max_length=140)
    codigo: Optional[str] = Field(default=None, max_length=30)
    tipo: Optional[str] = Field(default=None, max_length=60)
    unidade_pai_id: Optional[int] = None
    responsavel_id: Optional[int] = None
    anfitriao_id: Optional[int] = None
    cep: Optional[str] = Field(default=None, max_length=9)
    endereco: Optional[str] = Field(default=None, max_length=200)
    numero: Optional[str] = Field(default=None, max_length=20)
    bairro: Optional[str] = Field(default=None, max_length=100)
    cidade: Optional[str] = Field(default=None, max_length=80)
    uf: Optional[str] = Field(default=None, max_length=2)
    dias_encontro: Optional[list[int]] = None
    horario: Optional[time] = None
    ativo: bool = True

    @field_validator("dias_encontro")
    @classmethod
    def _dias(cls, v):
        if v is not None and any(d < 0 or d > 6 for d in v):
            raise ValueError("dias de 0 (segunda) a 6 (domingo)")
        return sorted(set(v)) if v is not None else v


class UnidadeOut(_Base, UnidadeIn):
    id: int
    responsavel_nome: Optional[str] = None
    total_pessoas: int = 0


class GrupoIn(BaseModel):
    nome: str = Field(min_length=1, max_length=140)
    descricao: Optional[str] = None
    unidade_id: Optional[int] = None
    responsavel_id: Optional[int] = None
    ativo: bool = True


class GrupoOut(_Base, GrupoIn):
    id: int
    responsavel_nome: Optional[str] = None
    total_membros: int = 0


class GrupoMembroIn(BaseModel):
    pessoa_id: int
    funcao: Optional[str] = Field(default=None, max_length=80)
    desde: Optional[date] = None
    ativo: bool = True


class GrupoMembroOut(_Base, GrupoMembroIn):
    id: int
    grupo_id: int
    pessoa_nome: Optional[str] = None


# ── pessoa ──────────────────────────────────────────────────────────────

class _PessoaCampos(BaseModel):
    nome_social: Optional[str] = Field(default=None, max_length=140)
    data_nascimento: Optional[date] = None
    genero: Optional[Genero] = None
    estado_civil: Optional[EstadoCivil] = None
    data_casamento: Optional[date] = None
    cpf: Optional[str] = None
    rg: Optional[str] = Field(default=None, max_length=30)
    rg_orgao: Optional[str] = Field(default=None, max_length=30)
    rg_uf: Optional[str] = Field(default=None, max_length=2)
    nacionalidade: Optional[str] = Field(default=None, max_length=60)
    naturalidade: Optional[str] = Field(default=None, max_length=80)
    tipo_sanguineo: Optional[str] = Field(default=None, max_length=5)
    email: Optional[EmailStr] = None
    telefone: Optional[str] = Field(default=None, max_length=30)
    telefone_whatsapp: Optional[bool] = None
    telefone2: Optional[str] = Field(default=None, max_length=30)
    cep: Optional[str] = Field(default=None, max_length=9)
    endereco: Optional[str] = Field(default=None, max_length=200)
    numero: Optional[str] = Field(default=None, max_length=20)
    complemento: Optional[str] = Field(default=None, max_length=100)
    bairro: Optional[str] = Field(default=None, max_length=100)
    cidade: Optional[str] = Field(default=None, max_length=80)
    uf: Optional[str] = Field(default=None, max_length=2)
    pais: Optional[str] = Field(default=None, max_length=60)
    escolaridade: Optional[str] = Field(default=None, max_length=80)
    profissao: Optional[str] = Field(default=None, max_length=80)
    necessidades_especiais: Optional[str] = Field(default=None, max_length=200)
    matricula: Optional[str] = Field(default=None, max_length=30)
    categoria_id: Optional[int] = None
    data_ingresso: Optional[date] = None
    data_saida: Optional[date] = None
    unidade_id: Optional[int] = None
    responsavel_id: Optional[int] = None
    cargo: Optional[str] = Field(default=None, max_length=100)
    campos_extras: Optional[dict] = None
    observacoes: Optional[str] = None

    @field_validator("cpf", mode="before")
    @classmethod
    def _cpf(cls, v):
        return normalizar_cpf(v) if v not in (None, "") else None

    @field_validator("email", mode="before")
    @classmethod
    def _email(cls, v):
        return v or None

    @field_validator("telefone", "telefone2", mode="before")
    @classmethod
    def _telefone(cls, v):
        return so_digitos(v) or None if v not in (None, "") else None

    @field_validator("data_nascimento", "data_casamento", "data_ingresso")
    @classmethod
    def _passado(cls, v):
        if v and v > date.today():
            raise ValueError("a data não pode estar no futuro")
        return v

    @field_validator("uf", "rg_uf", mode="before")
    @classmethod
    def _uf(cls, v):
        return v.upper() if isinstance(v, str) and v else (v or None)


class PessoaCreate(_PessoaCampos):
    nome: str = Field(min_length=2, max_length=140)
    situacao: Situacao = "ativo"
    telefone_whatsapp: bool = False


class PessoaUpdate(_PessoaCampos):
    nome: Optional[str] = Field(default=None, min_length=2, max_length=140)
    situacao: Optional[Situacao] = None


class PessoaResumo(_Base):
    id: int
    nome: str
    nome_social: Optional[str] = None
    matricula: Optional[str] = None
    email: Optional[str] = None
    telefone: Optional[str] = None
    situacao: str
    categoria_id: Optional[int] = None
    categoria_nome: Optional[str] = None
    unidade_id: Optional[int] = None
    unidade_nome: Optional[str] = None
    cargo: Optional[str] = None
    data_nascimento: Optional[date] = None
    tem_foto: bool = False


class PessoaOut(_Base):
    id: int
    nome: str
    situacao: str
    nome_social: Optional[str] = None
    data_nascimento: Optional[date] = None
    genero: Optional[str] = None
    estado_civil: Optional[str] = None
    data_casamento: Optional[date] = None
    cpf: Optional[str] = None
    rg: Optional[str] = None
    rg_orgao: Optional[str] = None
    rg_uf: Optional[str] = None
    nacionalidade: Optional[str] = None
    naturalidade: Optional[str] = None
    tipo_sanguineo: Optional[str] = None
    email: Optional[str] = None
    telefone: Optional[str] = None
    telefone_whatsapp: bool = False
    telefone2: Optional[str] = None
    cep: Optional[str] = None
    endereco: Optional[str] = None
    numero: Optional[str] = None
    complemento: Optional[str] = None
    bairro: Optional[str] = None
    cidade: Optional[str] = None
    uf: Optional[str] = None
    pais: Optional[str] = None
    escolaridade: Optional[str] = None
    profissao: Optional[str] = None
    necessidades_especiais: Optional[str] = None
    matricula: Optional[str] = None
    categoria_id: Optional[int] = None
    data_ingresso: Optional[date] = None
    data_saida: Optional[date] = None
    unidade_id: Optional[int] = None
    responsavel_id: Optional[int] = None
    cargo: Optional[str] = None
    usuario_id: Optional[int] = None
    pasta_projeto_id: Optional[int] = None
    foto_arquivo_id: Optional[int] = None
    campos_extras: Optional[dict] = None
    observacoes: Optional[str] = None
    criado_em: datetime
    atualizado_em: datetime


class PaginaPessoas(BaseModel):
    total: int
    itens: list[PessoaResumo]


# ── ficha ───────────────────────────────────────────────────────────────

class FuncaoIn(BaseModel):
    funcao: str = Field(min_length=1, max_length=80)
    desde: Optional[date] = None
    ativo: bool = True
    observacao: Optional[str] = None


class FuncaoOut(_Base, FuncaoIn):
    id: int


class MarcoIn(BaseModel):
    marco: str = Field(min_length=1, max_length=80)
    data: Optional[date] = None
    observacao: Optional[str] = None


class MarcoOut(_Base, MarcoIn):
    id: int


class VinculoIn(BaseModel):
    relacionada_id: int
    tipo: str
    observacao: Optional[str] = None

    @field_validator("tipo")
    @classmethod
    def _tipo(cls, v):
        if v not in TIPOS_VINCULO:
            raise ValueError(f"tipo deve ser um de {TIPOS_VINCULO}")
        return v


class VinculoOut(_Base):
    id: int
    relacionada_id: int
    relacionada_nome: str
    tipo: str
    observacao: Optional[str] = None


class TipoDocumentoIn(BaseModel):
    nome: str = Field(min_length=1, max_length=80)
    descricao: Optional[str] = Field(default=None, max_length=2000)
    validade_meses: Optional[int] = Field(default=None, ge=1, le=600)
    # Exigido de quem está nas categorias/unidades listadas (vazio = de todos).
    obrigatorio: bool = False
    categorias: Optional[list[int]] = None
    unidades: Optional[list[int]] = None
    permite_envio: bool = True
    ativo: bool = True


class RequisitoIn(BaseModel):
    """exigido: true exige da pessoa, false dispensa, null volta à regra do tipo."""

    exigido: Optional[bool] = None
    observacao: Optional[str] = Field(default=None, max_length=300)


class ExigidosIn(BaseModel):
    tipo_ids: list[int] = Field(default_factory=list)


class AnaliseIn(BaseModel):
    aprovar: bool
    motivo: Optional[str] = Field(default=None, max_length=1000)


class TipoDocumentoOut(_Base, TipoDocumentoIn):
    id: int


class DocumentoPessoaIn(BaseModel):
    tipo_id: Optional[int] = None
    tipo: Optional[str] = Field(default=None, max_length=80)
    numero: Optional[str] = Field(default=None, max_length=60)
    orgao_emissor: Optional[str] = Field(default=None, max_length=80)
    emitido_em: Optional[date] = None
    valido_ate: Optional[date] = None
    observacao: Optional[str] = None
    documento_id: Optional[int] = None
    # Renovação: o documento anterior deixa de gerar alerta.
    substitui_id: Optional[int] = None


class DocumentoPessoaUpdate(BaseModel):
    numero: Optional[str] = Field(default=None, max_length=60)
    orgao_emissor: Optional[str] = Field(default=None, max_length=80)
    emitido_em: Optional[date] = None
    valido_ate: Optional[date] = None
    observacao: Optional[str] = None
    documento_id: Optional[int] = None


class DocumentoPessoaOut(_Base):
    id: int
    pessoa_id: int
    tipo_id: Optional[int] = None
    tipo: str
    numero: Optional[str] = None
    orgao_emissor: Optional[str] = None
    emitido_em: Optional[date] = None
    valido_ate: Optional[date] = None
    observacao: Optional[str] = None
    arquivo_id: Optional[int] = None
    documento_id: Optional[int] = None
    substituido_por_id: Optional[int] = None
    status: str = "aprovado"
    enviado_pela_pessoa: bool = False
    motivo_recusa: Optional[str] = None
    analisado_em: Optional[datetime] = None
    criado_em: Optional[datetime] = None
    # valido|vencendo|vencido|sem_validade|substituido|em_analise|recusado
    situacao: str = "valido"
    dias_para_vencer: Optional[int] = None


class PendenciaDocumento(BaseModel):
    tipo_id: int
    tipo: str
    motivo: str                       # ausente|vencido|em_analise|recusado
    descricao: Optional[str] = None
    permite_envio: bool = True


class Requisito(BaseModel):
    tipo_id: int
    tipo: str
    origem: str                       # regra|individual
    dispensado: bool = False
    descricao: Optional[str] = None
    validade_meses: Optional[int] = None
    permite_envio: bool = True
    observacao: Optional[str] = None


class PessoaFicha(PessoaOut):
    categoria_nome: Optional[str] = None
    unidade_nome: Optional[str] = None
    responsavel_nome: Optional[str] = None
    grupos: list[dict] = []
    funcoes: list[FuncaoOut] = []
    marcos: list[MarcoOut] = []
    vinculos: list[VinculoOut] = []
    documentos: list[DocumentoPessoaOut] = []
    pendencias: list[PendenciaDocumento] = []
    requisitos: list[Requisito] = []
    acompanhados: list[dict] = []
    presencas: dict = {}
    matriculas: list[dict] = []
    entregas: list[dict] = []


class AcessoIn(BaseModel):
    """Dá login a uma pessoa (cria o usuário do núcleo).

    Sem `senha`, a pessoa recebe um convite (link) e cria a própria senha no
    primeiro acesso — o caminho recomendado: o admin não conhece a senha.
    """

    username: str = Field(min_length=3, max_length=100)
    email: Optional[EmailStr] = None
    senha: Optional[str] = Field(default=None, min_length=8, max_length=200)
    perfis: list[str] = Field(default_factory=list)


class ConviteOut(BaseModel):
    link: str
    expira_em: datetime
    enviado: bool


class AcessoOut(BaseModel):
    pessoa: "PessoaOut"
    username: str
    convite: Optional[ConviteOut] = None


class AcessoLoteIn(BaseModel):
    """Dá acesso, por convite, a várias pessoas de uma vez: as escolhidas
    (`pessoa_ids`) ou todas as ativas de um vínculo e/ou filial."""

    pessoa_ids: list[int] = Field(default_factory=list, max_length=500)
    categoria_id: Optional[int] = None
    unidade_id: Optional[int] = None
    perfis: list[str] = Field(default_factory=list)
    simular: bool = False


class AcessoLoteItem(BaseModel):
    pessoa_id: int
    nome: str
    situacao: str                 # 'criado' | 'ja_tem' | 'sem_email' | 'email_em_uso' | 'previsto'
    username: Optional[str] = None
    email: Optional[str] = None
    link: Optional[str] = None
    enviado: bool = False


class AcessoLoteOut(BaseModel):
    criados: int
    ignorados: int
    itens: list[AcessoLoteItem]


# ── encontros ───────────────────────────────────────────────────────────

class EncontroIn(BaseModel):
    titulo: str = Field(min_length=1, max_length=200)
    data: date
    inicio: Optional[time] = None
    unidade_id: Optional[int] = None
    grupo_id: Optional[int] = None
    turma_id: Optional[int] = None
    observacoes: Optional[str] = None


class EncontroOut(_Base, EncontroIn):
    id: int
    presentes: int = 0
    ausentes: int = 0
    justificados: int = 0
    visitantes: int = 0


class PresencaIn(BaseModel):
    pessoa_id: int
    status: Literal["presente", "ausente", "justificado"] = "presente"
    observacao: Optional[str] = Field(default=None, max_length=300)


class VisitanteIn(BaseModel):
    nome: str = Field(min_length=2, max_length=140)
    telefone: Optional[str] = Field(default=None, max_length=30)
    observacao: Optional[str] = Field(default=None, max_length=300)


class ChamadaIn(BaseModel):
    """Lista de presença inteira de uma vez (substitui a anterior)."""

    presencas: list[PresencaIn] = []
    visitantes: list[VisitanteIn] = []


# ── financeiro ──────────────────────────────────────────────────────────

class LancamentoIn(BaseModel):
    tipo: Literal["entrada", "saida"]
    categoria: str = Field(min_length=1, max_length=80)
    valor: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    data: date
    descricao: Optional[str] = Field(default=None, max_length=300)
    forma_pagamento: Optional[str] = Field(default=None, max_length=30)
    pessoa_id: Optional[int] = None
    unidade_id: Optional[int] = None
    encontro_id: Optional[int] = None


class LancamentoOut(_Base, LancamentoIn):
    id: int
    pessoa_nome: Optional[str] = None


# ── comunicados ─────────────────────────────────────────────────────────

class ComunicadoIn(BaseModel):
    titulo: str = Field(min_length=1, max_length=200)
    conteudo: str = Field(min_length=1)
    status: Literal["rascunho", "publicado", "arquivado"] = "rascunho"
    unidade_id: Optional[int] = None


class ComunicadoOut(_Base, ComunicadoIn):
    id: int
    publicado_em: Optional[datetime] = None
    criado_em: datetime


# ── cursos ──────────────────────────────────────────────────────────────

class CursoIn(BaseModel):
    nome: str = Field(min_length=1, max_length=140)
    descricao: Optional[str] = None
    carga_horaria: Optional[int] = Field(default=None, ge=0)
    validade_meses: Optional[int] = Field(default=None, ge=1, le=600)
    ativo: bool = True


class CursoOut(_Base, CursoIn):
    id: int


class TurmaIn(BaseModel):
    curso_id: int
    nome: str = Field(min_length=1, max_length=140)
    inicio: Optional[date] = None
    fim: Optional[date] = None
    instrutor_id: Optional[int] = None
    unidade_id: Optional[int] = None
    ativo: bool = True


class TurmaOut(_Base, TurmaIn):
    id: int
    curso_nome: Optional[str] = None
    total_matriculas: int = 0


class MatriculaIn(BaseModel):
    pessoa_id: int


class MatriculaUpdate(BaseModel):
    situacao: Literal["matriculado", "concluido", "reprovado", "desistente"]
    nota: Optional[Decimal] = Field(default=None, ge=0, le=100)
    concluido_em: Optional[date] = None


class MatriculaOut(_Base):
    id: int
    turma_id: int
    pessoa_id: int
    pessoa_nome: Optional[str] = None
    situacao: str
    nota: Optional[Decimal] = None
    concluido_em: Optional[date] = None
    documento_gerado_id: Optional[int] = None


# ── materiais ───────────────────────────────────────────────────────────

class MaterialIn(BaseModel):
    nome: str = Field(min_length=1, max_length=140)
    descricao: Optional[str] = None
    codigo: Optional[str] = Field(default=None, max_length=60)
    unidade_medida: Optional[str] = Field(default=None, max_length=20)
    ativo: bool = True


class MaterialOut(_Base, MaterialIn):
    id: int


class EntregaIn(BaseModel):
    material_id: int
    pessoa_id: int
    quantidade: Decimal = Field(default=Decimal("1"), gt=0)
    entregue_em: date
    observacao: Optional[str] = Field(default=None, max_length=300)


class EntregaOut(_Base):
    id: int
    material_id: int
    material_nome: Optional[str] = None
    pessoa_id: int
    pessoa_nome: Optional[str] = None
    quantidade: Decimal
    entregue_em: date
    devolvido_em: Optional[date] = None
    observacao: Optional[str] = None
