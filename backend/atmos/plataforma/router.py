"""API da plataforma: o que a interface precisa para montar o painel único
(módulos, plano, rótulos, permissões) e a administração da instalação."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from atmos.plataforma import licenca as lic
from atmos.plataforma import rotulos as rot
from atmos.plataforma import service
from atmos.plataforma.acesso import codigos_do_usuario, eh_admin, exige_permissao
from atmos.plataforma.catalogo import MODULOS, ORDEM_MODULOS, PLANOS
from atmos.plataforma.models import DescontoPlano, PrecoModulo
from atmos.plataforma.permissoes import PERMISSOES_MODULOS, PLATAFORMA_ADMIN
from atmos.plataforma.schemas import (
    DescontoIn,
    LicencaIn,
    ModuloUpdate,
    OrganizacaoUpdate,
    PrecoIn,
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
            "email_contato": org.email_contato, "telefone": org.telefone,
            "integracoes_liberadas": org.integracoes_liberadas}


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
        "plano": {"chave": plano.chave, "nome": plano.nome} if plano else None,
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


@router.put("/modulos/{chave}")
def definir_modulo(chave: str, data: ModuloUpdate, db: Session = Depends(get_db),
                   user: User = Depends(admin)):
    try:
        service.definir_modulo(db, chave, data.ativo, user.id)
    except service.OperacaoInvalida as e:
        raise HTTPException(400, str(e)) from None
    registrar(db, Action.CONFIGURACAO, user=user, entity_type="modulo",
              metadata={"modulo": chave, "ativo": data.ativo})
    return {"modulos": service.modulos_ativos(db),
            "plano": getattr(service.plano_atual(db), "chave", None)}


@router.get("/planos")
def planos(db: Session = Depends(get_db), _=Depends(get_current_user)):
    descontos = {d.plano: str(d.percentual) for d in db.query(DescontoPlano).all()}
    return [{"chave": p.chave, "nome": p.nome, "modulos": p.modulos,
             "desconto_percentual": descontos.get(p.chave, str(p.desconto_padrao)),
             "integracoes": p.integracoes} for p in PLANOS.values()]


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


@router.put("/precos/{modulo}")
def definir_preco(modulo: str, data: PrecoIn, db: Session = Depends(get_db),
                  user: User = Depends(admin)):
    if modulo not in MODULOS:
        raise HTTPException(404, "Módulo desconhecido")
    if not lic.modo_livre():
        raise HTTPException(400, "Preços de instalação licenciada são do fornecedor")
    p = db.get(PrecoModulo, modulo) or PrecoModulo(modulo=modulo)
    p.valor_base, p.valor_unidade, p.franquia = data.valor_base, data.valor_unidade, data.franquia
    db.add(p)
    db.commit()
    registrar(db, Action.CONFIGURACAO, user=user, entity_type="preco",
              metadata={"modulo": modulo, **data.model_dump(mode="json")})
    return {"modulo": modulo, **data.model_dump(mode="json")}


@router.put("/descontos/{plano}")
def definir_desconto(plano: str, data: DescontoIn, db: Session = Depends(get_db),
                     user: User = Depends(admin)):
    if plano not in PLANOS:
        raise HTTPException(404, "Plano desconhecido")
    if not lic.modo_livre():
        raise HTTPException(400, "Descontos de instalação licenciada são do fornecedor")
    d = db.get(DescontoPlano, plano) or DescontoPlano(plano=plano)
    d.percentual = data.percentual
    db.add(d)
    db.commit()
    registrar(db, Action.CONFIGURACAO, user=user, entity_type="desconto",
              metadata={"plano": plano, "percentual": str(data.percentual)})
    return {"plano": plano, "percentual": str(data.percentual)}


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
