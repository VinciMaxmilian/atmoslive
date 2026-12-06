"""API da plataforma: o que a interface precisa para montar o painel único
(módulos, plano, rótulos, permissões) e a administração da instalação."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from atmos.plataforma import licenca as lic
from atmos.plataforma import rotulos as rot
from atmos.plataforma import service
from atmos.plataforma.acesso import codigos_do_usuario, eh_admin, exige_permissao
from atmos.plataforma.catalogo import MODULOS, ORDEM_MODULOS, ORDEM_PLANOS, PLANOS
from atmos.plataforma.models import PrecoModulo, PrecoPlano
from atmos.plataforma.permissoes import PERMISSOES_MODULOS, PLATAFORMA_ADMIN
from atmos.plataforma.schemas import (
    LicencaIn,
    OrganizacaoUpdate,
    PlanoIn,
    PrecoModuloIn,
    PrecoPlanoIn,
    RotuloIn,
)
from auth import get_current_user
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.users.models import User

router = APIRouter(prefix="/plataforma", tags=["plataforma"])

admin = exige_permissao(PLATAFORMA_ADMIN)


def _org_dict(org) -> dict:
    return {"nome": org.nome, "documento": org.documento, "segmento": org.segmento,
            "email_contato": org.email_contato, "telefone": org.telefone}


def _plano_dict(p) -> dict | None:
    if p is None:
        return None
    return {"chave": p.chave, "nome": p.nome, "nivel": p.nivel, "modulos": list(p.modulos),
            "ia": p.ia, "descricao": p.descricao}


@router.get("")
def estado(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Tudo que a interface precisa no carregamento: um login, um painel."""
    org = service.organizacao(db)
    ativos = service.modulos_ativos(db)
    plano = service.plano_atual(db)
    return {
        "organizacao": _org_dict(org),
        "modo_livre": lic.modo_livre(),
        "modulos": [{"chave": m.chave, "nome": m.nome, "origem": m.origem,
                     "descricao": m.descricao, "ativo": m.chave in ativos}
                    for m in (MODULOS[c] for c in ORDEM_MODULOS)],
        "plano": _plano_dict(plano),
        "recursos": {"ia": service.ia_ativa(db)},
        "integracoes": service.integracoes(db),
        "rotulos": rot.efetivos(db, org.segmento),
        "usuario": {
            "id": user.id, "username": user.username, "admin": eh_admin(user),
            "permissoes": sorted(codigos_do_usuario(db, user)),
        },
    }


@router.put("/organizacao")
def atualizar_organizacao(data: OrganizacaoUpdate, db: Session = Depends(get_db),
                          user: User = Depends(admin)):
    org = service.organizacao(db)
    antes = _org_dict(org)
    for campo, valor in data.model_dump(exclude_unset=True).items():
        setattr(org, campo, valor)
    db.commit()
    registrar(db, Action.CONFIGURACAO, user=user, entity_type="organizacao", entity_id=1,
              before=antes, after=_org_dict(org))
    return _org_dict(org)


@router.get("/modulos")
def listar_modulos(db: Session = Depends(get_db), _=Depends(get_current_user)):
    ativos = service.modulos_ativos(db)
    return [{"chave": c, "nome": MODULOS[c].nome, "origem": MODULOS[c].origem,
             "descricao": MODULOS[c].descricao, "cobranca": MODULOS[c].metrica_nome,
             "ativo": c in ativos} for c in ORDEM_MODULOS]


@router.get("/planos")
def planos(db: Session = Depends(get_db), _=Depends(get_current_user)):
    precos = {p.plano: str(p.valor_mensal) for p in db.query(PrecoPlano).all()}
    atual = service.plano_atual(db)
    return [_plano_dict(PLANOS[c]) | {"valor_mensal": precos.get(c, "0.00"),
                                      "atual": bool(atual and atual.chave == c)}
            for c in ORDEM_PLANOS]


@router.put("/plano")
def definir_plano(data: PlanoIn, db: Session = Depends(get_db), user: User = Depends(admin)):
    antes = getattr(service.plano_atual(db), "chave", None)
    try:
        plano = service.definir_plano(db, data.plano, user.id)
    except service.OperacaoInvalida as e:
        raise HTTPException(400, str(e)) from None
    registrar(db, Action.CONFIGURACAO, user=user, entity_type="plano",
              before={"plano": antes}, after={"plano": plano.chave})
    return _plano_dict(plano) | {"modulos_ativos": service.modulos_ativos(db)}


@router.get("/licenca")
def ver_licenca(db: Session = Depends(get_db), _=Depends(admin)):
    atual = service.licenca_atual(db)
    org = service.organizacao(db)
    erro = None
    if not lic.modo_livre() and org.licenca_token and atual is None:
        try:
            lic.ler(org.licenca_token)
        except lic.LicencaInvalida as e:
            erro = str(e)
    return {"modo_livre": lic.modo_livre(), "licenca": atual.publica() if atual else None,
            "erro": erro}


@router.put("/licenca")
def instalar_licenca(data: LicencaIn, db: Session = Depends(get_db), user: User = Depends(admin)):
    try:
        dados = service.instalar_licenca(db, data.token)
    except (lic.LicencaInvalida, service.OperacaoInvalida) as e:
        raise HTTPException(400, str(e)) from None
    registrar(db, Action.CONFIGURACAO, user=user, entity_type="licenca", metadata=dados.publica())
    return dados.publica()


@router.get("/uso")
def uso(db: Session = Depends(get_db), _=Depends(admin)):
    return service.uso(db)


@router.get("/fatura")
def fatura(db: Session = Depends(get_db), _=Depends(admin)):
    return service.fatura_estimada(db)


def _so_modo_livre() -> None:
    if not lic.modo_livre():
        raise HTTPException(400, "Preços de instalação licenciada são do fornecedor")


@router.get("/precos")
def ver_precos(db: Session = Depends(get_db), _=Depends(admin)):
    return {
        "planos": {p.plano: str(p.valor_mensal) for p in db.query(PrecoPlano).all()},
        "modulos": {p.modulo: {"valor_unidade": str(p.valor_unidade), "franquia": p.franquia}
                    for p in db.query(PrecoModulo).all()},
    }


@router.put("/precos/planos/{plano}")
def definir_preco_plano(plano: str, data: PrecoPlanoIn, db: Session = Depends(get_db),
                        user: User = Depends(admin)):
    if plano not in PLANOS:
        raise HTTPException(404, "Plano desconhecido")
    _so_modo_livre()
    p = db.get(PrecoPlano, plano) or PrecoPlano(plano=plano)
    p.valor_mensal = data.valor_mensal
    db.add(p)
    db.commit()
    registrar(db, Action.CONFIGURACAO, user=user, entity_type="preco_plano",
              metadata={"plano": plano, "valor_mensal": str(data.valor_mensal)})
    return {"plano": plano, "valor_mensal": str(data.valor_mensal)}


@router.put("/precos/modulos/{modulo}")
def definir_preco_modulo(modulo: str, data: PrecoModuloIn, db: Session = Depends(get_db),
                         user: User = Depends(admin)):
    if modulo not in MODULOS:
        raise HTTPException(404, "Módulo desconhecido")
    _so_modo_livre()
    p = db.get(PrecoModulo, modulo) or PrecoModulo(modulo=modulo)
    p.valor_unidade, p.franquia = data.valor_unidade, data.franquia
    db.add(p)
    db.commit()
    registrar(db, Action.CONFIGURACAO, user=user, entity_type="preco_modulo",
              metadata={"modulo": modulo, **data.model_dump(mode="json")})
    return {"modulo": modulo, **data.model_dump(mode="json")}


@router.get("/rotulos")
def rotulos(db: Session = Depends(get_db), _=Depends(get_current_user)):
    return rot.efetivos(db, service.organizacao(db).segmento)


@router.put("/rotulos")
def gravar_rotulos(data: dict[str, RotuloIn], db: Session = Depends(get_db),
                   user: User = Depends(admin)):
    try:
        rot.gravar(db, {k: v.model_dump() for k, v in data.items()})
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    registrar(db, Action.CONFIGURACAO, user=user, entity_type="rotulos",
              metadata={k: v.model_dump() for k, v in data.items()})
    return rot.efetivos(db, service.organizacao(db).segmento)


@router.delete("/rotulos")
def restaurar_rotulos(db: Session = Depends(get_db), user: User = Depends(admin)):
    rot.restaurar(db)
    registrar(db, Action.CONFIGURACAO, user=user, entity_type="rotulos", metadata={"restaurado": True})
    return rot.efetivos(db, service.organizacao(db).segmento)


@router.get("/permissoes")
def permissoes(_=Depends(get_current_user)):
    """Códigos de permissão dos módulos Pessoas e Atendimento, para montar perfis."""
    return [{"codigo": c, "descricao": d} for c, d in PERMISSOES_MODULOS.items()]
