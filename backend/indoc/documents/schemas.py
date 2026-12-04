"""Schemas das FASES 4, 7 e 8."""
from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from indoc.documents.revisao import ESQUEMAS, STATUS_REVISAO


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class UserRefOut(_Base):
    id: int
    username: str


class ItemRefOut(_Base):
    id: int
    codigo: str
    nome: str


# ────────────────────────── FASE 4 ──────────────────────────

class CampoSistemicoOut(BaseModel):
    nome: str
    rotulo: str


class CamposSistemicosOut(BaseModel):
    """Quais atributos são coluna (fixos) e não campo dinâmico."""

    campos: list[CampoSistemicoOut]


class DocumentoMetadadosUpdate(BaseModel):
    """Atualização parcial: só o que vier no corpo é alterado.

    `exclude_unset` no router distingue "não mandou o campo" de "mandou null
    para limpar" — sem isso, omitir um campo apagaria o valor dele.
    """

    descricao: Optional[str] = None
    disciplina_id: Optional[int] = None
    tipo_documental_id: Optional[int] = None
    categoria_id: Optional[int] = None
    confidencialidade: Optional[str] = Field(default=None, max_length=10)
    status_documental: Optional[str] = Field(default=None, max_length=10)
    data_emissao: Optional[date] = None
    data_prevista: Optional[date] = None
    data_real: Optional[date] = None
    originador_id: Optional[int] = None
    aprovador_id: Optional[int] = None
    idioma: Optional[str] = Field(default=None, max_length=10)
    formato: Optional[str] = Field(default=None, max_length=20)
    paginas: Optional[int] = Field(default=None, ge=0)
    notas: Optional[str] = None


class DocumentoMetadadosOut(_Base):
    id: int
    codigo: str
    nome: str
    descricao: Optional[str] = None
    disciplina: Optional[ItemRefOut] = None
    tipo_documental: Optional[ItemRefOut] = None
    categoria: Optional[ItemRefOut] = None
    confidencialidade: Optional[str] = None
    status_documental: Optional[str] = None
    data_emissao: Optional[date] = None
    data_prevista: Optional[date] = None
    data_real: Optional[date] = None
    originador: Optional[UserRefOut] = None
    aprovador: Optional[UserRefOut] = None
    idioma: Optional[str] = None
    formato: Optional[str] = None
    paginas: Optional[int] = None
    notas: Optional[str] = None


# ────────────────────────── FASE 7 ──────────────────────────

class ArquivoDaRevisaoOut(_Base):
    id: int
    arquivo_nome: str
    tamanho_bytes: Optional[int] = None
    mime_type: Optional[str] = None
    checksum_sha256: Optional[str] = None


class RevisaoOut(_Base):
    id: int
    documento_id: int
    indice: int
    rotulo: str
    descricao: Optional[str] = None
    motivo: Optional[str] = None
    status: str
    criada_por: Optional[UserRefOut] = None
    criada_em: datetime
    emitida_em: Optional[date] = None
    obsoleta_em: Optional[datetime] = None
    arquivos: list[ArquivoDaRevisaoOut] = []


class RevisaoUpdate(BaseModel):
    descricao: Optional[str] = None
    motivo: Optional[str] = None
    status: Optional[str] = None
    emitida_em: Optional[date] = None

    @field_validator("status")
    @classmethod
    def _status_valido(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in STATUS_REVISAO:
            raise ValueError(f"status inválido. Use um de {list(STATUS_REVISAO)}")
        return v


class DiferencaOut(BaseModel):
    campo: str
    de: str
    para: str


class ComparacaoOut(BaseModel):
    revisao_a: RevisaoOut
    revisao_b: RevisaoOut
    diferencas: list[DiferencaOut]
    arquivos_adicionados: list[str]
    arquivos_removidos: list[str]
    arquivos_alterados: list[str]
    arquivos_inalterados: list[str]


class EsquemaUpdate(BaseModel):
    esquema: str

    @field_validator("esquema")
    @classmethod
    def _esquema_valido(cls, v: str) -> str:
        if v not in ESQUEMAS:
            raise ValueError(f"esquema inválido. Use um de {list(ESQUEMAS)}")
        return v


class EsquemaOut(BaseModel):
    projeto_id: int
    esquema: str
    revisoes_renumeradas: int = 0


# ────────────────────────── FASE 8 ──────────────────────────

class IntegridadeOut(BaseModel):
    arquivo_id: int
    arquivo_nome: str
    situacao: str            # integro | corrompido | ausente | sem_registro
    integro: Optional[bool] = None
    checksum_esperado: Optional[str] = None
    checksum_atual: Optional[str] = None
    tamanho_bytes: Optional[int] = None
    observacao: Optional[str] = None


class DuplicadoOut(BaseModel):
    arquivo_id: int
    arquivo_nome: str
    documento_id: int
    documento_nome: Optional[str] = None
    revisao_indice: Optional[int] = None
    created_at: Optional[datetime] = None
