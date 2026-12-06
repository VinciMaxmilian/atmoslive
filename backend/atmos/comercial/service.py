"""Regras do módulo Comercial."""
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from atmos.comercial import geo
from atmos.comercial.models import (
    Cliente,
    Cnae,
    Despesa,
    Estabelecimento,
    Municipio,
    Representante,
    Rota,
    RotaParada,
    Venda,
)
from atmos.plataforma import service as plataforma
from indoc.core.time import utcnow


def endereco_cliente(c: Cliente) -> dict:
    return {"logradouro": c.logradouro, "numero": c.numero, "bairro": c.bairro,
            "cidade": c.cidade, "uf": c.uf, "cep": c.cep}


def geocodificar_cliente(db: Session, c: Cliente) -> bool:
    coord = geo.geocodificar(db, endereco_cliente(c))
    if coord:
        c.lat, c.lon = coord
        db.commit()
        return True
    return False


def municipio_nome(db: Session, codigo: str) -> Optional[str]:
    m = db.get(Municipio, codigo)
    return m.nome if m else None


def estabelecimento_out(e: Estabelecimento, municipios: dict, cnaes: dict, na_carteira: bool = False) -> dict:
    endereco = " ".join(x for x in (e.tipo_logradouro, e.logradouro) if x)
    return {
        "cnpj": e.cnpj, "matriz": e.matriz, "razao_social": e.razao_social, "nome_fantasia": e.nome_fantasia,
        "nome": e.nome_fantasia or e.razao_social or e.cnpj,
        "cnae": e.cnae_principal, "cnae_descricao": cnaes.get(e.cnae_principal),
        "endereco": endereco, "numero": e.numero, "complemento": e.complemento, "bairro": e.bairro,
        "cep": e.cep, "uf": e.uf, "municipio": municipios.get(e.municipio_codigo, e.municipio_codigo),
        "telefone1": e.telefone1, "telefone2": e.telefone2, "email": e.email,
        "data_inicio": e.data_inicio, "porte": e.porte, "na_carteira": na_carteira,
    }


def prospectar(db: Session, rep: Optional[Representante], *, uf: str, municipio: Optional[str] = None,
               cnaes: Optional[list[str]] = None, incluir_secundario: bool = False, bairro: Optional[str] = None,
               cep: Optional[str] = None, busca: Optional[str] = None, com_telefone: bool = False,
               ocultar_carteira: bool = False, skip: int = 0, limit: int = 50) -> dict:
    q = db.query(Estabelecimento).filter(Estabelecimento.uf == uf.upper(), Estabelecimento.situacao == "02")
    if municipio:
        q = q.filter(Estabelecimento.municipio_codigo == municipio)
    if cnaes:
        conds = [Estabelecimento.cnae_principal.in_(cnaes)]
        if incluir_secundario:
            conds += [Estabelecimento.cnaes_secundarios.like(f"%{c}%") for c in cnaes]
        q = q.filter(or_(*conds))
    if bairro:
        q = q.filter(func.lower(Estabelecimento.bairro).like(f"%{bairro.lower()}%"))
    if cep:
        q = q.filter(Estabelecimento.cep.like(f"{''.join(ch for ch in cep if ch.isdigit())}%"))
    if busca:
        t = f"%{busca.lower()}%"
        q = q.filter(or_(func.lower(Estabelecimento.nome_fantasia).like(t),
                         func.lower(Estabelecimento.razao_social).like(t)))
    if com_telefone:
        q = q.filter(Estabelecimento.telefone1.isnot(None))
    # LGPD: quem pediu para não ser contatado não volta na prospecção.
    bloqueados = db.query(Cliente.cnpj).filter(Cliente.nao_contatar.is_(True), Cliente.cnpj.isnot(None))
    q = q.filter(~Estabelecimento.cnpj.in_(bloqueados))
    carteira = set()
    if rep is not None:
        carteira = {c for (c,) in db.query(Cliente.cnpj).filter(
            Cliente.representante_id == rep.id, Cliente.cnpj.isnot(None)).all()}
        if ocultar_carteira and carteira:
            q = q.filter(~Estabelecimento.cnpj.in_(carteira))
    total = q.count()
    itens = q.order_by(Estabelecimento.bairro, Estabelecimento.logradouro).offset(skip).limit(limit).all()
    municipios = {m.codigo: m.nome for m in db.query(Municipio).filter(
        Municipio.codigo.in_({e.municipio_codigo for e in itens})).all()} if itens else {}
    cnaes_desc = {c.codigo: c.descricao for c in db.query(Cnae).filter(
        Cnae.codigo.in_({e.cnae_principal for e in itens})).all()} if itens else {}
    return {"total": total, "itens": [estabelecimento_out(e, municipios, cnaes_desc, e.cnpj in carteira) for e in itens]}


def adicionar_da_base(db: Session, rep: Representante, cnpjs: list[str]) -> dict:
    existentes = {c for (c,) in db.query(Cliente.cnpj).filter(Cliente.representante_id == rep.id,
                                                             Cliente.cnpj.in_(cnpjs)).all()}
    novos = 0
    for e in db.query(Estabelecimento).filter(Estabelecimento.cnpj.in_(cnpjs)).all():
        if e.cnpj in existentes:
            continue
        db.add(Cliente(
            representante_id=rep.id, cnpj=e.cnpj, nome=(e.nome_fantasia or e.razao_social or e.cnpj)[:200],
            cnae=e.cnae_principal, origem="receita", status="prospect",
            logradouro=" ".join(x for x in (e.tipo_logradouro, e.logradouro) if x)[:250] or None,
            numero=e.numero, bairro=e.bairro, cidade=municipio_nome(db, e.municipio_codigo), uf=e.uf, cep=e.cep,
            telefone=e.telefone1, email=e.email))
        novos += 1
    db.commit()
    return {"adicionados": novos, "ja_na_carteira": len(existentes)}


# ── rotas ───────────────────────────────────────────────────────────────

def montar_rota(db: Session, rota: Rota, clientes: list[Cliente]) -> dict:
    """Geocodifica o que falta, ordena as visitas e grava as paradas."""
    sem_local = []
    com_local = []
    for c in clientes:
        if c.lat is None and not geocodificar_cliente(db, c):
            sem_local.append({"id": c.id, "nome": c.nome})
            continue
        com_local.append(c)
    if not com_local:
        raise HTTPException(400, "Nenhum cliente da rota tem endereço localizável no mapa")
    if rota.origem_lat is None and rota.origem_endereco:
        coord = geo.geocodificar(db, {"logradouro": rota.origem_endereco})
        if coord:
            rota.origem_lat, rota.origem_lon = coord
    tem_origem = rota.origem_lat is not None
    pontos = ([(rota.origem_lat, rota.origem_lon)] if tem_origem else []) + [(c.lat, c.lon) for c in com_local]
    dist, metodo = geo.matriz_distancias(pontos)
    ordem = geo.otimizar(dist, volta=rota.voltar_origem and tem_origem)
    if tem_origem:
        sequencia = [i - 1 for i in ordem[1:]]
    else:
        sequencia = ordem
    db.query(RotaParada).filter_by(rota_id=rota.id).delete()
    total, anterior = 0.0, (0 if tem_origem else None)
    for pos, idx in enumerate(sequencia, start=1):
        ponto = idx + (1 if tem_origem else 0)
        trecho = dist[anterior][ponto] if anterior is not None else 0.0
        total += trecho
        db.add(RotaParada(rota_id=rota.id, cliente_id=com_local[idx].id, ordem=pos,
                          distancia_anterior_km=round(trecho, 2)))
        anterior = ponto
    if tem_origem and rota.voltar_origem and anterior is not None:
        total += dist[anterior][0]
    rota.distancia_km, rota.metodo_distancia = round(total, 2), metodo
    db.commit()
    return {"sem_localizacao": sem_local}


def link_navegacao(rota: Rota) -> Optional[str]:
    """Abre a rota no Google Maps (até 9 paradas intermediárias por link)."""
    pts = [f"{p.cliente.lat},{p.cliente.lon}" for p in rota.paradas
           if p.status == "pendente" and p.cliente.lat is not None]
    if not pts:
        return None
    origem = f"{rota.origem_lat},{rota.origem_lon}" if rota.origem_lat is not None else None
    destino = origem if (origem and rota.voltar_origem) else pts[-1]
    meio = pts if destino != pts[-1] else pts[:-1]
    url = f"https://www.google.com/maps/dir/?api=1&travelmode=driving&destination={destino}"
    if origem:
        url += f"&origin={origem}"
    if meio:
        url += "&waypoints=" + "%7C".join(meio[:9])
    return url


# ── vendas e relatório ──────────────────────────────────────────────────

def registrar_venda(db: Session, rep: Representante, dados: dict) -> Venda:
    pct = dados.pop("comissao_percentual", None)
    pct = Decimal(str(pct)) if pct is not None else Decimal(rep.percentual_comissao or 0)
    valor = Decimal(str(dados["valor"]))
    v = Venda(representante_id=rep.id, comissao_percentual=pct,
              comissao_valor=(valor * pct / 100).quantize(Decimal("0.01")), **dados)
    db.add(v)
    if v.cliente_id:
        c = db.get(Cliente, v.cliente_id)
        if c is None or c.representante_id != rep.id:
            raise HTTPException(400, "Cliente não é da carteira deste representante")
        if c.status in ("prospect", "contatado"):
            c.status = "cliente"
    db.commit()
    db.refresh(v)
    return v


def relatorio(db: Session, reps: list[Representante], de: date, ate: date) -> dict:
    linhas = []
    tot = {"visitas": 0, "vendas_qtd": 0, "vendas_valor": Decimal(0), "comissao": Decimal(0),
           "despesas": Decimal(0), "km": 0.0, "clientes_novos": 0}
    for r in reps:
        visitas = db.query(func.count(RotaParada.id)).join(Rota, Rota.id == RotaParada.rota_id).filter(
            Rota.representante_id == r.id, RotaParada.status == "visitado",
            func.date(RotaParada.visitado_em) >= de, func.date(RotaParada.visitado_em) <= ate).scalar() or 0
        tentativas = db.query(func.count(RotaParada.id)).join(Rota, Rota.id == RotaParada.rota_id).filter(
            Rota.representante_id == r.id, RotaParada.status.in_(["visitado", "nao_atendido"]),
            Rota.data >= de, Rota.data <= ate).scalar() or 0
        vq, vv, vc = db.query(func.count(Venda.id), func.coalesce(func.sum(Venda.valor), 0),
                              func.coalesce(func.sum(Venda.comissao_valor), 0)).filter(
            Venda.representante_id == r.id, Venda.data >= de, Venda.data <= ate).one()
        comissao_paga = db.query(func.coalesce(func.sum(Venda.comissao_valor), 0)).filter(
            Venda.representante_id == r.id, Venda.data >= de, Venda.data <= ate,
            Venda.comissao_status == "paga").scalar()
        por_tipo = dict(db.query(Despesa.tipo, func.sum(Despesa.valor)).filter(
            Despesa.representante_id == r.id, Despesa.data >= de, Despesa.data <= ate).group_by(Despesa.tipo).all())
        despesas = sum((Decimal(v or 0) for v in por_tipo.values()), Decimal(0))
        km = db.query(func.coalesce(func.sum(Rota.distancia_km), 0)).filter(
            Rota.representante_id == r.id, Rota.data >= de, Rota.data <= ate, Rota.status == "concluida").scalar() or 0
        novos = db.query(func.count(Cliente.id)).filter(
            Cliente.representante_id == r.id, func.date(Cliente.criado_em) >= de,
            func.date(Cliente.criado_em) <= ate).scalar() or 0
        vv, vc = Decimal(vv or 0), Decimal(vc or 0)
        linha = {
            "representante_id": r.id, "nome": r.nome, "visitas": visitas,
            "conversao_visitas": round(100 * visitas / tentativas, 1) if tentativas else None,
            "vendas_qtd": vq, "vendas_valor": str(vv), "ticket_medio": str((vv / vq).quantize(Decimal("0.01"))) if vq else None,
            "comissao": str(vc), "comissao_paga": str(Decimal(comissao_paga or 0)),
            "comissao_pendente": str(vc - Decimal(comissao_paga or 0)),
            "despesas": str(despesas), "despesas_por_tipo": {k: str(Decimal(v or 0)) for k, v in por_tipo.items()},
            "km_rodados": round(float(km), 1),
            "custo_km_estimado": str((Decimal(str(km)) * Decimal(r.custo_km or 0)).quantize(Decimal("0.01"))),
            "resultado": str(vc - despesas), "clientes_novos": novos,
            "meta": str(r.meta_mensal) if r.meta_mensal is not None else None,
        }
        linhas.append(linha)
        tot["visitas"] += visitas
        tot["vendas_qtd"] += vq
        tot["vendas_valor"] += vv
        tot["comissao"] += vc
        tot["despesas"] += despesas
        tot["km"] += float(km)
        tot["clientes_novos"] += novos
    return {"de": de, "ate": ate, "representantes": linhas, "totais": {
        **{k: (str(v) if isinstance(v, Decimal) else (round(v, 1) if isinstance(v, float) else v)) for k, v in tot.items()},
        "resultado": str(tot["comissao"] - tot["despesas"])}}


def garantir_limite_representantes(db: Session) -> None:
    try:
        plataforma.verificar_limite(db, "representantes")
    except plataforma.LimiteAtingido as e:
        raise HTTPException(402, str(e)) from None


def marcar_visita(db: Session, parada: RotaParada, status: str, observacao: Optional[str]) -> None:
    parada.status = status
    parada.observacao = observacao
    if status in ("visitado", "nao_atendido"):
        parada.visitado_em = utcnow()
        if status == "visitado":
            c = parada.cliente
            c.ultima_visita_em = parada.visitado_em
            if c.status == "prospect":
                c.status = "contatado"
    else:
        parada.visitado_em = None
    rota = parada.rota
    estados = {p.status for p in rota.paradas}
    rota.status = "concluida" if "pendente" not in estados else (
        "em_andamento" if estados - {"pendente"} else "planejada")
    db.commit()
