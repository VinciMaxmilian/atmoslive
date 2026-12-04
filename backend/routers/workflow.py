from types import SimpleNamespace
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

import models
import schemas
from auth import get_current_user
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.permissions.constants import Permission
from indoc.permissions.deps import exige
from indoc.rules import engine as regras
from indoc.workflow import grafo
from indoc.workflow.calendario import Calendario
from indoc.workflow.escalonamento import DESTINOS_COM_ALVO, DestinoEscalonamento
from indoc.workflow.tipos import MODOS_RESPONSAVEL, TIPOS_ACAO, TIPOS_NO

router = APIRouter(prefix="/workflow", tags=["workflow"])


def _transicao_out(t: models.ConfigTransicao) -> dict:
    return {
        "id": t.id,
        "atividade_origem_id": t.atividade_origem_id,
        "atividade_origem_nome": t.atividade_origem.nome,
        "acao": t.acao,
        "atividade_destino_id": t.atividade_destino_id,
        "atividade_destino_nome": t.atividade_destino.nome,
        "gera_nova_revisao": t.gera_nova_revisao,
        "nome": t.nome,
        "prioridade": t.prioridade,
        "condicao_json": t.condicao_json,
        "acoes_json": t.acoes_json,
        "condicao_descrita": regras.descrever(t.condicao_json),
    }


def _validar_no(db: Session, data) -> None:
    """Confere tipo, modo de responsável e referências de um nó (FASES 9/11/12)."""
    tipo = getattr(data, "tipo", None)
    if tipo is not None and tipo not in TIPOS_NO:
        raise HTTPException(400, f"Tipo inválido. Use um de {list(TIPOS_NO)}")

    modo = getattr(data, "modo_responsavel", None)
    if modo is not None and modo not in MODOS_RESPONSAVEL:
        raise HTTPException(
            400, f"Modo de responsável inválido. Use um de {list(MODOS_RESPONSAVEL)}"
        )

    # Um modo que aponta para usuário/grupo/perfil sem informar qual nunca
    # casaria com ninguém — falha silenciosa que trancaria o documento.
    if modo == "usuario" and getattr(data, "responsavel_id", None) is None:
        raise HTTPException(400, "modo 'usuario' exige responsavel_id")
    if modo == "grupo" and getattr(data, "grupo_id", None) is None:
        raise HTTPException(400, "modo 'grupo' exige grupo_id")
    if modo == "perfil" and getattr(data, "perfil_id", None) is None:
        raise HTTPException(400, "modo 'perfil' exige perfil_id")

    cal_id = getattr(data, "calendario_id", None)
    if cal_id is not None and not db.query(Calendario).filter(
        Calendario.id == cal_id
    ).first():
        raise HTTPException(400, "Calendário não encontrado")


def _validar_transicao(data) -> None:
    """Condição e ações são recusadas na GRAVAÇÃO, não na movimentação."""
    try:
        regras.validar(data.condicao_json)
    except regras.RegraInvalida as e:
        raise HTTPException(400, f"Condição inválida: {e}") from None

    for acao in (data.acoes_json or []):
        if not isinstance(acao, dict) or acao.get("tipo") not in TIPOS_ACAO:
            raise HTTPException(
                400,
                f"Ação inválida: {acao!r}. Use 'tipo' com um de {list(TIPOS_ACAO)}",
            )


def _atividade_ou_400(db: Session, ativ_id: int, rotulo: str) -> models.Atividade:
    ativ = db.query(models.Atividade).filter(models.Atividade.id == ativ_id).first()
    if not ativ:
        raise HTTPException(400, f"Atividade {rotulo} não encontrada")
    return ativ


# ────────────────────────── fluxos ──────────────────────────

@router.get("/fluxos", response_model=list[schemas.FluxoOut])
def listar_fluxos(db: Session = Depends(get_db), _=Depends(get_current_user)):
    return db.query(models.Fluxo).options(
        joinedload(models.Fluxo.atividades)
    ).order_by(models.Fluxo.numero).all()


@router.post("/fluxos", response_model=schemas.FluxoOut, status_code=201)
def criar_fluxo(data: schemas.FluxoCreate, db: Session = Depends(get_db), _=Depends(exige(Permission.MANAGE_WORKFLOW))):
    max_num = db.query(func.max(models.Fluxo.numero)).scalar()
    proximo = 0 if max_num is None else max_num + 1
    obj = models.Fluxo(numero=proximo, nome=data.nome, descricao=data.descricao)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj


@router.delete("/fluxos/{id}", response_model=schemas.OkOut)
def deletar_fluxo(id: int, db: Session = Depends(get_db), _=Depends(exige(Permission.MANAGE_WORKFLOW))):
    obj = db.query(models.Fluxo).filter(models.Fluxo.id == id).first()
    if not obj:
        raise HTTPException(404, "Não encontrado")
    ativ_ids = [a.id for a in obj.atividades]
    if ativ_ids and db.query(models.Documento).filter(
        models.Documento.atividade_atual_id.in_(ativ_ids)
    ).first():
        raise HTTPException(400, "Há documentos em atividades deste fluxo")
    db.delete(obj)
    db.commit()
    return {"ok": True}


# ────────────────────────── editor visual (FASE 10) ──────────────────────────

def _fluxo_ou_404(db: Session, fluxo_id: int) -> models.Fluxo:
    fluxo = db.query(models.Fluxo).filter(models.Fluxo.id == fluxo_id).first()
    if not fluxo:
        raise HTTPException(404, "Fluxo não encontrado")
    return fluxo


@router.get("/fluxos/{id}/grafo", response_model=schemas.GrafoFluxoOut)
def grafo_do_fluxo(id: int, db: Session = Depends(get_db), _=Depends(get_current_user)):
    """Nós, transições e o diagnóstico estrutural do fluxo, numa chamada.

    O diagnóstico é calculado aqui, não no navegador: é a mesma checagem para
    a tela, para um script e para quem chamar a API direto.
    """
    fluxo = _fluxo_ou_404(db, id)
    nos = db.query(models.Atividade).filter(
        models.Atividade.fluxo_id == fluxo.id
    ).order_by(models.Atividade.ordem, models.Atividade.id).all()
    ids = [a.id for a in nos]

    todas = db.query(models.ConfigTransicao).options(
        joinedload(models.ConfigTransicao.atividade_origem),
        joinedload(models.ConfigTransicao.atividade_destino),
    ).filter(
        models.ConfigTransicao.atividade_origem_id.in_(ids)
        | models.ConfigTransicao.atividade_destino_id.in_(ids)
    ).all() if ids else []
    saindo = [t for t in todas if t.atividade_origem_id in ids]
    chegando = [t for t in todas if t.atividade_origem_id not in ids]

    return {
        "fluxo": fluxo,
        "nos": nos,
        "transicoes": [_transicao_out(t) for t in saindo],
        # Entradas vindas de outros fluxos: aparecem no editor como origem externa.
        "entradas_externas": [_transicao_out(t) for t in chegando],
        "problemas": grafo.como_dict(grafo.analisar(nos, saindo, chegando)),
    }


@router.put("/fluxos/{id}/layout", response_model=schemas.OkOut)
def salvar_layout(id: int, data: schemas.LayoutUpdate, db: Session = Depends(get_db),
                  _=Depends(exige(Permission.MANAGE_WORKFLOW))):
    """Grava a posição dos nós de uma vez — é o que o arrasto produz.

    Não é auditado: posição é apresentação, o motor não a lê. Auditar cada
    arrasto encheria a trilha de ruído e esconderia as mudanças que importam.
    """
    fluxo = _fluxo_ou_404(db, id)
    nos = {a.id: a for a in fluxo.atividades}
    estranhos = [p.id for p in data.posicoes if p.id not in nos]
    if estranhos:
        raise HTTPException(400, f"Nós que não pertencem a este fluxo: {estranhos}")
    for p in data.posicoes:
        nos[p.id].pos_x, nos[p.id].pos_y = p.x, p.y
    db.commit()
    return {"ok": True}


# ────────────────────────── atividades ──────────────────────────

@router.get("/atividades", response_model=list[schemas.AtividadeOut])
def listar_atividades(fluxo_id: Optional[int] = None, db: Session = Depends(get_db),
                      _=Depends(get_current_user)):
    q = db.query(models.Atividade)
    if fluxo_id:
        q = q.filter(models.Atividade.fluxo_id == fluxo_id)
    return q.order_by(models.Atividade.ordem, models.Atividade.id).all()


@router.post("/atividades", response_model=schemas.AtividadeOut, status_code=201)
def criar_atividade(data: schemas.AtividadeCreate, db: Session = Depends(get_db),
                    _=Depends(exige(Permission.MANAGE_WORKFLOW))):
    if not db.query(models.Fluxo).filter(models.Fluxo.id == data.fluxo_id).first():
        raise HTTPException(400, "Fluxo não encontrado")
    _validar_no(db, data)
    obj = models.Atividade(
        nome=data.nome, fluxo_id=data.fluxo_id,
        ordem=data.ordem, role_requerido=data.role_requerido,
        tipo=data.tipo, descricao=data.descricao,
        modo_responsavel=data.modo_responsavel,
        responsavel_id=data.responsavel_id,
        grupo_id=data.grupo_id, perfil_id=data.perfil_id,
        prazo_horas=data.prazo_horas,
        aviso_antecedencia_horas=data.aviso_antecedencia_horas,
        calendario_id=data.calendario_id,
        pos_x=data.pos_x, pos_y=data.pos_y,
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj


@router.put("/atividades/{id}", response_model=schemas.AtividadeOut)
def atualizar_atividade(id: int, data: schemas.AtividadeUpdate,
                        db: Session = Depends(get_db),
                        _=Depends(exige(Permission.MANAGE_WORKFLOW))):
    """Atualização parcial do nó — é por aqui que se define prazo e SLA.

    O schema `AtividadeUpdate` existia desde a FASE 9 sem endpoint que o
    usasse: dava para criar um nó com prazo, mas não para ajustar o prazo de um
    nó existente sem apagá-lo, o que levaria junto as transições.
    """
    obj = db.query(models.Atividade).filter(models.Atividade.id == id).first()
    if not obj:
        raise HTTPException(404, "Não encontrado")

    mudancas = data.model_dump(exclude_unset=True)
    # Valida o RESULTADO da mesclagem, não só o que veio: mudar
    # `modo_responsavel` para 'grupo' sem mandar `grupo_id` passaria na
    # checagem do payload e trancaria o documento num nó sem dono.
    resultante = SimpleNamespace(**{
        campo: mudancas.get(campo, getattr(obj, campo))
        for campo in (
            "tipo", "modo_responsavel", "responsavel_id", "grupo_id",
            "perfil_id", "calendario_id",
        )
    })
    _validar_no(db, resultante)

    for campo, valor in mudancas.items():
        setattr(obj, campo, valor)
    db.commit()
    db.refresh(obj)
    return obj


@router.delete("/atividades/{id}", response_model=schemas.OkOut)
def deletar_atividade(id: int, db: Session = Depends(get_db), _=Depends(exige(Permission.MANAGE_WORKFLOW))):
    obj = db.query(models.Atividade).filter(models.Atividade.id == id).first()
    if not obj:
        raise HTTPException(404, "Não encontrado")
    if db.query(models.Documento).filter(models.Documento.atividade_atual_id == id).first():
        raise HTTPException(400, "Há documentos nesta atividade")
    # Transições que apontam para cá não são removidas em cascata (só as de origem).
    db.query(models.ConfigTransicao).filter(
        models.ConfigTransicao.atividade_destino_id == id
    ).delete(synchronize_session=False)
    db.delete(obj)
    db.commit()
    return {"ok": True}


# ────────────────────────── transições ──────────────────────────

@router.get("/transicoes", response_model=list[schemas.TransicaoOut])
def listar_transicoes(db: Session = Depends(get_db), _=Depends(get_current_user)):
    transicoes = db.query(models.ConfigTransicao).options(
        joinedload(models.ConfigTransicao.atividade_origem),
        joinedload(models.ConfigTransicao.atividade_destino),
    ).all()
    return [_transicao_out(t) for t in transicoes]


@router.post("/transicoes", response_model=schemas.TransicaoOut)
def criar_transicao(data: schemas.ConfigTransicaoCreate, db: Session = Depends(get_db),
                    _=Depends(exige(Permission.MANAGE_WORKFLOW))):
    _atividade_ou_400(db, data.atividade_origem_id, "de origem")
    _atividade_ou_400(db, data.atividade_destino_id, "de destino")
    _validar_transicao(data)

    # O upsert agora é por (origem, ação, PRIORIDADE): a mesma ação pode ter
    # vários destinos, desambiguados por condição (FASE 9).
    obj = db.query(models.ConfigTransicao).filter(
        models.ConfigTransicao.atividade_origem_id == data.atividade_origem_id,
        models.ConfigTransicao.acao == data.acao,
        models.ConfigTransicao.prioridade == data.prioridade,
    ).first()
    if obj:
        obj.atividade_destino_id = data.atividade_destino_id
        obj.gera_nova_revisao = data.gera_nova_revisao
        obj.nome = data.nome
        obj.condicao_json = data.condicao_json
        obj.acoes_json = data.acoes_json
    else:
        obj = models.ConfigTransicao(**data.model_dump())
        db.add(obj)
    db.commit()
    db.refresh(obj)
    return _transicao_out(obj)


@router.put("/transicoes/{id}", response_model=schemas.TransicaoOut)
def atualizar_transicao(id: int, data: schemas.ConfigTransicaoUpdate,
                        db: Session = Depends(get_db),
                        perms=Depends(exige(Permission.MANAGE_WORKFLOW))):
    """Edita a transição no lugar (FASE 10). Ver `ConfigTransicaoUpdate`."""
    obj = db.query(models.ConfigTransicao).options(
        joinedload(models.ConfigTransicao.atividade_origem),
        joinedload(models.ConfigTransicao.atividade_destino),
    ).filter(models.ConfigTransicao.id == id).first()
    if not obj:
        raise HTTPException(404, "Não encontrado")

    mudancas = data.model_dump(exclude_unset=True)
    for obrigatorio in ("acao", "atividade_destino_id", "prioridade", "gera_nova_revisao"):
        if obrigatorio in mudancas and mudancas[obrigatorio] is None:
            raise HTTPException(400, f"'{obrigatorio}' não pode ser nulo")
    if "atividade_destino_id" in mudancas:
        _atividade_ou_400(db, mudancas["atividade_destino_id"], "de destino")

    resultante = SimpleNamespace(
        condicao_json=mudancas.get("condicao_json", obj.condicao_json),
        acoes_json=mudancas.get("acoes_json", obj.acoes_json),
    )
    _validar_transicao(resultante)

    acao = mudancas.get("acao", obj.acao)
    prioridade = mudancas.get("prioridade", obj.prioridade)
    conflito = db.query(models.ConfigTransicao.id).filter(
        models.ConfigTransicao.atividade_origem_id == obj.atividade_origem_id,
        models.ConfigTransicao.acao == acao,
        models.ConfigTransicao.prioridade == prioridade,
        models.ConfigTransicao.id != obj.id,
    ).first()
    if conflito:
        raise HTTPException(
            409, f"Já existe transição '{acao}' com prioridade {prioridade} saindo deste nó"
        )

    antes = _transicao_out(obj)
    for campo, valor in mudancas.items():
        setattr(obj, campo, valor)
    db.commit()
    db.refresh(obj)
    depois = _transicao_out(obj)

    registrar(db, Action.ALTERACAO_WORKFLOW, user=perms.user,
              entity_type="transicao", entity_id=obj.id,
              before={k: antes[k] for k in mudancas}, after={k: depois[k] for k in mudancas})
    return depois


@router.delete("/transicoes/{id}", response_model=schemas.OkOut)
def deletar_transicao(id: int, db: Session = Depends(get_db), _=Depends(exige(Permission.MANAGE_WORKFLOW))):
    obj = db.query(models.ConfigTransicao).filter(models.ConfigTransicao.id == id).first()
    if not obj:
        raise HTTPException(404, "Não encontrado")
    db.delete(obj)
    db.commit()
    return {"ok": True}


# ────────────────────────── escalonamento de SLA (FASE 12) ──────────────────

def _escalonamento_out(e: models.EscalonamentoSLA) -> dict:
    return {
        "id": e.id,
        "atividade_id": e.atividade_id,
        "apos_horas": e.apos_horas,
        "destino": e.destino,
        "usuario_id": e.usuario_id,
        "grupo_id": e.grupo_id,
        "perfil_id": e.perfil_id,
        "ativo": e.ativo,
    }


@router.get("/atividades/{id}/escalonamentos",
            response_model=list[schemas.EscalonamentoOut])
def listar_escalonamentos(id: int, db: Session = Depends(get_db),
                          _=Depends(get_current_user)):
    """Degraus do escalonamento, do mais cedo para o mais tarde."""
    _atividade_ou_400(db, id, "")
    regras_sla = db.query(models.EscalonamentoSLA).filter(
        models.EscalonamentoSLA.atividade_id == id
    ).order_by(models.EscalonamentoSLA.apos_horas, models.EscalonamentoSLA.id).all()
    return [_escalonamento_out(e) for e in regras_sla]


@router.post("/atividades/{id}/escalonamentos",
             response_model=schemas.EscalonamentoOut, status_code=201)
def criar_escalonamento(id: int, data: schemas.EscalonamentoCreate,
                        db: Session = Depends(get_db),
                        _=Depends(exige(Permission.MANAGE_WORKFLOW))):
    """Cria ou atualiza o degrau daquele atraso.

    Upsert por (atividade, `apos_horas`): dois degraus no mesmo instante
    seriam dois avisos idênticos, então redefinir o degrau de 24h substitui
    o que estava lá em vez de esbarrar na UNIQUE.
    """
    atividade = _atividade_ou_400(db, id, "")
    if not atividade.prazo_horas:
        raise HTTPException(
            400, "A atividade não tem prazo configurado — não há atraso a escalonar"
        )
    _validar_destino(db, data)

    obj = db.query(models.EscalonamentoSLA).filter(
        models.EscalonamentoSLA.atividade_id == id,
        models.EscalonamentoSLA.apos_horas == data.apos_horas,
    ).first()
    if obj is None:
        obj = models.EscalonamentoSLA(atividade_id=id, apos_horas=data.apos_horas)
        db.add(obj)
    obj.destino = data.destino
    obj.usuario_id = data.usuario_id
    obj.grupo_id = data.grupo_id
    obj.perfil_id = data.perfil_id
    obj.ativo = data.ativo
    db.commit()
    db.refresh(obj)
    return _escalonamento_out(obj)


@router.delete("/escalonamentos/{id}", response_model=schemas.OkOut)
def deletar_escalonamento(id: int, db: Session = Depends(get_db),
                          _=Depends(exige(Permission.MANAGE_WORKFLOW))):
    obj = db.query(models.EscalonamentoSLA).filter(
        models.EscalonamentoSLA.id == id
    ).first()
    if not obj:
        raise HTTPException(404, "Não encontrado")
    db.delete(obj)
    db.commit()
    return {"ok": True}


def _validar_destino(db: Session, data) -> None:
    """Confere que o destino do degrau aponta para algo que existe."""
    if data.destino not in DESTINOS_COM_ALVO:
        return
    alvos = {
        DestinoEscalonamento.USUARIO.value: (models.User, data.usuario_id, "usuário"),
        DestinoEscalonamento.GRUPO.value: (models.Grupo, data.grupo_id, "grupo"),
        DestinoEscalonamento.PERFIL.value: (models.Perfil, data.perfil_id, "perfil"),
    }
    modelo, valor, rotulo = alvos[data.destino]
    if valor is None:
        raise HTTPException(400, f"destino '{data.destino}' exige o id do {rotulo}")
    if not db.query(modelo.id).filter(modelo.id == valor).first():
        raise HTTPException(400, f"{rotulo.capitalize()} não encontrado")
