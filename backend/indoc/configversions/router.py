"""API das versões de configuração (FASE 82).

Tudo exige admin: o histórico mostra a configuração inteira (responsáveis,
regras, destinatários) e restaurar muda o comportamento da instalação — o
mesmo nível de quem administra a ACL.

| Operação | |
|---|---|
| `GET /config-versoes/escopos` | tipos de configuração versionados |
| `GET /config-versoes/entidades?escopo=` | o que tem versão, com a contagem |
| `GET /config-versoes?escopo=&chave=` | versões de uma configuração (sem o conteúdo) |
| `GET /config-versoes/{id}` | a versão com o conteúdo |
| `GET /config-versoes/{id}/diff?com=` | diferença para outra versão (padrão: a anterior) |
| `GET /config-versoes/{id}/previa` | o que muda se restaurar (atual → versão) |
| `POST /config-versoes/{id}/restaurar` | restaura; cria versão nova; auditado |
| `POST /config-versoes/capturar` | fotografa o estado atual (ponto de partida) |
"""
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.configversions import escopos, service
from indoc.configversions.models import ConfigVersao
from indoc.permissions.deps import exige_admin
from indoc.permissions.service import PermissionService
from indoc.users.models import User

router = APIRouter(prefix="/config-versoes", tags=["versoes-configuracao"])


class EscopoOut(BaseModel):
    nome: str
    rotulo: str
    por_projeto: bool


class EntidadeOut(BaseModel):
    escopo: str
    chave: int
    rotulo: Optional[str] = None
    versoes: int
    ultima_numero: int
    ultima_em: Optional[datetime] = None


class VersaoOut(BaseModel):
    id: int
    escopo: str
    chave: int
    numero: int
    rotulo: Optional[str] = None
    origem: str
    restaurada_de_id: Optional[int] = None
    restaurada_de_numero: Optional[int] = None
    autor: Optional[str] = None
    request_id: Optional[str] = None
    criado_em: datetime


class VersaoDetalheOut(VersaoOut):
    conteudo: dict[str, Any]


class DiffOut(BaseModel):
    de: Optional[VersaoOut] = None
    para: Optional[VersaoOut] = None
    mudancas: list[dict[str, Any]]


class RestauracaoOut(BaseModel):
    restaurada: VersaoOut
    nova: Optional[VersaoOut] = None


class CapturaIn(BaseModel):
    escopo: Optional[str] = None
    chave: Optional[int] = None


def _out(db: Session, v: ConfigVersao) -> dict:
    autor = db.get(User, v.autor_id) if v.autor_id else None
    origem_num = None
    if v.restaurada_de_id:
        r = db.get(ConfigVersao, v.restaurada_de_id)
        origem_num = r.numero if r else None
    return {
        "id": v.id, "escopo": v.escopo, "chave": v.chave, "numero": v.numero,
        "rotulo": v.rotulo, "origem": v.origem, "restaurada_de_id": v.restaurada_de_id,
        "restaurada_de_numero": origem_num, "autor": autor.username if autor else None,
        "request_id": v.request_id, "criado_em": v.criado_em,
    }


def _versao_ou_404(db: Session, versao_id: int) -> ConfigVersao:
    v = db.get(ConfigVersao, versao_id)
    if v is None:
        raise HTTPException(404, "Versão não encontrada")
    return v


def _escopo_ou_400(nome: Optional[str]) -> Optional[escopos.Escopo]:
    if nome is None:
        return None
    if nome not in escopos.REGISTRO:
        raise HTTPException(400, f"Escopo desconhecido: {nome}")
    return escopos.REGISTRO[nome]


@router.get("/escopos", response_model=list[EscopoOut])
def listar_escopos(_: PermissionService = Depends(exige_admin)):
    return [{"nome": e.nome, "rotulo": e.rotulo, "por_projeto": e.por_projeto}
            for e in escopos.REGISTRO.values()]


@router.get("/entidades", response_model=list[EntidadeOut])
def listar_entidades(escopo: Optional[str] = None, db: Session = Depends(get_db),
                     _: PermissionService = Depends(exige_admin)):
    _escopo_ou_400(escopo)
    q = db.query(ConfigVersao.escopo, ConfigVersao.chave, func.count(ConfigVersao.id),
                 func.max(ConfigVersao.numero), func.max(ConfigVersao.criado_em))
    if escopo:
        q = q.filter(ConfigVersao.escopo == escopo)
    saida = []
    for esc, chave, total, ultimo, quando in q.group_by(ConfigVersao.escopo, ConfigVersao.chave).all():
        e = escopos.REGISTRO.get(esc)
        rotulo = e.titulo(db, chave) if e else None
        if rotulo is None:
            u = service.ultima(db, esc, chave)
            rotulo = u.rotulo if u else None
        saida.append({"escopo": esc, "chave": chave, "rotulo": rotulo, "versoes": total,
                      "ultima_numero": ultimo, "ultima_em": quando})
    return sorted(saida, key=lambda x: (x["escopo"], (x["rotulo"] or "").lower(), x["chave"]))


@router.get("", response_model=list[VersaoOut])
def listar(escopo: str, chave: int, limite: int = Query(100, ge=1, le=500),
           db: Session = Depends(get_db), _: PermissionService = Depends(exige_admin)):
    _escopo_ou_400(escopo)
    versoes = (db.query(ConfigVersao)
               .filter(ConfigVersao.escopo == escopo, ConfigVersao.chave == chave)
               .order_by(ConfigVersao.numero.desc(), ConfigVersao.id.desc()).limit(limite).all())
    return [_out(db, v) for v in versoes]


@router.get("/{versao_id}", response_model=VersaoDetalheOut)
def detalhe(versao_id: int, db: Session = Depends(get_db),
            _: PermissionService = Depends(exige_admin)):
    v = _versao_ou_404(db, versao_id)
    return {**_out(db, v), "conteudo": v.conteudo_json}


@router.get("/{versao_id}/diff", response_model=DiffOut)
def comparar(versao_id: int, com: Optional[int] = None, db: Session = Depends(get_db),
             _: PermissionService = Depends(exige_admin)):
    """Diferença de `com` (padrão: a versão anterior da mesma configuração)
    para esta. A v1 comparada com nada mostra tudo como incluído."""
    v = _versao_ou_404(db, versao_id)
    if com is not None:
        outra = _versao_ou_404(db, com)
        if (outra.escopo, outra.chave) != (v.escopo, v.chave):
            raise HTTPException(400, "As versões são de configurações diferentes")
    else:
        outra = (db.query(ConfigVersao)
                 .filter(ConfigVersao.escopo == v.escopo, ConfigVersao.chave == v.chave,
                         ConfigVersao.numero < v.numero)
                 .order_by(ConfigVersao.numero.desc(), ConfigVersao.id.desc()).first())
    return {
        "de": _out(db, outra) if outra else None, "para": _out(db, v),
        "mudancas": service.diff(outra.conteudo_json if outra else None, v.conteudo_json),
    }


@router.get("/{versao_id}/previa", response_model=DiffOut)
def previa(versao_id: int, db: Session = Depends(get_db),
           _: PermissionService = Depends(exige_admin)):
    """O que a restauração mudaria: do estado ATUAL para a versão."""
    v = _versao_ou_404(db, versao_id)
    escopo = escopos.REGISTRO.get(v.escopo)
    if escopo is None:
        raise HTTPException(409, "Escopo não é mais versionado")
    atual = service.fotografar(db, escopo, v.chave)
    return {"de": None, "para": _out(db, v), "mudancas": service.diff(atual, v.conteudo_json)}


@router.post("/{versao_id}/restaurar", response_model=RestauracaoOut)
def restaurar(versao_id: int, db: Session = Depends(get_db),
              perms: PermissionService = Depends(exige_admin)):
    v = _versao_ou_404(db, versao_id)
    antes = service.ultima(db, v.escopo, v.chave)
    try:
        service.restaurar(db, v)
        db.flush()
    except service.Conflito as e:
        db.rollback()
        raise HTTPException(409, str(e)) from None
    except IntegrityError as e:
        db.rollback()
        raise HTTPException(
            409, "A versão não cabe no estado atual (referência ou valor único em conflito): "
                 f"{str(e.orig)[:300]}") from None
    registrar(db, Action.CONFIGURACAO, user=perms.user, entity_type="config_versao",
              entity_id=v.id,
              # Antes/depois por referência (número e hash), não o conteúdo:
              # a fotografia inteira já está nas duas versões.
              before={"versao": antes.numero if antes else None, "hash": antes.hash if antes else None},
              after={"versao_restaurada": v.numero, "hash": v.hash},
              metadata={"escopo": v.escopo, "chave": v.chave, "operacao": "restaurar"},
              commit=False)
    try:
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise HTTPException(409, f"Restauração recusada pelo banco: {str(e.orig)[:300]}") from None
    nova = service.ultima(db, v.escopo, v.chave)
    if nova is not None and antes is not None and nova.id == antes.id:
        nova = None   # já estava igual à versão: nada mudou
    return {"restaurada": _out(db, v), "nova": _out(db, nova) if nova else None}


@router.post("/capturar")
def capturar(data: CapturaIn, db: Session = Depends(get_db),
             perms: PermissionService = Depends(exige_admin)):
    _escopo_ou_400(data.escopo)
    total = service.capturar(db, data.escopo, data.chave)
    if total:
        registrar(db, Action.CONFIGURACAO, user=perms.user, entity_type="config_versao",
                  metadata={"operacao": "capturar", "escopo": data.escopo, "chave": data.chave,
                            "versoes": total}, commit=False)
    db.commit()
    return {"criadas": total}


__all__ = ["router"]
