"""Vocabulário do workflow (FASE 9)."""
from enum import StrEnum


class TipoNo(StrEnum):
    """Tipos de nó do fluxo.

    `ATIVIDADE` é o default e o que todas as atividades existentes recebem na
    migração — o comportamento de antes da FASE 9 é o dela.
    """

    INICIO = "inicio"
    ATIVIDADE = "atividade"
    DECISAO = "decisao"
    APROVACAO = "aprovacao"
    REVISAO = "revisao"
    AUTOMATICA = "automatica"
    GATEWAY = "gateway"
    FIM = "fim"


TIPOS_NO = tuple(t.value for t in TipoNo)

# Nós que o motor atravessa sozinho, sem esperar alguém clicar: assim que o
# documento chega, a primeira transição cuja condição bate é seguida.
# `ATIVIDADE` e `APROVACAO` param e esperam ação humana.
NOS_AUTOMATICOS = frozenset({TipoNo.DECISAO, TipoNo.GATEWAY, TipoNo.AUTOMATICA})

# Nós terminais: o documento fica e não sai mais por conta própria.
NOS_FINAIS = frozenset({TipoNo.FIM})


class TipoAcao(StrEnum):
    """Efeitos colaterais que uma transição pode disparar.

    Deliberadamente poucos e declarativos. Cada um é implementado no motor —
    não há caminho por onde a configuração vire código executado.
    """

    GERAR_REVISAO = "gerar_revisao"
    DEFINIR_STATUS = "definir_status"
    DEFINIR_RESPONSAVEL = "definir_responsavel"
    NOTIFICAR = "notificar"
    REGISTRAR_DATA = "registrar_data"


TIPOS_ACAO = tuple(a.value for a in TipoAcao)

# Ações de transição usadas pelo Indoc desde sempre. Continuam sendo o default,
# mas a FASE 9 deixa de exigir que sejam as únicas.
ACAO_APROVADO = "aprovado"
ACAO_REPROVADO = "reprovado"
ACOES_PADRAO = (ACAO_APROVADO, ACAO_REPROVADO)

# Disparada pelo motor ao atravessar um nó automático — não vem de clique.
ACAO_AUTOMATICA = "automatico"


class ModoResponsavel(StrEnum):
    """Como se resolve quem detém uma atividade (FASE 11)."""

    QUALQUER = "qualquer"
    USUARIO = "usuario"
    GRUPO = "grupo"
    PERFIL = "perfil"
    RESPONSAVEL_DOC = "responsavel_documento"
    ORIGINADOR_DOC = "originador_documento"


MODOS_RESPONSAVEL = tuple(m.value for m in ModoResponsavel)
