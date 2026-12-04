"""Schemas da taxonomia (FASE 5)."""
import re
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True)


_SLUG = re.compile(r"\A[a-z][a-z0-9_]{1,49}\Z")
_CODIGO = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,29}\Z")


class TaxonomyCreate(BaseModel):
    slug: str
    nome: str = Field(min_length=1, max_length=200)
    descricao: Optional[str] = None
    hierarquica: bool = False

    @field_validator("slug")
    @classmethod
    def _slug_valida(cls, v: str) -> str:
        v = v.strip().lower()
        if not _SLUG.match(v):
            raise ValueError(
                "slug deve começar com letra e conter só minúsculas, dígitos e '_'"
            )
        return v


class TaxonomyUpdate(BaseModel):
    nome: Optional[str] = Field(default=None, min_length=1, max_length=200)
    descricao: Optional[str] = None
    ativo: Optional[bool] = None


class TaxonomyOut(_Base):
    id: int
    slug: str
    nome: str
    descricao: Optional[str] = None
    hierarquica: bool
    sistema: bool
    ativo: bool
    total_itens: int = 0


class ItemCreate(BaseModel):
    codigo: str
    nome: str = Field(min_length=1, max_length=200)
    descricao: Optional[str] = None
    parent_id: Optional[int] = None
    ordem: int = 0

    @field_validator("codigo")
    @classmethod
    def _codigo_valido(cls, v: str) -> str:
        v = v.strip().upper()
        if not _CODIGO.match(v):
            raise ValueError(
                "código deve ser alfanumérico (aceita '.', '_' e '-'), até 30 caracteres"
            )
        return v


class ItemUpdate(BaseModel):
    nome: Optional[str] = Field(default=None, min_length=1, max_length=200)
    descricao: Optional[str] = None
    parent_id: Optional[int] = None
    ordem: Optional[int] = None
    ativo: Optional[bool] = None


class ItemOut(_Base):
    id: int
    taxonomia_id: int
    parent_id: Optional[int] = None
    codigo: str
    nome: str
    descricao: Optional[str] = None
    ordem: int
    ativo: bool
    caminho: str = ""


class ItemRefOut(_Base):
    """Forma enxuta usada dentro do documento."""

    id: int
    codigo: str
    nome: str
