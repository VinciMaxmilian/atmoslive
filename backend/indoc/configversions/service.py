"""Fotografia, diff e restauração de configuração (FASE 82).

O mesmo par fotografar/aplicar serve a três usos:

- **versão**: fotografia gravada a cada commit que muda o escopo (ganchos.py);
- **restauração**: aplicar a fotografia de volta na mesma chave;
- **template de projeto** (FASE 81): aplicar a fotografia de um projeto em
  OUTRO projeto (`clonar=True`), com ids novos e a chave trocada.

## Formato

    {"tabelas": {"atividades": [{"id": 3, "nome": "Elaboração", ...}, ...], ...}}

Todas as colunas mapeadas, menos as voláteis (`created_at`…) e as de
apresentação (`pos_x`/`pos_y` do editor — mover um nó não é versão nova).
Datas viram ISO; linhas ordenadas por id, para o hash ser estável.
"""
import hashlib
import json
import logging
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import Date, DateTime
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session

from indoc.configversions import escopos
from indoc.configversions.models import ConfigVersao
from indoc.core.request_context import SEM_REQUISICAO, get_request_id

logger = logging.getLogger("indoc.configversoes")


class Conflito(Exception):
    """A restauração não pode ser aplicada sem reescrever o que não se reescreve."""


# ────────────────────────── fotografia ──────────────────────────

def _colunas(modelo) -> list:
    """(atributo, Column) de cada coluna mapeada, na ordem do modelo."""
    return [(a.key, a.columns[0]) for a in sa_inspect(modelo).column_attrs]


def _json(valor):
    if isinstance(valor, datetime | date):
        return valor.isoformat()
    if isinstance(valor, Decimal):
        return str(valor)
    if isinstance(valor, bytes | bytearray):
        return None
    return valor


def _python(coluna, valor):
    """Volta do JSON para o tipo da coluna (datas)."""
    if valor is None:
        return None
    if isinstance(coluna.type, DateTime) and isinstance(valor, str):
        return datetime.fromisoformat(valor)
    if isinstance(coluna.type, Date) and isinstance(valor, str):
        return date.fromisoformat(valor)
    return valor


def linha(tabela: escopos.Tabela, obj) -> dict:
    ignorar = tabela.ignoradas()
    return {k: _json(getattr(obj, k)) for k, _c in _colunas(tabela.modelo) if k not in ignorar}


def fotografar(db: Session, escopo: escopos.Escopo, chave: int) -> dict:
    return {"tabelas": {t.nome: [linha(t, o) for o in t.linhas(db, chave)] for t in escopo.tabelas}}


def calcular_hash(conteudo: dict) -> str:
    canonico = json.dumps(conteudo, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonico.encode("utf-8")).hexdigest()


def vazio(conteudo: dict) -> bool:
    return not any((conteudo or {}).get("tabelas", {}).values())


def tem_raiz(escopo: escopos.Escopo, conteudo: dict) -> bool:
    raiz = next((t for t in escopo.tabelas if t.raiz), None)
    return raiz is None or bool((conteudo or {}).get("tabelas", {}).get(raiz.nome))


# ────────────────────────── versões ──────────────────────────

def ultima(db: Session, escopo: str, chave: int) -> Optional[ConfigVersao]:
    return (db.query(ConfigVersao)
            .filter(ConfigVersao.escopo == escopo, ConfigVersao.chave == chave)
            .order_by(ConfigVersao.numero.desc(), ConfigVersao.id.desc()).first())


def _novas_da_transacao(db: Session) -> dict:
    """Versões adicionadas nesta transação e ainda não gravadas — para duas
    chamadas no mesmo commit não gerarem o mesmo número."""
    return db.info.setdefault("cv_novas", {})


def registrar_versao(db: Session, nome_escopo: str, chave: int, *, origem: Optional[str] = None,
                     restaurada_de_id: Optional[int] = None,
                     forcar: bool = False) -> Optional[ConfigVersao]:
    """Fotografa o escopo e grava uma versão se ele mudou desde a última.

    `forcar` grava mesmo sem mudança (captura manual do estado atual quando
    ainda não há versão nenhuma).
    """
    escopo = escopos.REGISTRO[nome_escopo]
    conteudo = fotografar(db, escopo, chave)
    h = calcular_hash(conteudo)
    anterior = _novas_da_transacao(db).get((nome_escopo, chave)) or ultima(db, nome_escopo, chave)
    if anterior is not None and anterior.hash == h:
        return None
    # Configuração que nunca existiu (projeto sem matriz própria) não vira "v1 vazia".
    if anterior is None and vazio(conteudo) and not forcar:
        return None

    definida = db.info.get("cv_origem", {}).get((nome_escopo, chave))
    if definida:
        origem, restaurada_de_id = origem or definida[0], restaurada_de_id or definida[1]
    rotulo = escopo.titulo(db, chave)
    if rotulo is None and anterior is not None:
        rotulo = (anterior.rotulo or "").removesuffix(" (excluído)") + " (excluído)"
    rid = get_request_id()
    v = ConfigVersao(
        escopo=nome_escopo, chave=chave,
        numero=(anterior.numero + 1) if anterior else 1,
        rotulo=(rotulo or f"{escopo.rotulo} #{chave}")[:300],
        conteudo_json=conteudo, hash=h,
        origem=origem or "edicao", restaurada_de_id=restaurada_de_id,
        autor_id=db.info.get("usuario_id"),
        request_id=None if rid == SEM_REQUISICAO else rid[:64],
    )
    db.add(v)
    _novas_da_transacao(db)[(nome_escopo, chave)] = v
    return v


def vigente(db: Session, nome_escopo: str, chave: int) -> Optional[ConfigVersao]:
    """A versão que descreve a configuração agora; captura uma se não houver.

    Usada para amarrar o histórico do workflow à versão do fluxo em que a
    transição aconteceu: um fluxo anterior à FASE 82 ganha a v1 no primeiro
    uso, e daí em diante o histórico sempre aponta para uma fotografia.
    """
    atual = _novas_da_transacao(db).get((nome_escopo, chave)) or ultima(db, nome_escopo, chave)
    if atual is not None:
        return atual
    return registrar_versao(db, nome_escopo, chave, origem="captura", forcar=True)


def capturar(db: Session, nome_escopo: Optional[str] = None, chave: Optional[int] = None) -> int:
    """Grava a versão atual de tudo o que ainda não tem versão (ou mudou).

    Ponto de partida de uma instalação que já existia antes da FASE 82: as
    versões só nascem quando a configuração é alterada, e restaurar exige ter
    de onde. Idempotente — o que não mudou não gera versão.
    """
    total = 0
    alvos = [escopos.REGISTRO[nome_escopo]] if nome_escopo else list(escopos.REGISTRO.values())
    for esc in alvos:
        chaves = [chave] if chave is not None else esc.chaves(db)
        for c in chaves:
            if registrar_versao(db, esc.nome, c, origem="captura") is not None:
                total += 1
    return total


# ────────────────────────── diff ──────────────────────────

_ROTULOS = ("nome", "codigo", "chave", "campo", "acao", "descricao", "template", "data")


def _rotulo_linha(row: dict) -> str:
    for c in _ROTULOS:
        if row.get(c) not in (None, ""):
            return str(row[c])
    return f"#{row.get('id')}"


def diff(antes: Optional[dict], depois: Optional[dict]) -> list[dict]:
    """Diferença por tabela: linhas incluídas, removidas e campos alterados.

    Casamento pelo id — é o que identifica a atividade "Aprovação" mesmo depois
    de renomeada para "Aprovação técnica".
    """
    ta = (antes or {}).get("tabelas", {})
    tb = (depois or {}).get("tabelas", {})
    saida = []
    for nome in list(dict.fromkeys([*ta.keys(), *tb.keys()])):
        a = {r.get("id"): r for r in ta.get(nome, [])}
        b = {r.get("id"): r for r in tb.get(nome, [])}
        incluidas = [{"id": i, "rotulo": _rotulo_linha(b[i]), "valores": b[i]} for i in b if i not in a]
        removidas = [{"id": i, "rotulo": _rotulo_linha(a[i]), "valores": a[i]} for i in a if i not in b]
        alteradas = []
        for i in a:
            if i in b and a[i] != b[i]:
                campos = {c: {"antes": a[i].get(c), "depois": b[i].get(c)}
                          for c in sorted(set(a[i]) | set(b[i])) if a[i].get(c) != b[i].get(c)}
                alteradas.append({"id": i, "rotulo": _rotulo_linha(b[i]), "campos": campos})
        if incluidas or removidas or alteradas:
            saida.append({"tabela": nome, "incluidas": incluidas, "removidas": removidas,
                          "alteradas": alteradas})
    return saida


# ────────────────────────── aplicar (restaurar / clonar) ──────────────────────────

def _referenciada(db: Session, tabela: escopos.Tabela, obj_id: int) -> Optional[str]:
    for modelo, coluna in tabela.protegida_por:
        if db.query(modelo.id).filter(getattr(modelo, coluna) == obj_id).first():
            return f"{modelo.__tablename__}.{coluna}"
    return None


def _ordenar_por_dependencia(tabela: escopos.Tabela, linhas: list[dict]) -> list[dict]:
    """Pai antes de filho quando a tabela se referencia (item de taxonomia)."""
    proprias = [c for c, alvo in tabela.refs.items() if alvo == tabela.nome]
    if not proprias:
        return linhas
    ids = {r["id"] for r in linhas}
    feitas: set = set()
    saida: list[dict] = []
    pendentes = list(linhas)
    while pendentes:
        prontas = [r for r in pendentes
                   if all(r.get(c) is None or r.get(c) not in ids or r.get(c) in feitas
                          for c in proprias)]
        if not prontas:          # ciclo: segue como veio
            prontas = pendentes
        for r in prontas:
            saida.append(r)
            feitas.add(r["id"])
        pendentes = [r for r in pendentes if r["id"] not in feitas]
    return saida


def aplicar(db: Session, escopo: escopos.Escopo, chave: int, conteudo: dict, *,
            clonar: bool = False, ajustar=None) -> dict:
    """Aplica `conteudo` no escopo `chave`. Não faz commit.

    - restauração (`clonar=False`): o escopo passa a ser exatamente a versão;
    - clonagem (`clonar=True`): só insere, sempre com id novo, gravando `chave`
      na coluna de chave de cada tabela. `ajustar(tabela, valores)` deixa o
      chamador mexer em cada linha antes de inserir (ex.: número do fluxo).

    Devolve o mapa {tabela: {id_antigo: id_novo}}.
    """
    tabelas_dados = (conteudo or {}).get("tabelas", {})
    mapa: dict[str, dict] = {t.nome: {} for t in escopo.tabelas}

    if not clonar:
        # 1) Remoções, filhos antes de pais.
        for t in reversed(escopo.tabelas):
            na_versao = {r["id"] for r in tabelas_dados.get(t.nome, [])}
            for obj in t.linhas(db, chave):
                if t.modo == "recriar":
                    db.delete(obj)
                elif obj.id not in na_versao:
                    if "ativo" in {k for k, _ in _colunas(t.modelo)}:
                        obj.ativo = False
                    else:
                        ref = _referenciada(db, t, obj.id)
                        if ref:
                            raise Conflito(
                                f"'{getattr(obj, 'nome', obj.id)}' ({t.nome}) não existia na versão "
                                f"e está em uso ({ref}); restaurar a apagaria do histórico.")
                        db.delete(obj)
        db.flush()

    # 2) Inclusões e atualizações, pais antes de filhos.
    for t in escopo.tabelas:
        colunas = dict(_colunas(t.modelo))
        ignorar = t.ignoradas()
        for row in _ordenar_por_dependencia(t, list(tabelas_dados.get(t.nome, []))):
            valores = {k: _python(colunas[k], v) for k, v in row.items()
                       if k in colunas and k != "id" and k not in ignorar}
            for coluna, alvo in t.refs.items():
                if valores.get(coluna) is not None and valores[coluna] in mapa.get(alvo, {}):
                    valores[coluna] = mapa[alvo][valores[coluna]]
            # Na clonagem a coluna-chave recebe a chave nova — a não ser que ela
            # aponte para a raiz do próprio escopo (atividade → fluxo), caso em
            # que o remapeamento acima já a trocou pelo id da raiz clonada.
            if clonar and t.coluna_chave and t.coluna_chave not in t.refs:
                valores[t.coluna_chave] = chave
            if ajustar is not None:
                ajustar(t, valores)

            antigo = row.get("id")
            existente = None if clonar or antigo is None else db.get(t.modelo, antigo)
            if existente is not None and (t.raiz or escopo_de(db, escopo, existente, chave)):
                for k, v in valores.items():
                    setattr(existente, k, v)
                mapa[t.nome][antigo] = antigo
                continue
            obj = t.modelo(**valores)
            # Reinsere com o id original quando ele está livre: documentos e
            # histórico que apontavam para a linha voltam a casar com ela.
            if not clonar and existente is None and antigo is not None:
                obj.id = antigo
            db.add(obj)
            db.flush()
            mapa[t.nome][antigo] = obj.id
    db.flush()
    return mapa


def escopo_de(db: Session, escopo: escopos.Escopo, obj, chave: int) -> bool:
    """A linha existente com o mesmo id é mesmo deste escopo? (O id pode ter
    sido reaproveitado pelo banco para outra coisa depois da exclusão.)"""
    fn = escopo.mapeia.get(type(obj))
    try:
        return fn is not None and chave in fn(db, obj)
    except Exception:
        return False


def restaurar(db: Session, versao: ConfigVersao) -> Optional[ConfigVersao]:
    """Volta o escopo ao conteúdo de `versao`. Não faz commit.

    A versão nova (origem `restauracao`) é criada pelo próprio commit, como
    qualquer edição — com a marca de qual versão foi restaurada.
    """
    escopo = escopos.REGISTRO.get(versao.escopo)
    if escopo is None:
        raise Conflito(f"Escopo '{versao.escopo}' não é mais versionado")
    if not tem_raiz(escopo, versao.conteudo_json):
        raise Conflito("Esta versão registra a exclusão da configuração; restaure uma versão anterior.")
    db.info.setdefault("cv_origem", {})[(versao.escopo, versao.chave)] = ("restauracao", versao.id)
    aplicar(db, escopo, versao.chave, versao.conteudo_json)
    return versao


__all__ = [
    "Conflito", "aplicar", "calcular_hash", "capturar", "diff", "fotografar", "linha",
    "registrar_versao", "restaurar", "ultima", "vigente",
]
