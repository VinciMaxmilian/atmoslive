"""Quais configurações são versionadas, e como (FASE 82).

Um **escopo** é uma configuração que se edita e se restaura como um todo: um
fluxo com suas atividades, transições e degraus de SLA; uma taxonomia com seus
itens; a matriz de distribuição de um projeto. Cada escopo declara:

- as tabelas que o compõem, pais antes de filhos;
- como achar as linhas de uma instância (`linhas(db, chave)`);
- como achar a instância a partir de uma linha alterada (`mapeia`), que é o
  que o evento do ORM usa para saber o que fotografar no commit.

Declarativo para que o mesmo motor faça fotografia, diff, restauração e — na
FASE 81 — a cópia para outro projeto. Acrescentar uma configuração versionada
é acrescentar uma entrada aqui, sem tabela de histórico nova.

## Restauração: `mesclar` e `recriar`

- `recriar` (linhas que ninguém referencia: transição, regra de distribuição,
  exceção de calendário…): apaga as atuais e insere as da versão, com os ids
  originais. Evita colisão de unique no meio do caminho (duas transições que
  trocaram de prioridade, por exemplo).
- `mesclar` (linhas referenciadas por documentos e histórico: atividade, item
  de taxonomia, campo de formulário…): atualiza pelo id, reinsere a que sumiu
  com o mesmo id e, para a que não existia na versão, `desativa` (se a tabela
  tem `ativo`) ou `exclui` — e exclui só se nada a referencia
  (`protegida_por`), senão a restauração é recusada inteira. Histórico nunca é
  reescrito para caber na versão antiga.

Os escopos que pertencem a um projeto têm `por_projeto=True`: a chave é o id
do projeto (0 = a configuração global, usada por quem não tem a sua).
"""
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session, attributes

from indoc.coding.models import TemplateCodigo
from indoc.distribution.models import RegraDistribuicao
from indoc.documents.models import CampoFormulario, Documento, DocumentoArquivo, TipoDocumento
from indoc.flags.models import FeatureFlag
from indoc.forms.models import LayoutCampo, RegraNegocio
from indoc.hierarchy.models import Projeto
from indoc.ld.models import PesoAvanco
from indoc.processes.models import ProcessInstance, ProcessTask
from indoc.retention.models import PendenciaRetencao, PoliticaRetencao
from indoc.taxonomy.models import Taxonomy, TaxonomyItem
from indoc.transmittal.models import TemplateNumeroGRD
from indoc.workflow.calendario import Calendario, ExcecaoCalendario
from indoc.workflow.escalonamento import EscalonamentoSLA
from indoc.workflow.models import Atividade, ConfigTransicao, Fluxo, HistoricoWorkflow
from indoc.workflow.prazo import WorkflowDeadline

# Metadados de quem gravou e quando: mudam a cada restauração sem mudar a
# configuração, e já estão na própria versão (autor, criado_em).
VOLATEIS = ("created_at", "created_by_id", "atualizado_em", "atualizado_por_id")


@dataclass(frozen=True)
class Tabela:
    modelo: type
    linhas: Callable[[Session, int], list]
    modo: str = "recriar"                     # recriar | mesclar
    ignorar: tuple[str, ...] = ()
    # Referências (modelo, coluna) que impedem excluir a linha na restauração.
    protegida_por: tuple[tuple[type, str], ...] = ()
    # Coluna → tabela do MESMO escopo, para remapear id quando a linha precisar
    # nascer com id novo (clonagem, ou id original já ocupado por outra coisa).
    refs: dict = field(default_factory=dict)
    # Coluna que guarda a chave do escopo (para clonar em outra chave).
    coluna_chave: Optional[str] = None
    # Primeira tabela de um escopo com raiz (o fluxo, a taxonomia…): versão
    # sem a raiz é a fotografia da exclusão e não se restaura.
    raiz: bool = False

    @property
    def nome(self) -> str:
        return self.modelo.__tablename__

    def ignoradas(self) -> frozenset:
        return frozenset(VOLATEIS) | frozenset(self.ignorar)


@dataclass(frozen=True)
class Escopo:
    nome: str
    rotulo: str
    tabelas: tuple[Tabela, ...]
    # classe → função(db, obj) -> chaves afetadas por aquela linha
    mapeia: dict
    titulo: Callable[[Session, int], Optional[str]]
    chaves: Callable[[Session], list[int]]
    por_projeto: bool = False

    def tabela(self, nome: str) -> Tabela:
        return next(t for t in self.tabelas if t.nome == nome)


# ────────────────────────── apoio ──────────────────────────

def valores(obj, coluna: str) -> list:
    """Valor atual e o anterior (se mudou neste flush) de uma coluna.

    Uma regra que muda de projeto altera DUAS configurações — a do projeto de
    onde saiu e a do projeto para onde foi.
    """
    hist = attributes.get_history(obj, coluna, passive=attributes.PASSIVE_NO_INITIALIZE)
    vistos = [*hist.added, *hist.unchanged, *hist.deleted]
    if not vistos:
        vistos = [getattr(obj, coluna, None)]
    return list(dict.fromkeys(vistos))


def _via(coluna: str, pai: type, coluna_pai: str):
    """Chave do escopo através de uma linha pai (transição → atividade → fluxo)."""

    def _f(db: Session, obj) -> list:
        saida = []
        for pid in valores(obj, coluna):
            if pid is None:
                continue
            p = db.get(pai, pid)
            if p is not None:
                saida.append(getattr(p, coluna_pai))
        return saida

    return _f


def _direto(coluna: str, nulo_vira_zero: bool = False):
    def _f(_db: Session, obj) -> list:
        vs = valores(obj, coluna)
        return [0 if v is None else v for v in vs] if nulo_vira_zero else [v for v in vs if v is not None]

    return _f


def _proprio_id(_db: Session, obj) -> list:
    return [obj.id] if obj.id is not None else []


def _distintos(db: Session, coluna, *filtros) -> list[int]:
    q = db.query(coluna).filter(*filtros).distinct()
    return sorted({(v or 0) for (v,) in q.all()})


# ────────────────────────── fluxo (FASES 9–12) ──────────────────────────

def _atividades(db, chave):
    return db.query(Atividade).filter(Atividade.fluxo_id == chave).order_by(Atividade.id).all()


def _ids_atividades(db, chave):
    return db.query(Atividade.id).filter(Atividade.fluxo_id == chave)


FLUXO = Escopo(
    nome="fluxo", rotulo="Workflow",
    tabelas=(
        Tabela(Fluxo, lambda db, c: db.query(Fluxo).filter(Fluxo.id == c).all(),
               modo="mesclar", raiz=True),
        Tabela(Atividade, _atividades, modo="mesclar", ignorar=("pos_x", "pos_y"),
               refs={"fluxo_id": "fluxos"}, coluna_chave="fluxo_id",
               protegida_por=(
                   (Documento, "atividade_atual_id"),
                   (DocumentoArquivo, "atividade_id"),
                   (HistoricoWorkflow, "atividade_origem_id"),
                   (HistoricoWorkflow, "atividade_destino_id"),
                   (WorkflowDeadline, "atividade_id"),
                   (ProcessInstance, "atividade_atual_id"),
                   (ProcessTask, "atividade_id"),
               )),
        Tabela(ConfigTransicao,
               lambda db, c: db.query(ConfigTransicao).filter(
                   ConfigTransicao.atividade_origem_id.in_(_ids_atividades(db, c))
               ).order_by(ConfigTransicao.id).all(),
               refs={"atividade_origem_id": "atividades", "atividade_destino_id": "atividades"}),
        Tabela(EscalonamentoSLA,
               lambda db, c: db.query(EscalonamentoSLA).filter(
                   EscalonamentoSLA.atividade_id.in_(_ids_atividades(db, c))
               ).order_by(EscalonamentoSLA.id).all(),
               refs={"atividade_id": "atividades"}),
    ),
    mapeia={
        Fluxo: _proprio_id,
        Atividade: _direto("fluxo_id"),
        ConfigTransicao: _via("atividade_origem_id", Atividade, "fluxo_id"),
        EscalonamentoSLA: _via("atividade_id", Atividade, "fluxo_id"),
    },
    titulo=lambda db, c: (lambda f: f"{f.numero} — {f.nome}" if f else None)(db.get(Fluxo, c)),
    chaves=lambda db: [i for (i,) in db.query(Fluxo.id).order_by(Fluxo.id).all()],
)


# ────────────────────────── taxonomia (FASE 5) ──────────────────────────

TAXONOMIA = Escopo(
    nome="taxonomia", rotulo="Taxonomia",
    tabelas=(
        Tabela(Taxonomy, lambda db, c: db.query(Taxonomy).filter(Taxonomy.id == c).all(),
               modo="mesclar", raiz=True),
        Tabela(TaxonomyItem,
               lambda db, c: db.query(TaxonomyItem).filter(
                   TaxonomyItem.taxonomia_id == c).order_by(TaxonomyItem.id).all(),
               modo="mesclar", refs={"taxonomia_id": "taxonomias", "parent_id": "taxonomia_itens"},
               coluna_chave="taxonomia_id"),
    ),
    mapeia={Taxonomy: _proprio_id, TaxonomyItem: _direto("taxonomia_id")},
    titulo=lambda db, c: (lambda t: t.nome if t else None)(db.get(Taxonomy, c)),
    chaves=lambda db: [i for (i,) in db.query(Taxonomy.id).order_by(Taxonomy.id).all()],
)


# ────────────────────────── formulário (FASES 46/47) ──────────────────────────

FORMULARIO = Escopo(
    nome="formulario", rotulo="Formulário e layout por tipo de documento",
    tabelas=(
        Tabela(TipoDocumento,
               lambda db, c: db.query(TipoDocumento).filter(TipoDocumento.id == c).all(),
               modo="mesclar", raiz=True),
        Tabela(CampoFormulario,
               lambda db, c: db.query(CampoFormulario).filter(
                   CampoFormulario.tipo_documento_id == c).order_by(CampoFormulario.id).all(),
               modo="mesclar", refs={"tipo_documento_id": "tipos_documento"},
               coluna_chave="tipo_documento_id"),
        Tabela(LayoutCampo,
               lambda db, c: db.query(LayoutCampo).filter(
                   LayoutCampo.tipo_documento_id == c).order_by(LayoutCampo.id).all(),
               refs={"tipo_documento_id": "tipos_documento"}, coluna_chave="tipo_documento_id"),
    ),
    mapeia={
        TipoDocumento: _proprio_id,
        CampoFormulario: _direto("tipo_documento_id"),
        LayoutCampo: _direto("tipo_documento_id"),
    },
    titulo=lambda db, c: (lambda t: t.nome if t else None)(db.get(TipoDocumento, c)),
    chaves=lambda db: [i for (i,) in db.query(TipoDocumento.id).order_by(TipoDocumento.id).all()],
)


# ────────────────────────── calendário de SLA (FASE 13) ──────────────────────────

CALENDARIO = Escopo(
    nome="calendario", rotulo="Calendário de SLA",
    tabelas=(
        Tabela(Calendario, lambda db, c: db.query(Calendario).filter(Calendario.id == c).all(),
               modo="mesclar", raiz=True),
        Tabela(ExcecaoCalendario,
               lambda db, c: db.query(ExcecaoCalendario).filter(
                   ExcecaoCalendario.calendario_id == c).order_by(ExcecaoCalendario.id).all(),
               refs={"calendario_id": "calendarios"}, coluna_chave="calendario_id"),
    ),
    mapeia={Calendario: _proprio_id, ExcecaoCalendario: _direto("calendario_id")},
    titulo=lambda db, c: (lambda k: k.nome if k else None)(db.get(Calendario, c)),
    chaves=lambda db: [i for (i,) in db.query(Calendario.id).order_by(Calendario.id).all()],
)


# ────────────────────────── por projeto (0 = global) ──────────────────────────

def _titulo_projeto(db: Session, chave: int) -> Optional[str]:
    if not chave:
        return "Global"
    p = db.get(Projeto, chave)
    return p.nome if p else None


def _por_projeto(nome: str, rotulo: str, modelo: type, **kw) -> Escopo:
    """Escopo de uma tabela com `projeto_id` (nulo = global, chave 0)."""
    coluna = modelo.projeto_id

    def linhas(db, c):
        filtro = coluna.is_(None) if not c else coluna == c
        return db.query(modelo).filter(filtro).order_by(modelo.id).all()

    return Escopo(
        nome=nome, rotulo=rotulo,
        tabelas=(Tabela(modelo, linhas, coluna_chave="projeto_id", **kw),),
        mapeia={modelo: _direto("projeto_id", nulo_vira_zero=True)},
        titulo=_titulo_projeto,
        chaves=lambda db: _distintos(db, coluna),
        por_projeto=True,
    )


def _codigo_linhas(db, c):
    q = db.query(TemplateCodigo)
    q = (q.filter(TemplateCodigo.escopo == "projeto", TemplateCodigo.escopo_id == c) if c
         else q.filter(TemplateCodigo.escopo != "projeto"))
    return q.order_by(TemplateCodigo.id).all()


def _codigo_chaves(db, obj) -> list:
    escopos = valores(obj, "escopo")
    ids = valores(obj, "escopo_id")
    saida = [0] if any(e != "projeto" for e in escopos) else []
    if "projeto" in escopos:
        saida += [i for i in ids if i]
    return saida


CODIFICACAO = Escopo(
    nome="codificacao", rotulo="Codificação documental",
    # O template de código de um projeto é uma linha com escopo='projeto';
    # os demais (global, ambiente, área) formam a configuração global.
    tabelas=(Tabela(TemplateCodigo, _codigo_linhas, coluna_chave="escopo_id"),),
    mapeia={TemplateCodigo: _codigo_chaves},
    titulo=_titulo_projeto,
    chaves=lambda db: sorted({0} | {i for (i,) in db.query(TemplateCodigo.escopo_id).filter(
        TemplateCodigo.escopo == "projeto").distinct().all() if i}),
    por_projeto=True,
)

DISTRIBUICAO = _por_projeto("distribuicao", "Matriz de distribuição", RegraDistribuicao)
REGRAS = _por_projeto("regras", "Regras de negócio", RegraNegocio)
AVANCO = _por_projeto("avanco", "Pesos de avanço", PesoAvanco)
NUMERACAO_GRD = _por_projeto("numeracao_grd", "Numeração de GRD", TemplateNumeroGRD)
RETENCAO = _por_projeto("retencao", "Políticas de retenção", PoliticaRetencao, modo="mesclar",
                        protegida_por=((PendenciaRetencao, "politica_id"),))


# ────────────────────────── feature flags (FASE 96) ──────────────────────────

FLAGS = Escopo(
    nome="flags", rotulo="Feature flags",
    tabelas=(Tabela(FeatureFlag, lambda db, c: db.query(FeatureFlag).order_by(FeatureFlag.id).all()),),
    mapeia={FeatureFlag: lambda db, o: [0]},
    titulo=lambda db, c: "Instalação",
    chaves=lambda db: [0],
)


REGISTRO: dict[str, Escopo] = {e.nome: e for e in (
    FLUXO, TAXONOMIA, FORMULARIO, CALENDARIO, CODIFICACAO, DISTRIBUICAO, REGRAS, AVANCO,
    NUMERACAO_GRD, RETENCAO, FLAGS,
)}

# Escopos que um template de projeto (FASE 81) copia.
POR_PROJETO = tuple(e for e in REGISTRO.values() if e.por_projeto)

_INDICE: Optional[dict] = None


def indice() -> dict:
    """classe → [(escopo, função de chaves)] — o que o evento do ORM consulta."""
    global _INDICE
    if _INDICE is None:
        idx: dict = {}
        for e in REGISTRO.values():
            for classe, fn in e.mapeia.items():
                idx.setdefault(classe, []).append((e, fn))
        _INDICE = idx
    return _INDICE


def proximo_numero_fluxo(db: Session) -> int:
    """Mesma regra do router de workflow: o primeiro fluxo é o 0."""
    maior = db.query(func.max(Fluxo.numero)).scalar()
    return 0 if maior is None else maior + 1


__all__ = ["Escopo", "Tabela", "REGISTRO", "POR_PROJETO", "indice", "valores"]
