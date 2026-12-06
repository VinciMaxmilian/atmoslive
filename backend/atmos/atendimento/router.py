"""Painel do Atendimento: conversas, respostas humanas, equipes, assistente,
base de conhecimento e pedidos."""
import io
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from atmos.atendimento import canais, conhecimento, motor
from atmos.atendimento import schemas as s
from atmos.atendimento.models import (
    ABERTA,
    ESCALADA,
    RESOLVIDA,
    BaseConhecimento,
    Conversa,
    Equipe,
    EquipeMembro,
    Mensagem,
    PedidoAtendimento,
    TrechoConhecimento,
)
from atmos.plataforma import service as plataforma
from atmos.plataforma.acesso import exige_permissao
from atmos.plataforma.deps import exige_ia
from atmos.plataforma.permissoes import (
    ATENDIMENTO_CONFIGURAR,
    ATENDIMENTO_LER,
    ATENDIMENTO_RESPONDER,
)
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.core.time import utcnow
from indoc.users.models import User

router = APIRouter(prefix="/atendimento", tags=["atendimento"])

ler = exige_permissao(ATENDIMENTO_LER)
responder = exige_permissao(ATENDIMENTO_RESPONDER)
configurar = exige_permissao(ATENDIMENTO_CONFIGURAR)


def _conversa(db: Session, conversa_id: int) -> Conversa:
    c = db.get(Conversa, conversa_id)
    if c is None:
        raise HTTPException(404, "Conversa não encontrada")
    return c


def _out(db: Session, c: Conversa) -> dict:
    ultima = db.query(Mensagem.conteudo).filter(Mensagem.conversa_id == c.id).order_by(
        Mensagem.id.desc()).limit(1).scalar()
    pessoa_nome = None
    if c.pessoa_id:
        from atmos.pessoas.models import Pessoa
        pessoa_nome = db.query(Pessoa.nome).filter(Pessoa.id == c.pessoa_id).scalar()
    return {col.name: getattr(c, col.name) for col in Conversa.__table__.columns} | {
        "ultima_mensagem": (ultima or "")[:200], "pessoa_nome": pessoa_nome}


# ── resumo ──────────────────────────────────────────────────────────────

@router.get("/resumo")
def resumo(db: Session = Depends(get_db), _=Depends(ler)):
    agora = utcnow()
    hoje = agora.replace(hour=0, minute=0, second=0, microsecond=0)
    por_status = dict(db.query(Conversa.status, func.count(Conversa.id)).group_by(Conversa.status).all())
    media = db.query(func.avg(Conversa.avaliacao)).filter(Conversa.avaliacao.isnot(None)).scalar()
    ult30 = db.query(Conversa).filter(Conversa.criado_em >= agora - timedelta(days=30))
    resolvidas_ia = ult30.filter(Conversa.status == RESOLVIDA, Conversa.motivo_escalada.is_(None)).count()
    total30 = ult30.count()
    return {
        "abertas": por_status.get(ABERTA, 0),
        "escaladas": por_status.get(ESCALADA, 0),
        "resolvidas": por_status.get(RESOLVIDA, 0),
        "hoje": db.query(Conversa).filter(Conversa.criado_em >= hoje).count(),
        "ultimos_30_dias": total30,
        "resolvidas_pela_ia_30d": resolvidas_ia,
        "taxa_resolucao_ia_30d": round(100 * resolvidas_ia / total30, 1) if total30 else 0,
        "avaliacao_media": round(float(media), 2) if media is not None else None,
        "pedidos_abertos": db.query(PedidoAtendimento).filter_by(status="aberto").count(),
        "canal": canais.modo(),
        "ia": plataforma.ia_ativa(db),
    }


# ── conversas ───────────────────────────────────────────────────────────

@router.get("/conversas", response_model=s.PaginaConversas)
def listar(db: Session = Depends(get_db), user: User = Depends(ler),
           status: Optional[str] = None, canal: Optional[str] = None,
           equipe_id: Optional[int] = None, pessoa_id: Optional[int] = None,
           minhas: bool = False, busca: Optional[str] = None,
           skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200)):
    q = db.query(Conversa)
    if status:
        q = q.filter(Conversa.status == status)
    if canal:
        q = q.filter(Conversa.canal == canal)
    if equipe_id:
        q = q.filter(Conversa.equipe_id == equipe_id)
    if pessoa_id:
        q = q.filter(Conversa.pessoa_id == pessoa_id)
    if minhas:
        equipes = db.query(EquipeMembro.equipe_id).filter(EquipeMembro.usuario_id == user.id)
        q = q.filter(or_(Conversa.atendente_id == user.id, Conversa.equipe_id.in_(equipes)))
    if busca:
        termo = f"%{busca.lower()}%"
        q = q.filter(or_(func.lower(Conversa.nome_contato).like(termo), Conversa.contato.like(termo)))
    total = q.count()
    itens = q.order_by(Conversa.atualizado_em.desc()).offset(skip).limit(limit).all()
    return {"total": total, "itens": [_out(db, c) for c in itens]}


@router.get("/conversas/{conversa_id:int}", response_model=s.ConversaDetalhe)
def detalhe(conversa_id: int, db: Session = Depends(get_db), _=Depends(ler)):
    c = _conversa(db, conversa_id)
    pedidos = db.query(PedidoAtendimento).filter_by(conversa_id=c.id).all()
    return _out(db, c) | {
        "mensagens": db.query(Mensagem).filter_by(conversa_id=c.id).order_by(Mensagem.id).all(),
        "pedidos": [s.PedidoOut.model_validate(p).model_dump() for p in pedidos],
    }


@router.post("/conversas/{conversa_id:int}/responder", response_model=s.MensagemOut, status_code=201)
def responder_conversa(conversa_id: int, data: s.RespostaIn, db: Session = Depends(get_db),
                       user: User = Depends(responder)):
    c = _conversa(db, conversa_id)
    if c.status == RESOLVIDA:
        raise HTTPException(409, "Conversa resolvida; reabra para responder")
    m = motor.responder_como_atendente(db, c, data.texto, user.id)
    canais.enviar_texto(c.contato, data.texto, c.canal)
    return m


def _mudar_status(db: Session, c: Conversa, status: str, user: User) -> dict:
    antes = c.status
    if status == RESOLVIDA:
        motor.encerrar(db, c, motor.configuracao(db))
        c.aguardando_avaliacao = False   # encerrada pelo humano: sem pedido de nota automático
    elif status == ABERTA:
        c.status, c.resolvido_em, c.aguardando_avaliacao = ABERTA, None, False
        c.equipe_id = c.atendente_id = None
        c.motivo_escalada = None
    else:
        motor.escalar(db, c, "manual")
    db.commit()
    registrar(db, Action.TRANSICAO, user=user, entity_type="conversa", entity_id=c.id,
              before={"status": antes}, after={"status": c.status})
    return _out(db, c)


@router.post("/conversas/{conversa_id:int}/resolver", response_model=s.ConversaOut)
def resolver(conversa_id: int, db: Session = Depends(get_db), user: User = Depends(responder)):
    return _mudar_status(db, _conversa(db, conversa_id), RESOLVIDA, user)


@router.post("/conversas/{conversa_id:int}/escalar", response_model=s.ConversaOut)
def escalar(conversa_id: int, db: Session = Depends(get_db), user: User = Depends(responder)):
    return _mudar_status(db, _conversa(db, conversa_id), ESCALADA, user)


@router.post("/conversas/{conversa_id:int}/devolver-ia", response_model=s.ConversaOut)
def devolver_ia(conversa_id: int, db: Session = Depends(get_db), user: User = Depends(responder)):
    """Reabre a conversa nas mãos do assistente."""
    return _mudar_status(db, _conversa(db, conversa_id), ABERTA, user)


@router.put("/conversas/{conversa_id:int}/atribuir", response_model=s.ConversaOut)
def atribuir(conversa_id: int, data: s.AtribuirIn, db: Session = Depends(get_db),
             user: User = Depends(responder)):
    c = _conversa(db, conversa_id)
    if data.equipe_id is not None and db.get(Equipe, data.equipe_id) is None:
        raise HTTPException(400, "Equipe não existe")
    if data.atendente_id is not None and db.get(User, data.atendente_id) is None:
        raise HTTPException(400, "Atendente não existe")
    c.equipe_id, c.atendente_id = data.equipe_id, data.atendente_id
    if c.status == ABERTA and (data.equipe_id or data.atendente_id):
        motor.escalar(db, c, "atribuida")
    db.commit()
    return _out(db, c)


@router.put("/conversas/{conversa_id:int}/pessoa", response_model=s.ConversaOut)
def vincular_pessoa(conversa_id: int, data: s.VincularPessoaIn, db: Session = Depends(get_db),
                    _=Depends(responder)):
    """Liga a conversa a uma pessoa do cadastro (integração atendimento_pessoas)."""

    if not plataforma.integracao_ativa(db, "atendimento_pessoas"):
        raise HTTPException(402, "Integração indisponível nesta instalação: atendimento_pessoas")
    c = _conversa(db, conversa_id)
    if data.pessoa_id is not None:
        from atmos.pessoas.service import obter_pessoa
        obter_pessoa(db, data.pessoa_id)
    c.pessoa_id = data.pessoa_id
    db.query(PedidoAtendimento).filter_by(conversa_id=c.id).update({"pessoa_id": data.pessoa_id})
    db.commit()
    return _out(db, c)


@router.post("/testar", dependencies=[Depends(exige_ia())])
def testar(data: s.TesteIn, db: Session = Depends(get_db), user: User = Depends(configurar)):
    """Conversa com o assistente pelo painel (canal interno), para testar o prompt."""
    r = motor.receber(db, contato=f"interno:{user.id}:{data.contato}", texto=data.texto,
                      canal="interno", nome=user.username)
    return {"conversa_id": r.conversa.id if r.conversa else None, "respostas": r.respostas,
            "acao": r.acao}


# ── pedidos ─────────────────────────────────────────────────────────────

@router.get("/pedidos", response_model=list[s.PedidoOut])
def listar_pedidos(db: Session = Depends(get_db), _=Depends(ler), status: Optional[str] = "aberto",
                   pessoa_id: Optional[int] = None):
    q = db.query(PedidoAtendimento)
    if status:
        q = q.filter(PedidoAtendimento.status == status)
    if pessoa_id:
        q = q.filter(PedidoAtendimento.pessoa_id == pessoa_id)
    return q.order_by(PedidoAtendimento.id.desc()).limit(500).all()


@router.put("/pedidos/{pedido_id:int}", response_model=s.PedidoOut)
def atualizar_pedido(pedido_id: int, data: s.PedidoUpdate, db: Session = Depends(get_db),
                     _=Depends(responder)):
    p = db.get(PedidoAtendimento, pedido_id)
    if p is None:
        raise HTTPException(404, "Pedido não encontrado")
    p.status = data.status
    p.concluido_em = utcnow() if data.status != "aberto" else None
    db.commit()
    db.refresh(p)
    return p


# ── configuração do assistente ──────────────────────────────────────────

@router.get("/config", response_model=s.ConfigOut)
def ver_config(db: Session = Depends(get_db), _=Depends(configurar)):
    return motor.configuracao(db)


@router.put("/config", response_model=s.ConfigOut)
def gravar_config(data: s.ConfigIn, db: Session = Depends(get_db), user: User = Depends(configurar)):
    cfg = motor.configuracao(db)
    dados = data.model_dump(exclude_unset=True)
    if dados.get("usuario_documentos_id") is not None and db.get(User, dados["usuario_documentos_id"]) is None:
        raise HTTPException(400, "Usuário de serviço não existe")
    for k, v in dados.items():
        setattr(cfg, k, v)
    db.commit()
    registrar(db, Action.CONFIGURACAO, user=user, entity_type="atendimento_config",
              metadata={k: v for k, v in dados.items() if k != "prompt_sistema"})
    return cfg


@router.get("/canal")
def canal(_=Depends(configurar)):
    return {"modo": canais.modo()}


@router.post("/canal/evolution/instancia")
def evolution_criar(_=Depends(configurar)):
    import config as cfg_app
    try:
        return canais.evolution("POST", "/instance/create", {
            "instanceName": cfg_app.EVOLUTION_INSTANCE, "qrcode": True, "integration": "WHATSAPP-BAILEYS"})
    except Exception as e:
        raise HTTPException(502, f"Evolution: {e}") from None


@router.get("/canal/evolution/qr")
def evolution_qr(_=Depends(configurar)):
    import config as cfg_app
    try:
        return canais.evolution("GET", f"/instance/connect/{cfg_app.EVOLUTION_INSTANCE}")
    except Exception as e:
        raise HTTPException(502, f"Evolution: {e}") from None


@router.get("/canal/evolution/status")
def evolution_status(_=Depends(configurar)):
    import config as cfg_app
    try:
        return canais.evolution("GET", f"/instance/connectionState/{cfg_app.EVOLUTION_INSTANCE}")
    except Exception as e:
        raise HTTPException(502, f"Evolution: {e}") from None


# ── equipes ─────────────────────────────────────────────────────────────

def _equipe_out(db: Session, e: Equipe) -> dict:
    membros = [u for (u,) in db.query(EquipeMembro.usuario_id).filter_by(equipe_id=e.id).all()]
    return {"id": e.id, "nome": e.nome, "descricao_para_ia": e.descricao_para_ia,
            "ativo": e.ativo, "membros": membros}


def _gravar_equipe(db: Session, e: Equipe, data: s.EquipeIn) -> dict:
    e.nome, e.descricao_para_ia, e.ativo = data.nome, data.descricao_para_ia, data.ativo
    for uid in data.membros:
        if db.get(User, uid) is None:
            raise HTTPException(400, f"Usuário {uid} não existe")
    db.flush()
    db.query(EquipeMembro).filter_by(equipe_id=e.id).delete()
    for uid in set(data.membros):
        db.add(EquipeMembro(equipe_id=e.id, usuario_id=uid))
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(409, "Já existe equipe com este nome") from None
    return _equipe_out(db, e)


@router.get("/equipes", response_model=list[s.EquipeOut])
def listar_equipes(db: Session = Depends(get_db), _=Depends(ler)):
    return [_equipe_out(db, e) for e in db.query(Equipe).order_by(Equipe.nome).all()]


@router.post("/equipes", response_model=s.EquipeOut, status_code=201)
def criar_equipe(data: s.EquipeIn, db: Session = Depends(get_db), _=Depends(configurar)):
    if db.query(Equipe).filter_by(nome=data.nome).first():
        raise HTTPException(409, "Já existe equipe com este nome")
    e = Equipe(nome=data.nome)
    db.add(e)
    db.flush()
    return _gravar_equipe(db, e, data)


@router.put("/equipes/{equipe_id:int}", response_model=s.EquipeOut)
def atualizar_equipe(equipe_id: int, data: s.EquipeIn, db: Session = Depends(get_db),
                     _=Depends(configurar)):
    e = db.get(Equipe, equipe_id)
    if e is None:
        raise HTTPException(404, "Equipe não encontrada")
    return _gravar_equipe(db, e, data)


# ── base de conhecimento ────────────────────────────────────────────────

def _conhecimento_out(db: Session, b: BaseConhecimento) -> dict:
    n = db.query(func.count(TrechoConhecimento.id)).filter_by(base_id=b.id).scalar()
    return {"id": b.id, "titulo": b.titulo, "status": b.status, "erro": b.erro,
            "criado_em": b.criado_em, "trechos": n}


def _indexar_async(base_id: int) -> None:
    from atmos import tarefas
    tarefas.indexar_conhecimento.delay(base_id)


@router.get("/conhecimento",
             dependencies=[Depends(exige_ia())], response_model=list[s.ConhecimentoOut])
def listar_conhecimento(db: Session = Depends(get_db), _=Depends(ler)):
    return [_conhecimento_out(db, b) for b in db.query(BaseConhecimento).order_by(BaseConhecimento.id.desc()).all()]


@router.get("/conhecimento/{base_id:int}", dependencies=[Depends(exige_ia())])
def ver_conhecimento(base_id: int, db: Session = Depends(get_db), _=Depends(ler)):
    b = db.get(BaseConhecimento, base_id)
    if b is None:
        raise HTTPException(404, "Texto não encontrado")
    return _conhecimento_out(db, b) | {"texto": b.texto}


@router.post("/conhecimento",
             dependencies=[Depends(exige_ia())], response_model=s.ConhecimentoOut, status_code=201)
def criar_conhecimento(data: s.ConhecimentoIn, db: Session = Depends(get_db), _=Depends(configurar)):
    b = conhecimento.criar(db, data.titulo, data.texto)
    _indexar_async(b.id)
    db.refresh(b)
    return _conhecimento_out(db, b)


@router.post("/conhecimento/upload",
             dependencies=[Depends(exige_ia())], response_model=s.ConhecimentoOut, status_code=201)
def enviar_conhecimento(arquivo: UploadFile = File(...), titulo: Optional[str] = Form(None),
                        db: Session = Depends(get_db), _=Depends(configurar)):
    import config as cfg_app

    nome = arquivo.filename or "arquivo"
    dados = arquivo.file.read(cfg_app.MAX_UPLOAD_BYTES + 1)
    if len(dados) > cfg_app.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Arquivo acima do limite de upload")
    if nome.lower().endswith(".pdf"):
        from pypdf import PdfReader
        try:
            texto = "\f".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(dados)).pages)
        except Exception:
            raise HTTPException(400, "PDF ilegível") from None
    elif nome.lower().endswith((".txt", ".md", ".csv")):
        texto = dados.decode("utf-8", errors="replace")
    else:
        raise HTTPException(415, "Envie PDF, TXT, MD ou CSV")
    if not texto.strip():
        raise HTTPException(400, "Nenhum texto extraído (PDF escaneado? use o módulo Documentos, que faz OCR)")
    b = conhecimento.criar(db, titulo or nome, texto)
    _indexar_async(b.id)
    db.refresh(b)
    return _conhecimento_out(db, b)


@router.post("/conhecimento/{base_id:int}/reindexar",
             dependencies=[Depends(exige_ia())], response_model=s.ConhecimentoOut)
def reindexar(base_id: int, db: Session = Depends(get_db), _=Depends(configurar)):
    b = db.get(BaseConhecimento, base_id)
    if b is None:
        raise HTTPException(404, "Texto não encontrado")
    b.status, b.erro = "pendente", None
    db.commit()
    _indexar_async(b.id)
    db.refresh(b)
    return _conhecimento_out(db, b)


@router.delete("/conhecimento/{base_id:int}", dependencies=[Depends(exige_ia())], status_code=204)
def excluir_conhecimento(base_id: int, db: Session = Depends(get_db), _=Depends(configurar)):
    b = db.get(BaseConhecimento, base_id)
    if b is None:
        raise HTTPException(404, "Texto não encontrado")
    db.query(TrechoConhecimento).filter_by(base_id=b.id).delete()
    db.delete(b)
    db.commit()
