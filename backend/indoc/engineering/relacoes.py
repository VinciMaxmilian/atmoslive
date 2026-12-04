"""Relacionamento entre documentos (FASE 50).

Uma relação lê-se "ORIGEM <tipo> DESTINO":

| tipo | exemplo | inverso (visto do destino) |
|---|---|---|
| `substitui` | MD-002 substitui MD-001 | substituído por |
| `complementa` | anexo complementa o memorial | complementado por |
| `referencia` | desenho referencia a especificação | referenciado por |
| `depende_de` | desenho depende da memória de cálculo | é dependência de |
| `relacionado` | (simétrica) | relacionado |
| `as_built_de` | DE-101-AB é o as-built de DE-101 | tem as-built |

`substitui` é DERIVADA de `Documento.substituido_por_id` (FASE 38) — ver a
nota em `models.py`. Criar uma pela API chama `ciclo.alterar`, com todas as
regras do ciclo (o substituído vira SUB, o substituto vira vigente, sem
cadeia circular); removê-la é reativar o documento pelo ciclo.

## ACL

Ler as relações de um documento exige `read` nele, e a outra ponta só aparece
se também for legível — uma relação não pode revelar o código ou o título de
um documento que o usuário não lê. No grafo, um nó ilegível nem entra nem é
atravessado: o caminho A → (oculto) → C não mostra C, porque mostrar C
revelaria que existe algo entre os dois.
"""
from typing import Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from indoc.documents.models import Documento
from indoc.engineering.models import DocumentRelation, TipoRelacao

TIPOS: dict[str, dict] = {
    TipoRelacao.SUBSTITUI: {"rotulo": "substitui", "inverso": "substituído por",
                            "simetrica": False, "derivada": True},
    TipoRelacao.COMPLEMENTA: {"rotulo": "complementa", "inverso": "complementado por",
                              "simetrica": False, "derivada": False},
    TipoRelacao.REFERENCIA: {"rotulo": "referencia", "inverso": "referenciado por",
                             "simetrica": False, "derivada": False},
    TipoRelacao.DEPENDE_DE: {"rotulo": "depende de", "inverso": "é dependência de",
                             "simetrica": False, "derivada": False},
    TipoRelacao.RELACIONADO: {"rotulo": "relacionado a", "inverso": "relacionado a",
                              "simetrica": True, "derivada": False},
    TipoRelacao.AS_BUILT_DE: {"rotulo": "é as-built de", "inverso": "tem as-built",
                              "simetrica": False, "derivada": False},
}

# Teto do grafo: acima disto a tela vira novelo e a consulta, varredura.
MAX_NOS = 150
MAX_PROFUNDIDADE = 4


class RelacaoRecusada(ValueError):
    pass


def catalogo() -> list[dict]:
    return [{"tipo": str(t), **v} for t, v in TIPOS.items()]


def ref(doc) -> dict:
    return {
        "id": doc.id, "codigo": doc.codigo, "titulo": doc.nome,
        "status_documental": doc.status_documental,
        "revisao": doc.revisao_atual.rotulo if doc.revisao_atual else None,
        "projeto_id": doc.projeto_id,
    }


# ────────────────────────── leitura ──────────────────────────

def _arestas_derivadas(db: Session, ids: set[int]) -> list[dict]:
    """`substitui` a partir do ciclo documental, nos dois sentidos."""
    if not ids:
        return []
    arestas = []
    # Documentos do conjunto que foram substituídos: substituto → substituído.
    for doc_id, substituto_id in db.query(Documento.id, Documento.substituido_por_id).filter(
            Documento.id.in_(ids), Documento.substituido_por_id.isnot(None)).all():
        arestas.append({"id": None, "tipo": TipoRelacao.SUBSTITUI.value, "origem_id": substituto_id,
                        "destino_id": doc_id, "derivada": True, "observacao": None})
    # Documentos que o conjunto substitui.
    for doc_id, substituto_id in db.query(Documento.id, Documento.substituido_por_id).filter(
            Documento.substituido_por_id.in_(ids)).all():
        arestas.append({"id": None, "tipo": TipoRelacao.SUBSTITUI.value, "origem_id": substituto_id,
                        "destino_id": doc_id, "derivada": True, "observacao": None})
    # A mesma aresta aparece duas vezes quando as duas pontas estão no conjunto.
    unicas = {(a["origem_id"], a["destino_id"]): a for a in arestas}
    return list(unicas.values())


def _arestas_gravadas(db: Session, ids: set[int], tipos: Optional[set[str]] = None) -> list[dict]:
    if not ids:
        return []
    q = db.query(DocumentRelation).filter(or_(DocumentRelation.origem_id.in_(ids),
                                              DocumentRelation.destino_id.in_(ids)))
    if tipos:
        q = q.filter(DocumentRelation.tipo.in_(tipos))
    return [{"id": r.id, "tipo": r.tipo, "origem_id": r.origem_id, "destino_id": r.destino_id,
             "derivada": False, "observacao": r.observacao,
             "criada_em": r.criada_em,
             "criada_por": r.criada_por.username if r.criada_por else None}
            for r in q.all()]


def arestas(db: Session, ids: set[int], tipos: Optional[set[str]] = None) -> list[dict]:
    """Todas as arestas que tocam o conjunto — gravadas e derivadas."""
    lista = _arestas_gravadas(db, ids, tipos)
    if not tipos or TipoRelacao.SUBSTITUI.value in tipos:
        lista += _arestas_derivadas(db, ids)
    return lista


def _documentos(db: Session, ids: set[int]) -> dict[int, Documento]:
    if not ids:
        return {}
    # A revisão vem junto: `ref()` a lê para cada nó, e o grafo tem até
    # MAX_NOS nós — seriam 150 consultas a mais.
    return {d.id: d for d in db.query(Documento).options(joinedload(Documento.revisao_atual))
            .filter(Documento.id.in_(ids)).all()}


def listar(db: Session, doc_id: int, perms) -> list[dict]:
    """Relações do documento, cada uma com o rótulo do ponto de vista dele."""
    lista = arestas(db, {doc_id})
    outros = {a["destino_id"] if a["origem_id"] == doc_id else a["origem_id"] for a in lista}
    legiveis = perms.legiveis(outros)
    docs = _documentos(db, legiveis)
    saida = []
    for a in lista:
        sai = a["origem_id"] == doc_id
        outro = docs.get(a["destino_id"] if sai else a["origem_id"])
        if outro is None:
            continue
        info = TIPOS[TipoRelacao(a["tipo"])]
        saida.append({
            **a, "direcao": "saida" if sai else "entrada",
            "rotulo": info["rotulo"] if sai or info["simetrica"] else info["inverso"],
            "documento": ref(outro),
        })
    saida.sort(key=lambda r: (r["tipo"], r["documento"]["codigo"]))
    return saida


def grafo(db: Session, doc_id: int, perms, profundidade: int = 2,
          tipos: Optional[set[str]] = None) -> dict:
    """Vizinhança do documento até `profundidade` saltos, só com o que é legível.

    Busca em largura por nível: duas consultas por nível (gravadas e
    derivadas) mais uma checagem de ACL em lote — nunca uma por nó.
    """
    profundidade = max(1, min(profundidade, MAX_PROFUNDIDADE))
    nivel_de = {doc_id: 0}
    fronteira = {doc_id}
    truncado = False

    for nivel in range(1, profundidade + 1):
        novas = arestas(db, fronteira, tipos)
        candidatos = {x for a in novas for x in (a["origem_id"], a["destino_id"])} - set(nivel_de)
        legiveis = perms.legiveis(candidatos)
        proxima = set()
        for vizinho in sorted(legiveis):
            if len(nivel_de) >= MAX_NOS:
                truncado = True
                break
            nivel_de[vizinho] = nivel
            proxima.add(vizinho)
        fronteira = proxima
        if not fronteira or truncado:
            break

    docs = _documentos(db, set(nivel_de))
    # Arestas entre TODOS os nós, inclusive as entre dois nós do último nível,
    # que a busca por nível não chega a consultar.
    vistas = {(a["origem_id"], a["destino_id"], a["tipo"]): a
              for a in arestas(db, set(docs), tipos)
              if a["origem_id"] in docs and a["destino_id"] in docs}
    nos = [{**ref(d), "nivel": nivel_de[i], "raiz": i == doc_id}
           for i, d in docs.items()]
    return {
        "raiz_id": doc_id, "profundidade": profundidade, "truncado": truncado,
        "nos": sorted(nos, key=lambda n: (n["nivel"], n["codigo"])),
        "arestas": [{"id": a["id"], "origem": a["origem_id"], "destino": a["destino_id"],
                     "tipo": a["tipo"], "rotulo": TIPOS[TipoRelacao(a["tipo"])]["rotulo"],
                     "derivada": a["derivada"]}
                    for a in vistas.values()],
    }


# ────────────────────────── escrita ──────────────────────────

def _cria_ciclo_dependencia(db: Session, origem_id: int, destino_id: int) -> bool:
    """True se `origem depende_de destino` fecharia um ciclo de dependências."""
    visitados, fila = set(), [destino_id]
    while fila:
        atual = fila.pop()
        if atual == origem_id:
            return True
        if atual in visitados or len(visitados) > 5000:
            continue
        visitados.add(atual)
        fila += [d for (d,) in db.query(DocumentRelation.destino_id).filter(
            DocumentRelation.origem_id == atual,
            DocumentRelation.tipo == TipoRelacao.DEPENDE_DE.value).all()]
    return False


def validar(db: Session, origem: Documento, destino: Documento, tipo: str) -> TipoRelacao:
    try:
        t = TipoRelacao(tipo)
    except ValueError:
        raise RelacaoRecusada(f"Tipo de relação inválido. Use um de {[str(x) for x in TIPOS]}") \
            from None
    if origem.id == destino.id:
        raise RelacaoRecusada("Um documento não se relaciona consigo mesmo")
    if t == TipoRelacao.SUBSTITUI:
        return t

    existente = db.query(DocumentRelation.id).filter(
        DocumentRelation.origem_id == origem.id, DocumentRelation.destino_id == destino.id,
        DocumentRelation.tipo == t.value).first()
    if existente:
        raise RelacaoRecusada("Esta relação já existe")
    if t in (TipoRelacao.RELACIONADO, TipoRelacao.AS_BUILT_DE):
        # Simétrica: B relacionado A já diz A relacionado B. As-built nos dois
        # sentidos seria contradição.
        inversa = db.query(DocumentRelation.id).filter(
            DocumentRelation.origem_id == destino.id, DocumentRelation.destino_id == origem.id,
            DocumentRelation.tipo == t.value).first()
        if inversa:
            raise RelacaoRecusada("A relação inversa já existe")
    if t == TipoRelacao.DEPENDE_DE and _cria_ciclo_dependencia(db, origem.id, destino.id):
        raise RelacaoRecusada("Dependência circular: o destino já depende (direta ou "
                              "indiretamente) da origem")
    return t


def criar(db: Session, origem: Documento, destino: Documento, tipo: str, user,
          observacao: Optional[str] = None, pode_ler=None) -> dict:
    """Cria a relação. Devolve a aresta (e, para `substitui`, a mudança de ciclo)."""
    t = validar(db, origem, destino, tipo)
    observacao = (observacao or "").strip() or None

    if t == TipoRelacao.SUBSTITUI:
        from indoc.documents import ciclo

        try:
            mudanca = ciclo.alterar(db, destino, ciclo.SUBSTITUIDO, user, observacao,
                                    substituido_por_id=origem.id, pode_ler=pode_ler)
        except ciclo.MudancaRecusada as e:
            raise RelacaoRecusada(str(e)) from None
        return {"id": None, "tipo": t.value, "origem_id": origem.id, "destino_id": destino.id,
                "derivada": True, "observacao": observacao, "ciclo": mudanca}

    rel = DocumentRelation(origem_id=origem.id, destino_id=destino.id, tipo=t.value,
                           observacao=observacao, criada_por_id=getattr(user, "id", None))
    db.add(rel)
    db.flush()
    return {"id": rel.id, "tipo": t.value, "origem_id": origem.id, "destino_id": destino.id,
            "derivada": False, "observacao": observacao}


__all__ = ["MAX_NOS", "RelacaoRecusada", "TIPOS", "arestas", "catalogo", "criar", "grafo",
           "listar", "ref", "validar"]
