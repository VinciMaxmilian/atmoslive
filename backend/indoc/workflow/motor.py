"""Motor de workflow (FASES 9, 11 e 12).

Um único lugar decide para onde um documento vai. Antes da FASE 9 a escolha era
direta — `(atividade, ação)` tinha exatamente um destino. Agora a mesma ação
pode ter vários destinos, escolhidos por condição:

    aprovado + disciplina==MEC  (prioridade 10) -> Engenharia Mecânica
    aprovado + disciplina==ELE  (prioridade 20) -> Engenharia Elétrica
    aprovado (sem condição)     (prioridade 99) -> Análise Geral

Avalia-se por prioridade crescente e segue-se a primeira que bate. A transição
sem condição funciona como "senão".

## Nós automáticos

Decisão, gateway e tarefa automática não esperam clique: ao receber o
documento, o motor segue a transição `automatico` cuja condição bate, e repete
até chegar a um nó que para. O limite de saltos evita que um ciclo mal
configurado trave a requisição.
"""
import logging
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy.orm import Session

from indoc.core.time import utcnow
from indoc.rules import engine as regras
from indoc.workflow.calendario import Calendario, calendario_padrao, prazo_em
from indoc.workflow.models import Atividade, ConfigTransicao
from indoc.workflow.tipos import (
    ACAO_AUTOMATICA,
    NOS_AUTOMATICOS,
    NOS_FINAIS,
    ModoResponsavel,
    TipoAcao,
)

logger = logging.getLogger("indoc.workflow")

# Um documento não deveria atravessar mais que isso de nós automáticos em
# sequência. Passou disso, há ciclo na configuração.
MAX_SALTOS_AUTOMATICOS = 20


@dataclass
class Movimento:
    """O que aconteceu ao mover o documento."""

    destino: Atividade
    transicoes: list[ConfigTransicao] = field(default_factory=list)
    gerou_revisao: bool = False
    prazo: Optional[object] = None
    parou_por_ciclo: bool = False


def transicoes_de(db: Session, atividade_id: int, acao: str) -> list[ConfigTransicao]:
    return (
        db.query(ConfigTransicao)
        .filter(
            ConfigTransicao.atividade_origem_id == atividade_id,
            ConfigTransicao.acao == acao,
        )
        .order_by(ConfigTransicao.prioridade, ConfigTransicao.id)
        .all()
    )


def escolher(
    db: Session, doc, atividade_id: int, acao: str, user=None
) -> Optional[ConfigTransicao]:
    """Primeira transição, por prioridade, cuja condição bate."""
    candidatas = transicoes_de(db, atividade_id, acao)
    if not candidatas:
        return None

    contexto = regras.contexto_do_documento(db, doc, user)
    for transicao in candidatas:
        try:
            if regras.avaliar(transicao.condicao_json, contexto):
                return transicao
        except Exception:
            # Condição malformada que escapou da validação não pode travar o
            # documento: registra e tenta a próxima.
            logger.exception(
                "Condição inválida na transição %s; ignorando", transicao.id
            )
    return None


def acoes_disponiveis(db: Session, doc, atividade_id: int, user=None) -> list[str]:
    """Ações que de fato levam a algum lugar a partir daqui.

    A interface usa isto para não oferecer um botão que resultaria em erro.
    """
    todas = (
        db.query(ConfigTransicao.acao)
        .filter(ConfigTransicao.atividade_origem_id == atividade_id)
        .distinct()
        .all()
    )
    contexto = regras.contexto_do_documento(db, doc, user)
    disponiveis = []
    for (acao,) in todas:
        if acao == ACAO_AUTOMATICA:
            continue
        for transicao in transicoes_de(db, atividade_id, acao):
            if regras.avaliar(transicao.condicao_json, contexto):
                disponiveis.append(acao)
                break
    return sorted(disponiveis)


# ────────────────────────── responsáveis (FASE 11) ──────────────────────────

def detem_atividade(db: Session, user, doc, atividade: Optional[Atividade]) -> bool:
    """A bola está com este usuário nesta atividade?

    Separado da ACL de propósito: a ACL responde "pode aprovar documentos deste
    projeto?", isto responde "é a sua vez?". Ambas precisam passar.
    """
    from indoc.auth.deps import is_admin

    if is_admin(user):
        return True
    if atividade is None:
        return True

    # Legado: `role_requerido` continua valendo enquanto existir.
    if atividade.role_requerido and user.role != atividade.role_requerido:
        return False

    modo = atividade.modo_responsavel or ModoResponsavel.QUALQUER

    if modo == ModoResponsavel.QUALQUER:
        return True
    if modo == ModoResponsavel.USUARIO:
        return atividade.responsavel_id == user.id
    if modo == ModoResponsavel.RESPONSAVEL_DOC:
        return doc.responsavel_id == user.id
    if modo == ModoResponsavel.ORIGINADOR_DOC:
        return doc.originador_id == user.id
    if modo == ModoResponsavel.GRUPO:
        from indoc.permissions.models import UsuarioGrupo

        return bool(
            atividade.grupo_id
            and db.query(UsuarioGrupo.id).filter(
                UsuarioGrupo.usuario_id == user.id,
                UsuarioGrupo.grupo_id == atividade.grupo_id,
            ).first()
        )
    if modo == ModoResponsavel.PERFIL:
        from indoc.permissions.models import UsuarioPerfil

        return bool(
            atividade.perfil_id
            and db.query(UsuarioPerfil.id).filter(
                UsuarioPerfil.usuario_id == user.id,
                UsuarioPerfil.perfil_id == atividade.perfil_id,
            ).first()
        )
    return True


def usuarios_da_atividade(db: Session, doc, atividade: Atividade) -> list[int]:
    """Ids de quem detém a atividade. Alimenta a caixa de entrada (FASE 14)."""
    from indoc.permissions.models import UsuarioGrupo, UsuarioPerfil
    from indoc.users.models import User

    modo = atividade.modo_responsavel or ModoResponsavel.QUALQUER

    if modo == ModoResponsavel.USUARIO and atividade.responsavel_id:
        return [atividade.responsavel_id]
    if modo == ModoResponsavel.RESPONSAVEL_DOC:
        return [doc.responsavel_id] if doc.responsavel_id else []
    if modo == ModoResponsavel.ORIGINADOR_DOC:
        return [doc.originador_id] if doc.originador_id else []
    if modo == ModoResponsavel.GRUPO and atividade.grupo_id:
        return [u for (u,) in db.query(UsuarioGrupo.usuario_id).filter(
            UsuarioGrupo.grupo_id == atividade.grupo_id
        ).all()]
    if modo == ModoResponsavel.PERFIL and atividade.perfil_id:
        return [u for (u,) in db.query(UsuarioPerfil.usuario_id).filter(
            UsuarioPerfil.perfil_id == atividade.perfil_id
        ).all()]

    if atividade.role_requerido:
        return [u for (u,) in db.query(User.id).filter(
            User.role == atividade.role_requerido, User.is_active.is_(True)
        ).all()]
    return []


# ────────────────────────── prazo (FASE 12) ──────────────────────────

def calcular_prazo(db: Session, atividade: Atividade, inicio=None):
    """Vencimento da atividade, ou None se ela não tem prazo configurado."""
    if not atividade.prazo_horas:
        return None

    calendario = None
    if atividade.calendario_id:
        calendario = db.query(Calendario).filter(
            Calendario.id == atividade.calendario_id
        ).first()
    if calendario is None:
        calendario = calendario_padrao(db)

    return prazo_em(db, inicio or utcnow(), atividade.prazo_horas, calendario)


# ────────────────────────── ações da transição ──────────────────────────

def aplicar_acoes(db: Session, doc, transicao: ConfigTransicao, user=None) -> list[str]:
    """Executa os efeitos declarados na transição. Devolve o que foi aplicado.

    As ações são declarativas e implementadas aqui, uma a uma — a configuração
    nunca vira código executado.
    """
    aplicadas = []
    for acao in (transicao.acoes_json or []):
        if not isinstance(acao, dict):
            continue
        tipo = acao.get("tipo")
        try:
            if tipo == TipoAcao.DEFINIR_STATUS and acao.get("valor"):
                # FASE 38: passa pelo ciclo de vida. "Substituído" pela
                # transição não tem como dizer o substituto — é recusado e
                # registrado, em vez de gravar um status pela metade.
                from indoc.documents import ciclo
                try:
                    ciclo.alterar(db, doc, str(acao["valor"])[:10], user, via_workflow=True,
                                  motivo=f"Transição '{transicao.acao}'")
                    aplicadas.append(tipo)
                except ciclo.MudancaRecusada as e:
                    logger.warning("Ação definir_status ignorada no documento %s: %s", doc.id, e)
            elif tipo == TipoAcao.DEFINIR_RESPONSAVEL and acao.get("usuario_id"):
                doc.responsavel_id = int(acao["usuario_id"])
                aplicadas.append(tipo)
            elif tipo == TipoAcao.REGISTRAR_DATA and acao.get("campo"):
                campo = acao["campo"]
                if campo in ("data_emissao", "data_real", "data_prevista"):
                    setattr(doc, campo, utcnow().date())
                    aplicadas.append(tipo)
            elif tipo == TipoAcao.NOTIFICAR:
                # A entrega é da FASE 18; aqui só se registra a intenção.
                aplicadas.append(tipo)
            elif tipo == TipoAcao.GERAR_REVISAO:
                aplicadas.append(tipo)
        except (TypeError, ValueError):
            logger.exception("Ação inválida na transição %s: %r", transicao.id, acao)
    return aplicadas


# ────────────────────────── movimentação ──────────────────────────

def mover(db: Session, doc, acao: str, user=None) -> Optional[Movimento]:
    """Move o documento seguindo a ação, atravessando nós automáticos.

    Devolve None quando nenhuma transição se aplica — o chamador transforma
    isso em erro 400 com mensagem útil.
    """
    from indoc.documents import revisao_service

    origem_id = doc.atividade_atual_id
    if origem_id is None:
        return None

    transicao = escolher(db, doc, origem_id, acao, user)
    if transicao is None:
        return None

    movimento = Movimento(destino=transicao.atividade_destino)
    visitados = {origem_id}

    while True:
        movimento.transicoes.append(transicao)
        aplicar_acoes(db, doc, transicao, user)

        if transicao.gera_nova_revisao:
            revisao_service.avancar(
                db, doc, criada_por_id=getattr(user, "id", None),
                motivo=f"Transição '{transicao.acao}'",
            )
            movimento.gerou_revisao = True

        destino = transicao.atividade_destino
        doc.atividade_atual_id = destino.id
        movimento.destino = destino

        # Nó que para: fim da caminhada.
        if destino.tipo not in NOS_AUTOMATICOS or destino.tipo in NOS_FINAIS:
            break

        if destino.id in visitados or len(visitados) > MAX_SALTOS_AUTOMATICOS:
            logger.error(
                "Ciclo de nós automáticos detectado no documento %s (nó %s)",
                doc.id, destino.id,
            )
            movimento.parou_por_ciclo = True
            break
        visitados.add(destino.id)

        seguinte = escolher(db, doc, destino.id, ACAO_AUTOMATICA, user)
        if seguinte is None:
            # Nó automático sem saída aplicável: o documento fica nele. É
            # configuração incompleta, não erro de execução.
            logger.warning(
                "Nó automático %s sem transição aplicável; documento %s fica nele",
                destino.id, doc.id,
            )
            break
        transicao = seguinte

    movimento.prazo = calcular_prazo(db, movimento.destino)
    return movimento


__all__ = [
    "Movimento",
    "mover",
    "escolher",
    "transicoes_de",
    "acoes_disponiveis",
    "detem_atividade",
    "usuarios_da_atividade",
    "calcular_prazo",
    "aplicar_acoes",
    "MAX_SALTOS_AUTOMATICOS",
]
