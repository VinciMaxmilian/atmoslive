"""Schemas da codificação documental (FASE 6)."""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from indoc.coding.service import PLACEHOLDERS_ACEITOS, TemplateInvalido, validar_template

Escopo = Literal["global", "ambiente", "area", "projeto"]


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def _template_valido(v: str) -> str:
    try:
        validar_template(v)
    except TemplateInvalido as e:
        raise ValueError(str(e)) from None
    return v


class TemplateCreate(BaseModel):
    nome: str = Field(min_length=1, max_length=200)
    template: str = Field(min_length=1, max_length=300)
    escopo: Escopo = "global"
    escopo_id: Optional[int] = None
    tamanho_sequencial: int = Field(default=5, ge=1, le=12)

    @field_validator("template")
    @classmethod
    def _valida(cls, v: str) -> str:
        return _template_valido(v)

    @model_validator(mode="after")
    def _escopo_coerente(self):
        if self.escopo == "global" and self.escopo_id is not None:
            raise ValueError("escopo global não tem escopo_id")
        if self.escopo != "global" and self.escopo_id is None:
            raise ValueError(f"escopo '{self.escopo}' exige escopo_id")
        return self


class TemplateUpdate(BaseModel):
    nome: Optional[str] = Field(default=None, min_length=1, max_length=200)
    template: Optional[str] = Field(default=None, min_length=1, max_length=300)
    tamanho_sequencial: Optional[int] = Field(default=None, ge=1, le=12)
    ativo: Optional[bool] = None

    @field_validator("template")
    @classmethod
    def _valida(cls, v: Optional[str]) -> Optional[str]:
        return None if v is None else _template_valido(v)


class TemplateOut(_Base):
    id: int
    nome: str
    template: str
    escopo: str
    escopo_id: Optional[int] = None
    tamanho_sequencial: int
    ativo: bool
    sistema: bool
    created_at: Optional[datetime] = None


class PlaceholdersOut(BaseModel):
    """Vocabulário aceito — a UI monta a ajuda a partir daqui."""

    placeholders: list[str] = sorted(PLACEHOLDERS_ACEITOS)
    exemplo: str = "{empresa}-{disciplina}-{projeto}-{tipo}-{seq}"


class PreviaIn(BaseModel):
    """Prévia do código sem consumir o contador."""

    template: str = Field(min_length=1, max_length=300)
    tamanho_sequencial: int = Field(default=5, ge=1, le=12)
    documento_id: Optional[int] = None

    @field_validator("template")
    @classmethod
    def _valida(cls, v: str) -> str:
        return _template_valido(v)


class PreviaOut(BaseModel):
    prefixo: str
    exemplo: str
    faltando: list[str] = []


class CodigoOut(BaseModel):
    documento_id: int
    codigo: str
    anterior: Optional[str] = None
    provisorio: bool = False
    origem: str  # 'template' | 'provisorio' | 'manual'


class CodigoManualIn(BaseModel):
    codigo: str = Field(min_length=1, max_length=100)

    @field_validator("codigo")
    @classmethod
    def _limpo(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("código vazio")
        return v


class ContadorOut(_Base):
    id: int
    chave: str
    valor: int
    atualizado_em: Optional[datetime] = None


class ContadorAjuste(BaseModel):
    """Reposicionar o contador — usado ao migrar de um sistema antigo."""

    valor: int = Field(ge=0)
    observacao: Optional[str] = None
