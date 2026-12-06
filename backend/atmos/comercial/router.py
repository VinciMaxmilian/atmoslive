"""API do módulo Comercial (representantes)."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from atmos.comercial import service
from atmos.comercial.models import (
    Cliente,
    Cnae,
    Despesa,
    Estabelecimento,
    ImportacaoBase,
    Municipio,
    Representante,
    Rota,
    RotaParada,
    Venda,
)
from atmos.plataforma.acesso import pode
from atmos.plataforma.permissoes import COMERCIAL_GERIR, COMERCIAL_USAR
from auth import get_current_user
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.users.models import User

router = APIRouter(prefix="/comercial", tags=["comercial"])


# ── contexto: quem é o representante, e se gere a equipe ────────────────

@dataclass
class Ctx:
    db: Session
    user: User
    gerir: bool
    rep: Optional[Representante]

    def representante(self, representante_id: Optional[int] = None) -> Representante:
        """O representante sobre o qual agir: o próprio, ou outro se for gestor."""
        if representante_id and representante_id != getattr(self.rep, "id", None):
            if not self.gerir:
                raise HTTPException(403, "Só o gestor age em nome de outro representante")
            r = self.db.get(Representante, representante_id)
            if r is None:
                raise HTTPException(404, "Representante não encontrado")
            return r
        if self.rep is None:
            raise HTTPException(403, "Seu usuário não está cadastrado como representante")
        return self.rep

    def escopo(self, coluna, representante_id: Optional[int] = None):
        """Filtro de linhas: gestor vê todos (ou o escolhido); representante, as dele."""
        if self.gerir:
            return coluna == representante_id if representante_id else None
        if self.rep is None:
            raise HTTPException(403, "Seu usuário não está cadastrado como representante")
        return coluna == self.rep.id


def ctx(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> Ctx:
    gerir = pode(db, user, COMERCIAL_GERIR)
    rep = db.query(Representante).filter_by(usuario_id=user.id, ativo=True).first()
    if not gerir and not (rep and pode(db, user, COMERCIAL_USAR)):
        raise HTTPException(403, "Sem acesso ao módulo Comercial")
    return Ctx(db, user, gerir, rep)


def _filtrar(q, c: Ctx, coluna, representante_id: Optional[int]):
    cond = c.escopo(coluna, representante_id)
    return q.filter(cond) if cond is not None else q


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ── representantes ──────────────────────────────────────────────────────

class RepresentanteIn(BaseModel):
    usuario_id: int
    nome: str = Field(min_length=2, max_length=140)
    percentual_comissao: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    custo_km: Decimal = Field(default=Decimal("0"), ge=0)
    meta_mensal: Optional[Decimal] = Field(default=None, ge=0)
    base_endereco: Optional[str] = Field(default=None, max_length=300)
    ativo: bool = True


class RepresentanteOut(_Base, RepresentanteIn):
    id: int
    base_lat: Optional[float] = None
    base_lon: Optional[float] = None


@router.get("/eu")
def eu(c: Ctx = Depends(ctx)):
    return {"gerir": c.gerir, "representante": RepresentanteOut.model_validate(c.rep).model_dump(mode="json") if c.rep else None}


@router.get("/representantes", response_model=list[RepresentanteOut])
def listar_representantes(c: Ctx = Depends(ctx)):
    q = c.db.query(Representante)
    if not c.gerir:
        q = q.filter(Representante.id == getattr(c.rep, "id", -1))
    return q.order_by(Representante.nome).all()


def _geo_base(db: Session, r: Representante) -> None:
    from atmos.comercial import geo
    if r.base_endereco:
        coord = geo.geocodificar(db, {"logradouro": r.base_endereco})
        r.base_lat, r.base_lon = coord if coord else (None, None)


@router.post("/representantes", response_model=RepresentanteOut, status_code=201)
def criar_representante(data: RepresentanteIn, c: Ctx = Depends(ctx)):
    if not c.gerir:
        raise HTTPException(403, "Sem permissão: comercial:gerir")
    if c.db.get(User, data.usuario_id) is None:
        raise HTTPException(400, "Usuário não existe")
    if c.db.query(Representante).filter_by(usuario_id=data.usuario_id).first():
        raise HTTPException(409, "Este usuário já é representante")
    if data.ativo:
        service.garantir_limite_representantes(c.db)
    r = Representante(**data.model_dump())
    _geo_base(c.db, r)
    c.db.add(r)
    c.db.commit()
    c.db.refresh(r)
    registrar(c.db, Action.CRIACAO, user=c.user, entity_type="representante", entity_id=r.id,
              after=data.model_dump(mode="json"))
    return r


@router.put("/representantes/{rep_id:int}", response_model=RepresentanteOut)
def atualizar_representante(rep_id: int, data: RepresentanteIn, c: Ctx = Depends(ctx)):
    if not c.gerir:
        raise HTTPException(403, "Sem permissão: comercial:gerir")
    r = c.db.get(Representante, rep_id)
    if r is None:
        raise HTTPException(404, "Representante não encontrado")
    if data.ativo and not r.ativo:
        service.garantir_limite_representantes(c.db)
    mudou_base = data.base_endereco != r.base_endereco
    for k, v in data.model_dump().items():
        setattr(r, k, v)
    if mudou_base:
        _geo_base(c.db, r)
    c.db.commit()
    c.db.refresh(r)
    return r


# ── base da Receita ─────────────────────────────────────────────────────

@router.get("/base")
def base(c: Ctx = Depends(ctx)):
    por_uf = dict(c.db.query(Estabelecimento.uf, func.count(Estabelecimento.cnpj)).group_by(Estabelecimento.uf).all())
    ultima = c.db.query(ImportacaoBase).order_by(ImportacaoBase.id.desc()).first()
    return {
        "total": sum(por_uf.values()), "por_uf": por_uf,
        "cnaes": c.db.query(func.count(Cnae.codigo)).scalar(),
        "ultima_importacao": None if ultima is None else {
            "id": ultima.id, "competencia": ultima.competencia, "status": ultima.status, "filtros": ultima.filtros,
            "lidos": ultima.lidos, "gravados": ultima.gravados, "erro": ultima.erro,
            "iniciado_em": ultima.iniciado_em, "concluido_em": ultima.concluido_em},
        "aviso": "Dados públicos do CNPJ (Receita Federal). Telefone e e-mail podem estar desatualizados; "
                 "complete com o contato real. Respeite quem pedir para não ser contatado (LGPD).",
    }


class ImportarIn(BaseModel):
    ufs: list[str] = Field(min_length=1)
    municipios: list[str] = Field(default_factory=list)
    competencia: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    apenas_ativas: bool = True
    baixar: bool = True


@router.post("/base/importar", status_code=202)
def importar_base(data: ImportarIn, c: Ctx = Depends(ctx)):
    """Baixa os dados abertos do CNPJ (se pedido) e importa a região, em segundo plano."""
    if not c.gerir:
        raise HTTPException(403, "Sem permissão: comercial:gerir")
    from atmos import tarefas
    tarefas.importar_base_receita.delay(data.model_dump())
    registrar(c.db, Action.IMPORTACAO, user=c.user, entity_type="base_receita", metadata=data.model_dump())
    return {"status": "enfileirada"}


@router.get("/cnaes")
def cnaes(c: Ctx = Depends(ctx), busca: Optional[str] = None, codigos: Optional[str] = None,
          limit: int = Query(30, le=200)):
    q = c.db.query(Cnae)
    if codigos:
        q = q.filter(Cnae.codigo.in_([x.strip() for x in codigos.split(",") if x.strip()]))
    elif busca:
        t = busca.strip()
        digitos = "".join(ch for ch in t if ch.isdigit())
        q = q.filter(or_(func.lower(Cnae.descricao).like(f"%{t.lower()}%"),
                         Cnae.codigo.like(f"{digitos}%") if digitos else False))
    return [{"codigo": x.codigo, "descricao": x.descricao} for x in q.order_by(Cnae.codigo).limit(limit).all()]


@router.get("/municipios")
def municipios(c: Ctx = Depends(ctx), uf: Optional[str] = None, busca: Optional[str] = None,
               limit: int = Query(50, le=1000)):
    q = c.db.query(Municipio)
    if uf:
        q = q.filter(Municipio.uf == uf.upper())
    if busca:
        q = q.filter(func.lower(Municipio.nome).like(f"%{busca.lower()}%"))
    return [{"codigo": m.codigo, "nome": m.nome, "uf": m.uf} for m in q.order_by(Municipio.nome).limit(limit).all()]


# ── prospecção ──────────────────────────────────────────────────────────

@router.get("/prospeccao")
def prospeccao(c: Ctx = Depends(ctx), uf: str = Query(min_length=2, max_length=2),
               municipio: Optional[str] = None, cnaes: Optional[str] = None, incluir_secundario: bool = False,
               bairro: Optional[str] = None, cep: Optional[str] = None, busca: Optional[str] = None,
               com_telefone: bool = False, ocultar_carteira: bool = False,
               skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500)):
    lista = [x.strip().replace("-", "").replace("/", "").zfill(7) for x in (cnaes or "").split(",") if x.strip()]
    return service.prospectar(c.db, c.rep, uf=uf, municipio=municipio, cnaes=lista or None,
                              incluir_secundario=incluir_secundario, bairro=bairro, cep=cep, busca=busca,
                              com_telefone=com_telefone, ocultar_carteira=ocultar_carteira, skip=skip, limit=limit)


class AdicionarIn(BaseModel):
    cnpjs: list[str] = Field(min_length=1, max_length=500)
    representante_id: Optional[int] = None


@router.post("/prospeccao/adicionar")
def adicionar(data: AdicionarIn, c: Ctx = Depends(ctx)):
    return service.adicionar_da_base(c.db, c.representante(data.representante_id), data.cnpjs)


# ── carteira de clientes ────────────────────────────────────────────────

Status = Literal["prospect", "contatado", "cliente", "perdido"]


class ClienteIn(BaseModel):
    nome: str = Field(min_length=2, max_length=200)
    cnpj: Optional[str] = Field(default=None, max_length=18)
    cnae: Optional[str] = Field(default=None, max_length=7)
    status: Status = "prospect"
    logradouro: Optional[str] = Field(default=None, max_length=250)
    numero: Optional[str] = Field(default=None, max_length=20)
    bairro: Optional[str] = Field(default=None, max_length=100)
    cidade: Optional[str] = Field(default=None, max_length=120)
    uf: Optional[str] = Field(default=None, max_length=2)
    cep: Optional[str] = Field(default=None, max_length=9)
    telefone: Optional[str] = Field(default=None, max_length=30)
    email: Optional[str] = Field(default=None, max_length=200)
    contato_nome: Optional[str] = Field(default=None, max_length=140)
    nao_contatar: bool = False
    observacoes: Optional[str] = None
    representante_id: Optional[int] = None


class ClienteOut(_Base):
    id: int
    representante_id: int
    nome: str
    cnpj: Optional[str] = None
    cnae: Optional[str] = None
    status: str
    origem: str
    logradouro: Optional[str] = None
    numero: Optional[str] = None
    bairro: Optional[str] = None
    cidade: Optional[str] = None
    uf: Optional[str] = None
    cep: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    telefone: Optional[str] = None
    email: Optional[str] = None
    contato_nome: Optional[str] = None
    nao_contatar: bool = False
    observacoes: Optional[str] = None
    ultima_visita_em: Optional[object] = None


def _cliente(c: Ctx, cliente_id: int) -> Cliente:
    cl = c.db.get(Cliente, cliente_id)
    if cl is None or (not c.gerir and cl.representante_id != getattr(c.rep, "id", None)):
        raise HTTPException(404, "Cliente não encontrado")
    return cl


def _limpo(dados: dict) -> dict:
    for k in ("cnpj", "cep"):
        if dados.get(k):
            dados[k] = "".join(ch for ch in dados[k] if ch.isdigit()) or None
    if dados.get("uf"):
        dados["uf"] = dados["uf"].upper()
    return dados


@router.get("/clientes")
def listar_clientes(c: Ctx = Depends(ctx), status: Optional[str] = None, busca: Optional[str] = None,
                    bairro: Optional[str] = None, representante_id: Optional[int] = None,
                    skip: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=1000)):
    q = _filtrar(c.db.query(Cliente), c, Cliente.representante_id, representante_id)
    if status:
        q = q.filter(Cliente.status == status)
    if bairro:
        q = q.filter(func.lower(Cliente.bairro).like(f"%{bairro.lower()}%"))
    if busca:
        t = f"%{busca.lower()}%"
        q = q.filter(or_(func.lower(Cliente.nome).like(t), Cliente.cnpj.like(t), func.lower(Cliente.cidade).like(t)))
    total = q.count()
    itens = q.order_by(Cliente.nome).offset(skip).limit(limit).all()
    return {"total": total, "itens": [ClienteOut.model_validate(x).model_dump() for x in itens]}


@router.post("/clientes", response_model=ClienteOut, status_code=201)
def criar_cliente(data: ClienteIn, c: Ctx = Depends(ctx)):
    dados = _limpo(data.model_dump())
    rep = c.representante(dados.pop("representante_id"))
    cl = Cliente(representante_id=rep.id, origem="manual", **dados)
    c.db.add(cl)
    c.db.commit()
    service.geocodificar_cliente(c.db, cl)
    c.db.refresh(cl)
    return cl


@router.put("/clientes/{cliente_id:int}", response_model=ClienteOut)
def atualizar_cliente(cliente_id: int, data: ClienteIn, c: Ctx = Depends(ctx)):
    cl = _cliente(c, cliente_id)
    dados = _limpo(data.model_dump())
    dados.pop("representante_id")
    mudou_endereco = any(dados.get(k) != getattr(cl, k) for k in ("logradouro", "numero", "bairro", "cidade", "uf", "cep"))
    for k, v in dados.items():
        setattr(cl, k, v)
    c.db.commit()
    if mudou_endereco:
        cl.lat = cl.lon = None
        service.geocodificar_cliente(c.db, cl)
    c.db.refresh(cl)
    return cl


@router.delete("/clientes/{cliente_id:int}", status_code=204)
def excluir_cliente(cliente_id: int, c: Ctx = Depends(ctx)):
    cl = _cliente(c, cliente_id)
    if c.db.query(RotaParada.id).filter_by(cliente_id=cl.id).first() or c.db.query(Venda.id).filter_by(cliente_id=cl.id).first():
        raise HTTPException(409, "Cliente com visitas ou vendas: marque como perdido em vez de excluir")
    c.db.delete(cl)
    c.db.commit()


@router.post("/clientes/geocodificar")
def geocodificar_clientes(c: Ctx = Depends(ctx), representante_id: Optional[int] = None,
                          limite: int = Query(20, ge=1, le=200)):
    """Localiza no mapa os clientes ainda sem coordenada (poucos por vez: o serviço tem limite)."""
    q = _filtrar(c.db.query(Cliente), c, Cliente.representante_id, representante_id).filter(Cliente.lat.is_(None))
    ok = falha = 0
    for cl in q.limit(limite).all():
        if service.geocodificar_cliente(c.db, cl):
            ok += 1
        else:
            falha += 1
    restantes = _filtrar(c.db.query(func.count(Cliente.id)), c, Cliente.representante_id, representante_id).filter(
        Cliente.lat.is_(None)).scalar()
    return {"localizados": ok, "nao_localizados": falha, "restantes_sem_local": restantes}


@router.get("/mapa")
def mapa(c: Ctx = Depends(ctx), representante_id: Optional[int] = None, status: Optional[str] = None):
    q = _filtrar(c.db.query(Cliente), c, Cliente.representante_id, representante_id).filter(Cliente.lat.isnot(None))
    if status:
        q = q.filter(Cliente.status == status)
    return [{"id": x.id, "nome": x.nome, "status": x.status, "lat": x.lat, "lon": x.lon, "bairro": x.bairro,
             "telefone": x.telefone, "representante_id": x.representante_id} for x in q.limit(5000).all()]


# ── rotas ───────────────────────────────────────────────────────────────

class RotaIn(BaseModel):
    nome: str = Field(min_length=1, max_length=140)
    data: date
    cliente_ids: list[int] = Field(min_length=1, max_length=60)
    origem_endereco: Optional[str] = Field(default=None, max_length=300)
    origem_lat: Optional[float] = None
    origem_lon: Optional[float] = None
    voltar_origem: bool = True
    representante_id: Optional[int] = None


def _rota_out(rota: Rota) -> dict:
    return {
        "id": rota.id, "representante_id": rota.representante_id, "nome": rota.nome, "data": rota.data,
        "origem_endereco": rota.origem_endereco, "origem_lat": rota.origem_lat, "origem_lon": rota.origem_lon,
        "voltar_origem": rota.voltar_origem, "distancia_km": rota.distancia_km,
        "metodo_distancia": rota.metodo_distancia, "status": rota.status,
        "link_navegacao": service.link_navegacao(rota),
        "paradas": [{"id": p.id, "ordem": p.ordem, "status": p.status, "observacao": p.observacao,
                     "visitado_em": p.visitado_em, "distancia_anterior_km": p.distancia_anterior_km,
                     "cliente": {"id": p.cliente.id, "nome": p.cliente.nome, "lat": p.cliente.lat, "lon": p.cliente.lon,
                                 "endereco": " ".join(x for x in (p.cliente.logradouro, p.cliente.numero) if x),
                                 "bairro": p.cliente.bairro, "telefone": p.cliente.telefone,
                                 "contato_nome": p.cliente.contato_nome, "status": p.cliente.status}}
                    for p in rota.paradas],
    }


def _rota(c: Ctx, rota_id: int) -> Rota:
    r = c.db.get(Rota, rota_id)
    if r is None or (not c.gerir and r.representante_id != getattr(c.rep, "id", None)):
        raise HTTPException(404, "Rota não encontrada")
    return r


@router.get("/rotas")
def listar_rotas(c: Ctx = Depends(ctx), representante_id: Optional[int] = None,
                 de: Optional[date] = None, ate: Optional[date] = None):
    q = _filtrar(c.db.query(Rota), c, Rota.representante_id, representante_id)
    if de:
        q = q.filter(Rota.data >= de)
    if ate:
        q = q.filter(Rota.data <= ate)
    saida = []
    for r in q.order_by(Rota.data.desc(), Rota.id.desc()).limit(200).all():
        estados = [p.status for p in r.paradas]
        saida.append({"id": r.id, "nome": r.nome, "data": r.data, "status": r.status, "distancia_km": r.distancia_km,
                      "paradas": len(estados), "visitadas": estados.count("visitado"),
                      "representante_id": r.representante_id})
    return saida


@router.post("/rotas", status_code=201)
def criar_rota(data: RotaIn, c: Ctx = Depends(ctx)):
    rep = c.representante(data.representante_id)
    clientes = c.db.query(Cliente).filter(Cliente.id.in_(data.cliente_ids), Cliente.representante_id == rep.id).all()
    if len(clientes) != len(set(data.cliente_ids)):
        raise HTTPException(400, "Há clientes que não são da carteira deste representante")
    if any(cl.nao_contatar for cl in clientes):
        raise HTTPException(400, "A rota inclui cliente que pediu para não ser contatado")
    origem_lat, origem_lon, origem_end = data.origem_lat, data.origem_lon, data.origem_endereco
    if origem_lat is None and not origem_end and rep.base_lat is not None:
        origem_lat, origem_lon, origem_end = rep.base_lat, rep.base_lon, rep.base_endereco
    rota = Rota(representante_id=rep.id, nome=data.nome, data=data.data, origem_endereco=origem_end,
                origem_lat=origem_lat, origem_lon=origem_lon, voltar_origem=data.voltar_origem)
    c.db.add(rota)
    c.db.commit()
    try:
        info = service.montar_rota(c.db, rota, clientes)
    except HTTPException:
        c.db.delete(rota)
        c.db.commit()
        raise
    c.db.refresh(rota)
    return _rota_out(rota) | info


@router.get("/rotas/{rota_id:int}")
def ver_rota(rota_id: int, c: Ctx = Depends(ctx)):
    return _rota_out(_rota(c, rota_id))


@router.post("/rotas/{rota_id:int}/reotimizar")
def reotimizar(rota_id: int, c: Ctx = Depends(ctx)):
    """Reordena só as paradas que faltam (útil no meio do dia)."""
    rota = _rota(c, rota_id)
    clientes = [p.cliente for p in rota.paradas]
    estados = {p.cliente_id: (p.status, p.visitado_em, p.observacao) for p in rota.paradas}
    info = service.montar_rota(c.db, rota, clientes)
    for p in c.db.query(RotaParada).filter_by(rota_id=rota.id).all():
        p.status, p.visitado_em, p.observacao = estados.get(p.cliente_id, ("pendente", None, None))
    c.db.commit()
    c.db.refresh(rota)
    return _rota_out(rota) | info


class VisitaIn(BaseModel):
    status: Literal["pendente", "visitado", "nao_atendido", "pulado"]
    observacao: Optional[str] = Field(default=None, max_length=2000)


@router.put("/rotas/{rota_id:int}/paradas/{parada_id:int}")
def registrar_visita(rota_id: int, parada_id: int, data: VisitaIn, c: Ctx = Depends(ctx)):
    rota = _rota(c, rota_id)
    parada = c.db.query(RotaParada).filter_by(id=parada_id, rota_id=rota.id).first()
    if parada is None:
        raise HTTPException(404, "Parada não encontrada")
    service.marcar_visita(c.db, parada, data.status, data.observacao)
    c.db.refresh(rota)
    return _rota_out(rota)


@router.delete("/rotas/{rota_id:int}", status_code=204)
def excluir_rota(rota_id: int, c: Ctx = Depends(ctx)):
    rota = _rota(c, rota_id)
    if any(p.status != "pendente" for p in rota.paradas):
        raise HTTPException(409, "Rota com visitas registradas não pode ser excluída")
    c.db.delete(rota)
    c.db.commit()


# ── vendas e comissões ──────────────────────────────────────────────────

class VendaIn(BaseModel):
    data: date
    valor: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    cliente_id: Optional[int] = None
    rota_parada_id: Optional[int] = None
    descricao: Optional[str] = Field(default=None, max_length=300)
    comissao_percentual: Optional[Decimal] = Field(default=None, ge=0, le=100)
    representante_id: Optional[int] = None


class VendaOut(_Base):
    id: int
    representante_id: int
    cliente_id: Optional[int] = None
    data: date
    valor: Decimal
    descricao: Optional[str] = None
    comissao_percentual: Decimal
    comissao_valor: Decimal
    comissao_status: str
    comissao_paga_em: Optional[date] = None
    cliente_nome: Optional[str] = None


def _venda_out(db: Session, v: Venda) -> dict:
    nome = db.query(Cliente.nome).filter(Cliente.id == v.cliente_id).scalar() if v.cliente_id else None
    return VendaOut.model_validate(v).model_dump(mode="json") | {"cliente_nome": nome}


@router.get("/vendas")
def listar_vendas(c: Ctx = Depends(ctx), representante_id: Optional[int] = None, de: Optional[date] = None,
                  ate: Optional[date] = None, comissao_status: Optional[str] = None):
    q = _filtrar(c.db.query(Venda), c, Venda.representante_id, representante_id)
    if de:
        q = q.filter(Venda.data >= de)
    if ate:
        q = q.filter(Venda.data <= ate)
    if comissao_status:
        q = q.filter(Venda.comissao_status == comissao_status)
    return [_venda_out(c.db, v) for v in q.order_by(Venda.data.desc(), Venda.id.desc()).limit(1000).all()]


@router.post("/vendas", status_code=201)
def criar_venda(data: VendaIn, c: Ctx = Depends(ctx)):
    dados = data.model_dump()
    rep = c.representante(dados.pop("representante_id"))
    if dados.get("comissao_percentual") is not None and not c.gerir:
        dados["comissao_percentual"] = None   # percentual é do cadastro; só o gestor muda caso a caso
    v = service.registrar_venda(c.db, rep, dados)
    registrar(c.db, Action.CRIACAO, user=c.user, entity_type="venda", entity_id=v.id,
              metadata={"valor": str(v.valor), "comissao": str(v.comissao_valor)})
    return _venda_out(c.db, v)


class ComissaoIn(BaseModel):
    paga: bool
    data: Optional[date] = None


@router.put("/vendas/{venda_id:int}/comissao")
def marcar_comissao(venda_id: int, data: ComissaoIn, c: Ctx = Depends(ctx)):
    if not c.gerir:
        raise HTTPException(403, "Sem permissão: comercial:gerir")
    v = c.db.get(Venda, venda_id)
    if v is None:
        raise HTTPException(404, "Venda não encontrada")
    v.comissao_status = "paga" if data.paga else "pendente"
    v.comissao_paga_em = (data.data or date.today()) if data.paga else None
    c.db.commit()
    registrar(c.db, Action.EDICAO, user=c.user, entity_type="comissao", entity_id=v.id,
              metadata={"paga": data.paga})
    return _venda_out(c.db, v)


@router.delete("/vendas/{venda_id:int}", status_code=204)
def excluir_venda(venda_id: int, c: Ctx = Depends(ctx)):
    v = c.db.get(Venda, venda_id)
    if v is None or (not c.gerir and v.representante_id != getattr(c.rep, "id", None)):
        raise HTTPException(404, "Venda não encontrada")
    if v.comissao_status == "paga":
        raise HTTPException(409, "Comissão já paga: a venda não pode ser excluída")
    c.db.delete(v)
    c.db.commit()


# ── despesas ────────────────────────────────────────────────────────────

TipoDespesa = Literal["combustivel", "alimentacao", "pedagio", "hospedagem", "estacionamento", "outros"]


class DespesaIn(BaseModel):
    data: date
    tipo: TipoDespesa
    valor: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    km: Optional[float] = Field(default=None, ge=0)
    rota_id: Optional[int] = None
    descricao: Optional[str] = Field(default=None, max_length=300)
    representante_id: Optional[int] = None


class DespesaOut(_Base):
    id: int
    representante_id: int
    rota_id: Optional[int] = None
    data: date
    tipo: str
    valor: Decimal
    km: Optional[float] = None
    descricao: Optional[str] = None


@router.get("/despesas", response_model=list[DespesaOut])
def listar_despesas(c: Ctx = Depends(ctx), representante_id: Optional[int] = None,
                    de: Optional[date] = None, ate: Optional[date] = None, tipo: Optional[str] = None):
    q = _filtrar(c.db.query(Despesa), c, Despesa.representante_id, representante_id)
    if de:
        q = q.filter(Despesa.data >= de)
    if ate:
        q = q.filter(Despesa.data <= ate)
    if tipo:
        q = q.filter(Despesa.tipo == tipo)
    return q.order_by(Despesa.data.desc(), Despesa.id.desc()).limit(1000).all()


@router.post("/despesas", response_model=DespesaOut, status_code=201)
def criar_despesa(data: DespesaIn, c: Ctx = Depends(ctx)):
    dados = data.model_dump()
    rep = c.representante(dados.pop("representante_id"))
    if dados.get("rota_id"):
        r = c.db.get(Rota, dados["rota_id"])
        if r is None or r.representante_id != rep.id:
            raise HTTPException(400, "Rota não é deste representante")
    d = Despesa(representante_id=rep.id, **dados)
    c.db.add(d)
    c.db.commit()
    c.db.refresh(d)
    return d


@router.delete("/despesas/{despesa_id:int}", status_code=204)
def excluir_despesa(despesa_id: int, c: Ctx = Depends(ctx)):
    d = c.db.get(Despesa, despesa_id)
    if d is None or (not c.gerir and d.representante_id != getattr(c.rep, "id", None)):
        raise HTTPException(404, "Despesa não encontrada")
    c.db.delete(d)
    c.db.commit()


# ── relatório ───────────────────────────────────────────────────────────

@router.get("/relatorio")
def relatorio(c: Ctx = Depends(ctx), de: date = Query(...), ate: date = Query(...),
              representante_id: Optional[int] = None):
    if c.gerir:
        reps = [c.representante(representante_id)] if representante_id else \
            c.db.query(Representante).order_by(Representante.nome).all()
    else:
        reps = [c.representante()]
    return service.relatorio(c.db, reps, de, ate)


@router.get("/resumo")
def resumo(c: Ctx = Depends(ctx)):
    """Cartões do painel: carteira, rotas de hoje e o mês corrente."""
    hoje = date.today()
    inicio = hoje.replace(day=1)
    clientes = _filtrar(c.db.query(Cliente.status, func.count(Cliente.id)), c, Cliente.representante_id, None)
    por_status = dict(clientes.group_by(Cliente.status).all())
    rotas_hoje = _filtrar(c.db.query(func.count(Rota.id)), c, Rota.representante_id, None).filter(Rota.data == hoje).scalar()
    vendas = _filtrar(c.db.query(func.coalesce(func.sum(Venda.valor), 0), func.coalesce(func.sum(Venda.comissao_valor), 0)),
                      c, Venda.representante_id, None).filter(Venda.data >= inicio).one()
    despesas = _filtrar(c.db.query(func.coalesce(func.sum(Despesa.valor), 0)), c, Despesa.representante_id, None).filter(
        Despesa.data >= inicio).scalar()
    return {"carteira": por_status, "rotas_hoje": rotas_hoje, "vendas_mes": str(Decimal(vendas[0] or 0)),
            "comissao_mes": str(Decimal(vendas[1] or 0)), "despesas_mes": str(Decimal(despesas or 0)),
            "base_receita": c.db.query(func.count(Estabelecimento.cnpj)).scalar()}
