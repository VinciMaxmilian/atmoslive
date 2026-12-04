"""API de processos genéricos (FASE 49).

| operação | exige |
|---|---|
| definir processo | `manage_workflow` |
| iniciar | `create` no projeto do processo (ou global) |
| ver | ser o solicitante, ter tarefa nele (aberta ou passada), `read` no projeto, ou `manage_workflow` |
| agir na etapa | deter a atividade (mesmos modos de responsável dos documentos) |
| anexar / alterar campos | processo aberto e ser o solicitante ou o detentor da etapa |
| cancelar | o solicitante ou `manage_workflow` |
"""
import shutil
import uuid
from pathlib import PurePosixPath
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload

import config
from database import get_db
from indoc import antivirus, storage
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.collab import notificacoes
from indoc.collab.models import TipoNotificacao
from indoc.permissions.constants import Permission
from indoc.permissions.deps import exige, get_permissions
from indoc.permissions.service import PermissionService
from indoc.permissions.service import projeto as rec_projeto
from indoc.processes import service
from indoc.processes.models import (
    ProcessDefinition,
    ProcessInstance,
    ProcessoAnexo,
    StatusProcesso,
)
from indoc.workflow import motor
from utils import extension_allowed, safe_filename

router = APIRouter(prefix="/processos", tags=["processos"])
_admin = exige(Permission.MANAGE_WORKFLOW)


class DefinicaoIn(BaseModel):
    codigo: str = Field(min_length=2, max_length=20, pattern=r"^[A-Z][A-Z0-9]{1,19}$")
    nome: str = Field(min_length=2, max_length=200)
    descricao: Optional[str] = None
    fluxo_id: int
    campos: list[dict] = []
    projeto_id: Optional[int] = None
    ativo: bool = True


class IniciarIn(BaseModel):
    definicao_id: int
    titulo: str = Field(min_length=3, max_length=300)
    valores: dict[str, Any] = {}
    projeto_id: Optional[int] = None


class AcaoIn(BaseModel):
    acao: str
    observacao: Optional[str] = Field(default=None, max_length=4000)
    valores: dict[str, Any] = {}


class CancelarIn(BaseModel):
    motivo: str = Field(min_length=3, max_length=2000)


# ────────────────────────── apoio ──────────────────────────

def _def_out(d: ProcessDefinition) -> dict:
    return {"id": d.id, "codigo": d.codigo, "nome": d.nome, "descricao": d.descricao,
            "fluxo_id": d.fluxo_id, "fluxo": d.fluxo.nome if d.fluxo else None,
            "campos": d.campos_json or [], "projeto_id": d.projeto_id, "ativo": d.ativo}


def _processo(db: Session, proc_id: int) -> ProcessInstance:
    p = db.query(ProcessInstance).options(
        joinedload(ProcessInstance.definicao), joinedload(ProcessInstance.atividade_atual),
        joinedload(ProcessInstance.tarefas), joinedload(ProcessInstance.anexos),
    ).filter(ProcessInstance.id == proc_id).first()
    if p is None:
        raise HTTPException(404, "Processo não encontrado")
    return p


def _detem(db: Session, perms: PermissionService, p: ProcessInstance) -> bool:
    return p.status == StatusProcesso.ABERTO and p.atividade_atual is not None and \
        motor.detem_atividade(db, perms.user, p, p.atividade_atual)


def pode_ver(db: Session, perms: PermissionService, p: ProcessInstance) -> bool:
    if p.originador_id == perms.user.id or _detem(db, perms, p):
        return True
    if any(t.executada_por_id == perms.user.id for t in p.tarefas):
        return True
    if p.projeto_id and perms.pode(Permission.READ, rec_projeto(p.projeto_id)):
        return True
    return perms.pode(Permission.MANAGE_WORKFLOW)


def _exigir_ver(db, perms, p) -> None:
    if not pode_ver(db, perms, p):
        # 404 e não 403: não se confirma a existência de processo alheio.
        raise HTTPException(404, "Processo não encontrado")


def _out(db: Session, perms: PermissionService, p: ProcessInstance, detalhe: bool = False) -> dict:
    base = {
        "id": p.id, "numero": p.numero, "titulo": p.titulo, "status": p.status,
        "definicao_id": p.definicao_id, "definicao": p.definicao.nome if p.definicao else None,
        "atividade": p.atividade_atual.nome if p.atividade_atual else None,
        "originador_id": p.originador_id, "projeto_id": p.projeto_id,
        "criado_em": p.criado_em, "concluido_em": p.concluido_em,
        "minha_vez": _detem(db, perms, p),
    }
    if not detalhe:
        return base
    from indoc.users.models import User
    nomes = dict(db.query(User.id, User.username).all())
    aberta = service.tarefa_aberta(p)
    return {
        **base,
        "campos": p.definicao.campos_json if p.definicao else [],
        "valores": p.valores_json or {},
        "acoes": service.acoes_disponiveis(db, p, perms.user) if base["minha_vez"] else [],
        "vence_em": aberta.vence_em if aberta else None,
        "detentores": [nomes.get(u) for u in service.detentores(db, p)],
        "tarefas": [
            {"id": t.id, "atividade": t.atividade.nome if t.atividade else None,
             "aberta_em": t.aberta_em, "concluida_em": t.concluida_em, "acao": t.acao,
             "executada_por": nomes.get(t.executada_por_id), "observacao": t.observacao,
             "vence_em": t.vence_em}
            for t in p.tarefas
        ],
        "anexos": [{"id": a.id, "nome": a.nome, "tamanho_bytes": a.tamanho_bytes,
                    "enviado_por": nomes.get(a.enviado_por_id), "enviado_em": a.enviado_em}
                   for a in p.anexos],
        "motivo_cancelamento": p.motivo_cancelamento,
        "originador": nomes.get(p.originador_id),
    }


def _avisar_detentores(db: Session, p: ProcessInstance, origem_id: int) -> None:
    alvo = service.detentores(db, p)
    if alvo:
        notificacoes.notificar(
            db, alvo, TipoNotificacao.PROCESSO,
            titulo=f"{p.numero}: {p.atividade_atual.nome}",
            mensagem=p.titulo, link=f"/processos/{p.id}", origem_usuario_id=origem_id,
        )


# ────────────────────────── definições ──────────────────────────

@router.get("/definicoes")
def listar_definicoes(incluir_inativas: bool = False, db: Session = Depends(get_db),
                      _: PermissionService = Depends(get_permissions)):
    q = db.query(ProcessDefinition).options(joinedload(ProcessDefinition.fluxo))
    if not incluir_inativas:
        q = q.filter(ProcessDefinition.ativo.is_(True))
    return [_def_out(d) for d in q.order_by(ProcessDefinition.nome)]


def _salvar_definicao(db: Session, d: ProcessDefinition, data: DefinicaoIn) -> None:
    from indoc.workflow.models import Fluxo

    if not db.query(Fluxo.id).filter(Fluxo.id == data.fluxo_id).first():
        raise HTTPException(400, "Fluxo não encontrado")
    try:
        service.validar_definicao_campos(data.campos)
    except service.ProcessoRecusado as e:
        raise HTTPException(400, str(e)) from None
    d.codigo, d.nome, d.descricao = data.codigo, data.nome, data.descricao
    d.fluxo_id, d.campos_json, d.projeto_id, d.ativo = data.fluxo_id, data.campos, data.projeto_id, data.ativo


@router.post("/definicoes", status_code=201)
def criar_definicao(data: DefinicaoIn, db: Session = Depends(get_db), perms=Depends(_admin)):
    if db.query(ProcessDefinition.id).filter(ProcessDefinition.codigo == data.codigo).first():
        raise HTTPException(409, f"Código '{data.codigo}' já usado")
    d = ProcessDefinition(created_by_id=perms.user.id)
    _salvar_definicao(db, d, data)
    db.add(d)
    db.commit()
    db.refresh(d)
    registrar(db, Action.ALTERACAO_WORKFLOW, user=perms.user, entity_type="definicao_processo",
              entity_id=d.id, after=_def_out(d))
    return _def_out(d)


@router.put("/definicoes/{def_id}")
def atualizar_definicao(def_id: int, data: DefinicaoIn, db: Session = Depends(get_db),
                        perms=Depends(_admin)):
    d = db.query(ProcessDefinition).filter(ProcessDefinition.id == def_id).first()
    if d is None:
        raise HTTPException(404, "Definição não encontrada")
    if data.codigo != d.codigo and db.query(ProcessInstance.id).filter(
            ProcessInstance.definicao_id == d.id).first():
        raise HTTPException(400, "Código não muda depois que há processos numerados com ele")
    antes = _def_out(d)
    _salvar_definicao(db, d, data)
    db.commit()
    db.refresh(d)
    registrar(db, Action.ALTERACAO_WORKFLOW, user=perms.user, entity_type="definicao_processo",
              entity_id=d.id, before=antes, after=_def_out(d))
    return _def_out(d)


# ────────────────────────── instâncias ──────────────────────────

@router.post("", status_code=201)
def iniciar(data: IniciarIn, db: Session = Depends(get_db),
            perms: PermissionService = Depends(get_permissions)):
    d = db.query(ProcessDefinition).filter(ProcessDefinition.id == data.definicao_id,
                                           ProcessDefinition.ativo.is_(True)).first()
    if d is None:
        raise HTTPException(404, "Definição não encontrada")
    projeto_id = data.projeto_id or d.projeto_id
    if projeto_id:
        perms.exigir(Permission.CREATE, rec_projeto(projeto_id))
    else:
        perms.exigir(Permission.CREATE)
    try:
        p = service.iniciar(db, d, perms.user, data.titulo, data.valores, projeto_id)
    except service.ProcessoRecusado as e:
        db.rollback()
        erro = e.args[0]
        raise HTTPException(422 if isinstance(erro, dict) else 400,
                            {"mensagem": "Formulário com erros", "erros": erro}
                            if isinstance(erro, dict) else str(erro)) from None
    db.commit()
    p = _processo(db, p.id)
    registrar(db, Action.CRIACAO, user=perms.user, entity_type="processo", entity_id=p.id,
              project_id=p.projeto_id, after={"numero": p.numero, "titulo": p.titulo})
    _avisar_detentores(db, p, perms.user.id)
    from indoc.integrations import eventos
    eventos.publicar(db, "tarefa_criada", {"processo": p.numero, "atividade":
                     p.atividade_atual.nome if p.atividade_atual else None})
    return _out(db, perms, p, detalhe=True)


@router.get("")
def listar(escopo: str = Query("meus", pattern="^(meus|tarefas|todos)$"),
           status: Optional[str] = None, definicao_id: Optional[int] = None,
           db: Session = Depends(get_db), perms: PermissionService = Depends(get_permissions)):
    """`meus` = que eu abri; `tarefas` = que estão comigo agora; `todos` = que eu posso ver."""
    q = db.query(ProcessInstance).options(
        joinedload(ProcessInstance.definicao), joinedload(ProcessInstance.atividade_atual),
        joinedload(ProcessInstance.tarefas))
    if status:
        q = q.filter(ProcessInstance.status == status)
    if definicao_id:
        q = q.filter(ProcessInstance.definicao_id == definicao_id)
    if escopo == "meus":
        q = q.filter(ProcessInstance.originador_id == perms.user.id)
    elif escopo == "tarefas":
        q = q.filter(ProcessInstance.status == StatusProcesso.ABERTO.value)
    linhas = q.order_by(ProcessInstance.id.desc()).limit(500).all()
    if escopo == "tarefas":
        linhas = [p for p in linhas if _detem(db, perms, p)]
    elif escopo == "todos":
        linhas = [p for p in linhas if pode_ver(db, perms, p)]
    return [_out(db, perms, p) for p in linhas]


@router.get("/{proc_id}")
def detalhe(proc_id: int, db: Session = Depends(get_db),
            perms: PermissionService = Depends(get_permissions)):
    p = _processo(db, proc_id)
    _exigir_ver(db, perms, p)
    return _out(db, perms, p, detalhe=True)


def _gravar_valores(db: Session, perms, p: ProcessInstance, novos: dict) -> None:
    if not novos:
        return
    finais, erros = service.validar_valores(db, p.definicao, p, novos, perms.user)
    if erros:
        raise HTTPException(422, {"mensagem": "Formulário com erros", "erros": erros})
    p.valores_json = finais


@router.post("/{proc_id}/acoes")
def agir(proc_id: int, data: AcaoIn, db: Session = Depends(get_db),
         perms: PermissionService = Depends(get_permissions)):
    """Executa a ação da etapa atual — opcionalmente gravando campos antes."""
    p = _processo(db, proc_id)
    _exigir_ver(db, perms, p)
    atividade_antes = p.atividade_atual.nome if p.atividade_atual else None
    _gravar_valores(db, perms, p, data.valores)
    try:
        service.executar(db, p, data.acao, perms.user, data.observacao)
    except PermissionError as e:
        raise HTTPException(403, str(e)) from None
    except service.ProcessoRecusado as e:
        raise HTTPException(400, str(e)) from None
    db.commit()
    p = _processo(db, proc_id)
    registrar(db, Action.TRANSICAO, user=perms.user, entity_type="processo", entity_id=p.id,
              project_id=p.projeto_id,
              before={"atividade": atividade_antes},
              after={"atividade": p.atividade_atual.nome if p.atividade_atual else None,
                     "status": p.status},
              metadata={"acao": data.acao, "observacao": data.observacao})
    _avisar_detentores(db, p, perms.user.id)
    from indoc.integrations import eventos
    if p.status == StatusProcesso.ABERTO:
        eventos.publicar(db, "tarefa_criada", {"processo": p.numero, "atividade":
                         p.atividade_atual.nome if p.atividade_atual else None})
    elif p.status == StatusProcesso.CONCLUIDO:
        eventos.publicar(db, "processo_concluido", {"processo": p.numero, "titulo": p.titulo,
                                                    "definicao": p.definicao.codigo})
    return _out(db, perms, p, detalhe=True)


@router.put("/{proc_id}/valores")
def atualizar_valores(proc_id: int, valores: dict[str, Any], db: Session = Depends(get_db),
                      perms: PermissionService = Depends(get_permissions)):
    p = _processo(db, proc_id)
    _exigir_ver(db, perms, p)
    if p.status != StatusProcesso.ABERTO:
        raise HTTPException(400, "Processo encerrado não muda")
    if not (p.originador_id == perms.user.id or _detem(db, perms, p)):
        raise HTTPException(403, "Só o solicitante ou quem detém a etapa altera os campos")
    antes = dict(p.valores_json or {})
    _gravar_valores(db, perms, p, valores)
    db.commit()
    registrar(db, Action.EDICAO, user=perms.user, entity_type="processo", entity_id=p.id,
              before=antes, after=p.valores_json)
    return _out(db, perms, _processo(db, proc_id), detalhe=True)


@router.post("/{proc_id}/cancelar")
def cancelar(proc_id: int, data: CancelarIn, db: Session = Depends(get_db),
             perms: PermissionService = Depends(get_permissions)):
    p = _processo(db, proc_id)
    _exigir_ver(db, perms, p)
    if p.originador_id != perms.user.id:
        perms.exigir(Permission.MANAGE_WORKFLOW)
    if p.status != StatusProcesso.ABERTO:
        raise HTTPException(400, "Processo não está aberto")
    aberta = service.tarefa_aberta(p)
    if aberta:
        from indoc.core.time import utcnow
        aberta.concluida_em = utcnow()
        aberta.acao = "cancelado"
        aberta.executada_por_id = perms.user.id
    p.status = StatusProcesso.CANCELADO.value
    p.motivo_cancelamento = data.motivo
    db.commit()
    registrar(db, Action.EDICAO, user=perms.user, entity_type="processo", entity_id=p.id,
              after={"status": p.status}, metadata={"operacao": "cancelamento", "motivo": data.motivo})
    return _out(db, perms, _processo(db, proc_id), detalhe=True)


# ────────────────────────── anexos ──────────────────────────

@router.post("/{proc_id}/anexos", status_code=201)
async def anexar(proc_id: int, arquivo: UploadFile = File(...), db: Session = Depends(get_db),
                 perms: PermissionService = Depends(get_permissions)):
    from indoc.documents import integridade

    p = _processo(db, proc_id)
    _exigir_ver(db, perms, p)
    if p.status != StatusProcesso.ABERTO:
        raise HTTPException(400, "Processo encerrado não recebe anexo")
    if not (p.originador_id == perms.user.id or _detem(db, perms, p)):
        raise HTTPException(403, "Só o solicitante ou quem detém a etapa anexa")
    nome = safe_filename(arquivo.filename or "")
    if not extension_allowed(nome):
        raise HTTPException(400, f"Extensão não permitida: '{nome}'")
    # Recebe na área temporária; o storage (FASE 59) só vê o arquivo pronto.
    tmp_dir = config.UPLOAD_DIR / "tmp" / f"processo-{uuid.uuid4()}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    try:
        tmp = tmp_dir / nome
        tamanho = 0
        with tmp.open("wb") as f:
            while bloco := await arquivo.read(1024 * 1024):
                tamanho += len(bloco)
                if tamanho > config.MAX_UPLOAD_BYTES:
                    raise HTTPException(413, "Arquivo acima do limite")
                f.write(bloco)
        checksum = integridade.calcular_sha256(tmp)
        # FASE 60: anexo de processo não tem quarentena — o que o antivírus
        # não liberar é recusado na hora.
        varredura = antivirus.verificar(tmp)
        if varredura and antivirus.bloqueado(varredura.status):
            infectado = varredura.status == antivirus.StatusAntivirus.INFECTADO
            registrar(db, Action.ANTIVIRUS, user=perms.user, entity_type="processo",
                      entity_id=p.id, metadata={"anexo": nome, "status": varredura.status.value,
                                                "assinatura": varredura.assinatura})
            raise HTTPException(422 if infectado else 503,
                                antivirus.motivo_bloqueio(varredura.status.value))
        acervo = storage.obter()
        chave = acervo.reservar(storage.juntar("processos", str(p.id)), nome)
        acervo.gravar(chave, tmp)
    finally:
        shutil.rmtree(str(tmp_dir), ignore_errors=True)
    a = ProcessoAnexo(processo_id=p.id, nome=PurePosixPath(chave).name, caminho=chave,
                      tamanho_bytes=tamanho, checksum_sha256=checksum,
                      enviado_por_id=perms.user.id)
    db.add(a)
    db.commit()
    registrar(db, Action.UPLOAD, user=perms.user, entity_type="processo", entity_id=p.id,
              metadata={"anexo": a.nome, "sha256": a.checksum_sha256})
    return {"id": a.id, "nome": a.nome, "tamanho_bytes": a.tamanho_bytes}


@router.get("/{proc_id}/anexos/{anexo_id}")
def baixar_anexo(proc_id: int, anexo_id: int, db: Session = Depends(get_db),
                 perms: PermissionService = Depends(get_permissions)):
    p = _processo(db, proc_id)
    _exigir_ver(db, perms, p)
    a = next((x for x in p.anexos if x.id == anexo_id), None)
    if a is None:
        raise HTTPException(404, "Anexo não encontrado")
    acervo = storage.obter()
    try:
        presente = acervo.existe(a.caminho)
    except storage.ChaveInvalida:
        raise HTTPException(404, "Anexo não encontrado") from None
    if not presente:
        raise HTTPException(404, "Anexo ausente no armazenamento")
    registrar(db, Action.DOWNLOAD, user=perms.user, entity_type="processo", entity_id=p.id,
              metadata={"anexo": a.nome})
    return acervo.resposta(a.caminho, a.nome, "application/octet-stream")


__all__ = ["router"]
