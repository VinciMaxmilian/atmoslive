"""Escopo de dados: sobre QUAIS pessoas um usuário pode agir.

Herdado do Irenio. A permissão (`pessoas:ler`) diz se a pessoa vê o cadastro
inteiro. Quem não a tem mas é RESPONSÁVEL por algo — líder de unidade
(e das unidades abaixo dela), responsável de grupo, gestor direto — vê o seu
recorte e pode fazer a chamada dos encontros desse recorte. O escopo vem dos
dados (quem lidera o quê), não de um papel.
"""
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from atmos.pessoas.models import Encontro, GrupoMembro, GrupoPessoas, Pessoa, Unidade
from atmos.plataforma.acesso import pode
from atmos.plataforma.permissoes import PESSOAS_EDITAR, PESSOAS_LER
from indoc.users.models import User


@dataclass
class Escopo:
    total: bool = False
    pode_editar: bool = False
    pessoa_id: Optional[int] = None
    unidades: set[int] = field(default_factory=set)
    grupos: set[int] = field(default_factory=set)

    @property
    def vazio(self) -> bool:
        return not self.total and self.pessoa_id is None


def descendentes(db: Session, raizes: set[int]) -> set[int]:
    todas = set(raizes)
    fronteira = set(raizes)
    while fronteira:
        filhos = {i for (i,) in db.query(Unidade.id).filter(
            Unidade.unidade_pai_id.in_(fronteira)).all()} - todas
        todas |= filhos
        fronteira = filhos
    return todas


def calcular(db: Session, user: User) -> Escopo:
    editar = pode(db, user, PESSOAS_EDITAR)
    if pode(db, user, PESSOAS_LER):
        return Escopo(total=True, pode_editar=editar)
    p = db.query(Pessoa).filter(Pessoa.usuario_id == user.id, Pessoa.excluido_em.is_(None)).first()
    if p is None:
        return Escopo(pode_editar=editar)
    lideradas = {i for (i,) in db.query(Unidade.id).filter(Unidade.responsavel_id == p.id).all()}
    grupos = {i for (i,) in db.query(GrupoPessoas.id).filter(GrupoPessoas.responsavel_id == p.id).all()}
    return Escopo(pode_editar=editar, pessoa_id=p.id,
                  unidades=descendentes(db, lideradas), grupos=grupos)


def filtro(esc: Escopo):
    """Condição SQL das pessoas visíveis (None = sem restrição)."""
    if esc.total:
        return None
    if esc.pessoa_id is None:
        return Pessoa.id.is_(None)       # nada
    conds = [Pessoa.id == esc.pessoa_id, Pessoa.responsavel_id == esc.pessoa_id]
    if esc.unidades:
        conds.append(Pessoa.unidade_id.in_(esc.unidades))
    if esc.grupos:
        conds.append(Pessoa.id.in_(select(GrupoMembro.pessoa_id).where(
            GrupoMembro.grupo_id.in_(esc.grupos))))
    return or_(*conds)


def ve_pessoa(db: Session, esc: Escopo, pessoa_id: int) -> bool:
    if esc.total:
        return True
    cond = filtro(esc)
    return db.query(Pessoa.id).filter(Pessoa.id == pessoa_id, cond).first() is not None


def lidera_encontro(esc: Escopo, enc: Encontro) -> bool:
    return bool((enc.unidade_id and enc.unidade_id in esc.unidades)
                or (enc.grupo_id and enc.grupo_id in esc.grupos))
