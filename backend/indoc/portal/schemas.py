"""Schemas do portal externo (FASES 26 e 27)."""
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from indoc.portal.models import TIPOS_ORGANIZACAO


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class OrganizacaoIn(BaseModel):
    nome: str = Field(min_length=1, max_length=200)
    tipo: str
    documento: Optional[str] = Field(default=None, max_length=30)
    contato_email: Optional[EmailStr] = None
    observacao: Optional[str] = None
    ativo: bool = True

    @field_validator("tipo")
    @classmethod
    def _tipo_conhecido(cls, v: str) -> str:
        if v not in TIPOS_ORGANIZACAO:
            raise ValueError(f"tipo inválido. Use um de {list(TIPOS_ORGANIZACAO)}")
        return v


class OrganizacaoUpdate(BaseModel):
    nome: Optional[str] = Field(default=None, min_length=1, max_length=200)
    documento: Optional[str] = Field(default=None, max_length=30)
    contato_email: Optional[EmailStr] = None
    observacao: Optional[str] = None
    ativo: Optional[bool] = None


class OrganizacaoOut(_Base):
    id: int
    nome: str
    tipo: str
    documento: Optional[str] = None
    contato_email: Optional[str] = None
    observacao: Optional[str] = None
    ativo: bool
    created_at: Optional[datetime] = None
    total_usuarios: int = 0
    total_projetos: int = 0


class AcessoIn(BaseModel):
    projeto_id: int
    # Nulo cai no perfil padrão do tipo da organização. É a configuração por
    # projeto que a FASE 27 pede.
    perfil_id: Optional[int] = None
    ativo: bool = True


class AcessoOut(_Base):
    id: int
    organizacao_id: int
    projeto_id: int
    projeto_nome: Optional[str] = None
    perfil_id: Optional[int] = None
    perfil_nome: Optional[str] = None
    ativo: bool
    created_at: Optional[datetime] = None


class UsuarioExternoIn(BaseModel):
    username: str = Field(min_length=3, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8)
    departamento: Optional[str] = Field(default=None, max_length=200)
    cargo: Optional[str] = Field(default=None, max_length=200)


class UsuarioExternoOut(_Base):
    id: int
    username: str
    email: str
    is_active: bool
    cargo: Optional[str] = None
    organizacao_externa_id: Optional[int] = None
    ultimo_login: Optional[datetime] = None


class ProjetoDoPortalOut(BaseModel):
    id: int
    nome: str
    codigo: Optional[str] = None
    area: Optional[str] = None
    ambiente: Optional[str] = None
    permissoes: list[str] = []


class PortalMeOut(BaseModel):
    """O que o portal precisa saber para se montar.

    `permissoes` vem por projeto, não uma lista só: o mesmo cliente pode ter
    consulta num contrato e aprovação noutro.
    """

    usuario: str
    email: str
    externo: bool
    organizacao: Optional[OrganizacaoOut] = None
    projetos: list[ProjetoDoPortalOut] = []


class ResumoPortalOut(BaseModel):
    """Contadores da home do portal.

    Não há um contador de "reprovados": neste sistema a reprovação devolve o
    documento a uma atividade cujo responsável é quem o emitiu, então ela
    chega como TAREFA. Um contador separado seria um segundo caminho para o
    mesmo fato, livre para discordar do primeiro.
    """

    documentos: int
    tarefas: int
    grds_a_confirmar: int
    atrasados: int


__all__ = [
    "OrganizacaoIn", "OrganizacaoUpdate", "OrganizacaoOut",
    "AcessoIn", "AcessoOut",
    "UsuarioExternoIn", "UsuarioExternoOut",
    "ProjetoDoPortalOut", "PortalMeOut", "ResumoPortalOut",
]
