from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field, field_validator

SEGMENTOS = ("empresa", "igreja", "escola", "associacao", "outro")


class OrganizacaoUpdate(BaseModel):
    nome: Optional[str] = Field(default=None, min_length=2, max_length=200)
    documento: Optional[str] = Field(default=None, max_length=30)
    segmento: Optional[str] = None
    email_contato: Optional[str] = Field(default=None, max_length=200)
    telefone: Optional[str] = Field(default=None, max_length=30)
    integracoes_liberadas: Optional[bool] = None

    @field_validator("segmento")
    @classmethod
    def _segmento(cls, v):
        if v is not None and v not in SEGMENTOS:
            raise ValueError(f"segmento deve ser um de {SEGMENTOS}")
        return v


class ModuloUpdate(BaseModel):
    ativo: bool


class LicencaIn(BaseModel):
    token: str = Field(min_length=20)


class RotuloIn(BaseModel):
    singular: str = Field(min_length=1, max_length=80)
    plural: str = Field(min_length=1, max_length=80)


class PrecoIn(BaseModel):
    valor_base: Decimal = Field(ge=0)
    valor_unidade: Decimal = Field(ge=0)
    franquia: int = Field(ge=0)


class DescontoIn(BaseModel):
    percentual: Decimal = Field(ge=0, le=100)
