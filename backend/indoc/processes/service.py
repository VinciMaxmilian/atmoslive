"""Motor do processo genérico (FASE 49).

Mesmo comportamento do motor de documentos (`indoc/workflow/motor.py`), sem o
que é próprio de documento (revisão, status documental):

- a transição escolhida é a primeira, por prioridade, cuja condição bate;
- nós automáticos (decisão, gateway, tarefa automática) são atravessados pela
  ação `automatico`, com o mesmo teto contra ciclo;
- chegar num nó de fim conclui o processo.

Condição lê `campo:<chave>` do formulário, `processo.*` e `usuario.*`.
"""
from datetime import date
from types import SimpleNamespace
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from indoc.core.time import utcnow
from indoc.forms import validacao
from indoc.processes.models import ProcessDefinition, ProcessInstance, ProcessTask, StatusProcesso
from indoc.rules import engine
from indoc.workflow import motor
from indoc.workflow.models import Atividade
from indoc.workflow.tipos import ACAO_AUTOMATICA, NOS_AUTOMATICOS, NOS_FINAIS

MAX_SALTOS = 20


class ProcessoRecusado(ValueError):
    pass


# ────────────────────────── campos ──────────────────────────

def _campo(defn: dict) -> SimpleNamespace:
    """A definição JSON com a forma de `CampoFormulario` que a validação espera."""
    return SimpleNamespace(
        nome=defn.get("nome") or defn["chave"], tipo=defn.get("tipo", "text"),
        opcoes=defn.get("opcoes"), regex=defn.get("regex"), minimo=defn.get("minimo"),
        maximo=defn.get("maximo"), taxonomia_slug=defn.get("taxonomia_slug"),
        obrigatorio=bool(defn.get("obrigatorio")), visivel_se=defn.get("visivel_se"),
    )


def validar_definicao_campos(campos: list[dict]) -> None:
    chaves = set()
    for c in campos:
        chave = c.get("chave") or ""
        if not chave.isidentifier():
            raise ProcessoRecusado(f"chave de campo inválida: {chave!r} (letras, números e _)")
        if chave in chaves:
            raise ProcessoRecusado(f"chave repetida: {chave}")
        chaves.add(chave)
        if c.get("tipo", "text") not in validacao.TIPOS:
            raise ProcessoRecusado(f"tipo inválido em {chave}")
        if c.get("tipo") in validacao.TIPOS_COM_OPCOES and not c.get("opcoes"):
            raise ProcessoRecusado(f"{chave}: lista exige opções")
        try:
            engine.validar(c.get("visivel_se"))
        except engine.RegraInvalida as e:
            raise ProcessoRecusado(f"{chave}: condição inválida: {e}") from None


def contexto(proc: ProcessInstance, valores: dict, user=None, db: Optional[Session] = None) -> dict:
    ctx: dict[str, Any] = {f"{engine.PREFIXO_CAMPO_DINAMICO}{k}": v for k, v in valores.items()}
    ctx.update({"projeto_id": proc.projeto_id, "originador_id": proc.originador_id,
                "responsavel_id": proc.responsavel_id})
    if user is not None:
        ctx["usuario.id"] = user.id
        ctx["usuario.role"] = user.role
        if db is not None:
            from indoc.permissions.models import UsuarioGrupo
            ctx["usuario.grupos"] = [g for (g,) in db.query(UsuarioGrupo.grupo_id).filter(
                UsuarioGrupo.usuario_id == user.id)]
    return ctx


def validar_valores(db: Session, definicao: ProcessDefinition, proc: ProcessInstance,
                    novos: dict, user=None) -> tuple[dict, dict]:
    """(valores finais normalizados, erros por chave)."""
    erros: dict[str, str] = {}
    campos = {c["chave"]: c for c in definicao.campos_json or []}
    finais = dict(proc.valores_json or {})
    for chave, bruto in (novos or {}).items():
        if chave not in campos:
            erros[chave] = "campo desconhecido"
            continue
        try:
            finais[chave] = validacao.normalizar(db, _campo(campos[chave]), bruto)
        except validacao.ValorInvalido as e:
            erros[chave] = f"{campos[chave].get('nome', chave)}: {e}"
    ctx = contexto(proc, finais, user, db)
    for chave, c in campos.items():
        if chave in erros:
            continue
        cf = _campo(c)
        if cf.obrigatorio and validacao.visivel(cf, ctx) and validacao.vazio(finais.get(chave)):
            erros[chave] = f"{cf.nome}: obrigatório"
    return finais, erros


# ────────────────────────── movimento ──────────────────────────

def entrada(db: Session, definicao: ProcessDefinition) -> Atividade:
    a = db.query(Atividade).filter(Atividade.fluxo_id == definicao.fluxo_id) \
        .order_by(Atividade.ordem, Atividade.id).first()
    if a is None:
        raise ProcessoRecusado("o fluxo do processo não tem atividades")
    return a


def tarefa_aberta(proc: ProcessInstance) -> Optional[ProcessTask]:
    return next((t for t in proc.tarefas if t.concluida_em is None), None)


def _escolher(db: Session, proc: ProcessInstance, atividade_id: int, acao: str, user):
    ctx = contexto(proc, proc.valores_json or {}, user, db)
    for t in motor.transicoes_de(db, atividade_id, acao):
        try:
            if engine.avaliar(t.condicao_json, ctx):
                return t
        except Exception:
            continue
    return None


def acoes_disponiveis(db: Session, proc: ProcessInstance, user=None) -> list[str]:
    if proc.status != StatusProcesso.ABERTO or not proc.atividade_atual_id:
        return []
    from indoc.workflow.models import ConfigTransicao

    acoes = {a for (a,) in db.query(ConfigTransicao.acao).filter(
        ConfigTransicao.atividade_origem_id == proc.atividade_atual_id).distinct()}
    return sorted(a for a in acoes if a != ACAO_AUTOMATICA
                  and _escolher(db, proc, proc.atividade_atual_id, a, user))


def _chegar(db: Session, proc: ProcessInstance, atividade: Atividade) -> None:
    proc.atividade_atual_id = atividade.id
    if atividade.tipo in NOS_FINAIS:
        proc.status = StatusProcesso.CONCLUIDO.value
        proc.concluido_em = utcnow()
        return
    db.add(ProcessTask(processo_id=proc.id, atividade_id=atividade.id, aberta_em=utcnow(),
                       vence_em=motor.calcular_prazo(db, atividade)))


def _atravessar(db: Session, proc: ProcessInstance, atividade: Atividade, user) -> Atividade:
    visitados = set()
    while atividade.tipo in NOS_AUTOMATICOS and atividade.tipo not in NOS_FINAIS:
        if atividade.id in visitados or len(visitados) > MAX_SALTOS:
            break
        visitados.add(atividade.id)
        seguinte = _escolher(db, proc, atividade.id, ACAO_AUTOMATICA, user)
        if seguinte is None:
            break
        atividade = seguinte.atividade_destino
    return atividade


def iniciar(db: Session, definicao: ProcessDefinition, user, titulo: str, valores: dict,
            projeto_id: Optional[int] = None) -> ProcessInstance:
    proc = ProcessInstance(definicao_id=definicao.id, titulo=titulo, valores_json={},
                           originador_id=user.id, responsavel_id=user.id,
                           projeto_id=projeto_id or definicao.projeto_id,
                           numero=_numero(db, definicao))
    finais, erros = validar_valores(db, definicao, proc, valores, user)
    if erros:
        raise ProcessoRecusado(erros)
    proc.valores_json = finais
    db.add(proc)
    db.flush()
    _chegar(db, proc, _atravessar(db, proc, entrada(db, definicao), user))
    db.flush()
    return proc


def executar(db: Session, proc: ProcessInstance, acao: str, user,
             observacao: Optional[str] = None) -> ProcessTask:
    if proc.status != StatusProcesso.ABERTO:
        raise ProcessoRecusado("Processo não está aberto")
    tarefa = tarefa_aberta(proc)
    atual = proc.atividade_atual
    if tarefa is None or atual is None:
        raise ProcessoRecusado("Processo sem tarefa aberta")
    if not motor.detem_atividade(db, user, proc, atual):
        raise PermissionError("A tarefa não está com você")
    transicao = _escolher(db, proc, atual.id, acao, user)
    if transicao is None:
        raise ProcessoRecusado(f"Ação '{acao}' não se aplica nesta etapa")
    tarefa.concluida_em = utcnow()
    tarefa.acao = acao
    tarefa.executada_por_id = user.id
    tarefa.observacao = observacao
    _chegar(db, proc, _atravessar(db, proc, transicao.atividade_destino, user))
    db.flush()
    return tarefa


def _numero(db: Session, definicao: ProcessDefinition) -> str:
    """CODIGO-AAAA-NNNN. A UNIQUE de `numero` é a garantia final contra corrida."""
    ano = date.today().year
    prefixo = f"{definicao.codigo}-{ano}-"
    ultimo = db.query(func.max(ProcessInstance.numero)).filter(
        ProcessInstance.numero.like(f"{prefixo}%")).scalar()
    seq = int(ultimo.rsplit("-", 1)[1]) + 1 if ultimo else 1
    return f"{prefixo}{seq:04d}"


def detentores(db: Session, proc: ProcessInstance) -> list[int]:
    if proc.status != StatusProcesso.ABERTO or proc.atividade_atual is None:
        return []
    return motor.usuarios_da_atividade(db, proc, proc.atividade_atual)


__all__ = ["ProcessoRecusado", "acoes_disponiveis", "detentores", "executar", "iniciar",
           "tarefa_aberta", "validar_definicao_campos", "validar_valores"]
