"""Handover / as-built: fechamento documental do projeto (FASE 53).

## Requisitos → avaliação → entrega

1. Quem fecha o projeto cadastra os **requisitos** (`HandoverRequisito`):
   "Datasheets de todos os equipamentos", "Memorial descritivo final",
   "As-built dos desenhos de tubulação". Cada um é um documento específico ou
   um filtro (tipo documental, disciplina, ativo e papel), com quantidade
   mínima e o que cada documento precisa cumprir:
   - `exige_vigente` — **status** documental vigente (FASE 38);
   - `exige_revisao_aprovada` — **revisão final**: a revisão atual aprovada;
   - `exige_as_built` — existir um documento `as_built_de` este (FASE 50),
     ele mesmo vigente e aprovado. É o as-built que vai na entrega.
2. `avaliar()` calcula, a cada consulta, o que está atendido e as
   **pendências** — nada disso é gravado: o estado do acervo muda o tempo
   todo e um "atendido" gravado ontem mentiria hoje. Pendências registradas à
   mão (`HandoverPendencia`, punch list) somam-se às calculadas.
3. Sem pendência, `concluir()` monta o **pacote de entrega** — um
   `DocumentPackage` do tipo `handover`, emitido (revisões fixadas), uma
   seção por requisito — e o ZIP sai pelo mesmo gerador do databook.

## ACL na avaliação

A avaliação considera o projeto inteiro (é a verdade do fechamento), mas a
resposta só nomeia documentos que o usuário lê. Os demais aparecem como
contagem ("2 documento(s) sem acesso"), para que a conta feche sem vazar
código ou título.
"""
from typing import Optional

from sqlalchemy.orm import Session

from indoc.core.time import utcnow
from indoc.documents import ciclo
from indoc.documents.models import Documento
from indoc.documents.revisao import STATUS_APROVADA
from indoc.engineering.models import (
    DocumentoAtivo,
    DocumentPackage,
    DocumentRelation,
    Handover,
    HandoverRequisito,
    StatusHandover,
    StatusPacote,
    TipoPacote,
    TipoRelacao,
)


class HandoverInvalido(ValueError):
    pass


def exigir_aberto(h: Handover) -> None:
    if h.status != StatusHandover.ABERTO.value:
        raise HandoverInvalido("Handover concluído não muda mais")


def candidatos(db: Session, h: Handover, req: HandoverRequisito) -> list[Documento]:
    """Documentos que o critério do requisito alcança."""
    if req.documento_id:
        doc = db.query(Documento).filter(Documento.id == req.documento_id).first()
        return [doc] if doc else []
    q = db.query(Documento)
    if req.ativo_id:
        # Pelo ativo, o documento pode ser de outro projeto (o fornecedor
        # costuma ter o seu): quem decide é o vínculo.
        sub = db.query(DocumentoAtivo.documento_id).filter(DocumentoAtivo.ativo_id == req.ativo_id)
        if req.papel:
            sub = sub.filter(DocumentoAtivo.papel == req.papel)
        q = q.filter(Documento.id.in_(sub))
    else:
        q = q.filter(Documento.projeto_id == h.projeto_id)
    if req.tipo_documental_id:
        q = q.filter(Documento.tipo_documental_id == req.tipo_documental_id)
    if req.disciplina_id:
        q = q.filter(Documento.disciplina_id == req.disciplina_id)
    return q.order_by(Documento.codigo).all()


def _aprovada(doc: Documento) -> bool:
    return doc.revisao_atual is not None and doc.revisao_atual.status == STATUS_APROVADA


def _as_builts(db: Session, doc_ids: set[int]) -> dict[int, list[Documento]]:
    """Documentos `as_built_de` cada um dos informados."""
    if not doc_ids:
        return {}
    linhas = db.query(DocumentRelation.destino_id, DocumentRelation.origem_id).filter(
        DocumentRelation.tipo == TipoRelacao.AS_BUILT_DE.value,
        DocumentRelation.destino_id.in_(doc_ids)).all()
    docs = {d.id: d for d in db.query(Documento).filter(
        Documento.id.in_({o for _, o in linhas})).all()} if linhas else {}
    mapa: dict[int, list[Documento]] = {}
    for destino, origem in linhas:
        if origem in docs:
            mapa.setdefault(destino, []).append(docs[origem])
    return mapa


def _problemas(doc: Documento, req: HandoverRequisito,
               as_builts: dict[int, list[Documento]]) -> tuple[list[str], list[Documento]]:
    """(o que falta neste documento, os documentos que ele entrega)."""
    problemas = []
    if req.exige_vigente and not ciclo.vigente(doc):
        problemas.append(f"status {ciclo.ROTULOS.get(doc.status_documental, doc.status_documental)}")
    if req.exige_revisao_aprovada and not _aprovada(doc):
        rev = doc.revisao_atual
        problemas.append("sem revisão" if rev is None
                         else f"revisão {rev.rotulo} está '{rev.status}', exige 'aprovada'")
    entrega = [doc]
    if req.exige_as_built:
        validos = [a for a in as_builts.get(doc.id, []) if ciclo.vigente(a) and _aprovada(a)]
        if not validos:
            problemas.append("sem as-built vigente e aprovado"
                             if as_builts.get(doc.id) else "sem as-built")
        entrega = validos
    return problemas, entrega


def avaliar(db: Session, h: Handover, perms) -> dict:
    """Situação de cada requisito e as pendências. Calculado, nunca gravado."""
    resultados = []
    todos_ids: set[int] = set()
    brutos = []
    for req in h.requisitos:
        docs = candidatos(db, h, req)
        brutos.append((req, docs))
        todos_ids |= {d.id for d in docs}
    as_builts = _as_builts(db, todos_ids)
    for lista in as_builts.values():
        todos_ids |= {d.id for d in lista}
    legiveis = perms.legiveis(todos_ids)

    def nome(d: Documento) -> Optional[dict]:
        if d.id not in legiveis:
            return None
        return {"id": d.id, "codigo": d.codigo, "titulo": d.nome,
                "revisao": d.revisao_atual.rotulo if d.revisao_atual else None,
                "revisao_status": d.revisao_atual.status if d.revisao_atual else None,
                "status_documental": d.status_documental}

    total_pendencias = 0
    for req, docs in brutos:
        conformes, nao_conformes, entrega = [], [], []
        for d in docs:
            problemas, entregues = _problemas(d, req, as_builts)
            if problemas:
                nao_conformes.append((d, problemas))
            else:
                conformes.append(d)
                entrega += entregues
        pendencias = []
        ocultos = 0
        for d, problemas in nao_conformes:
            if d.id in legiveis:
                pendencias.append({"documento": nome(d), "motivos": problemas})
            else:
                ocultos += 1
        if ocultos:
            pendencias.append({"documento": None,
                               "motivos": [f"{ocultos} documento(s) sem acesso não atendem"]})
        faltam = max(0, req.quantidade_minima - len(conformes))
        if faltam and not docs:
            pendencias.append({"documento": None,
                               "motivos": ["nenhum documento atende ao critério"]})
        elif faltam:
            pendencias.append({"documento": None,
                               "motivos": [f"faltam {faltam} documento(s) conforme(s)"]})
        atendido = faltam == 0 and not nao_conformes
        if not atendido:
            total_pendencias += 1
        resultados.append({
            "requisito_id": req.id, "descricao": req.descricao, "atendido": atendido,
            "encontrados": len(docs), "conformes": len(conformes),
            "quantidade_minima": req.quantidade_minima,
            "documentos": [n for n in (nome(d) for d in conformes) if n],
            "entrega": [n for n in (nome(d) for d in entrega) if n],
            "pendencias": pendencias,
        })

    abertas = [p for p in h.pendencias if not p.resolvida]
    return {
        "handover_id": h.id, "status": h.status,
        "requisitos": resultados,
        "requisitos_atendidos": sum(1 for r in resultados if r["atendido"]),
        "requisitos_total": len(resultados),
        "pendencias_manuais_abertas": len(abertas),
        "pronto": bool(resultados) and total_pendencias == 0 and not abertas,
        "avaliado_em": utcnow(),
    }


def documentos_de_entrega(db: Session, h: Handover) -> list[tuple[str, Documento]]:
    """(seção, documento) a entregar, sem repetir documento. Sem filtro de ACL:
    quem conclui precisa de `download` em todos (o router confere)."""
    brutos = [(req, candidatos(db, h, req)) for req in h.requisitos]
    as_builts = _as_builts(db, {d.id for _, docs in brutos for d in docs})
    vistos, saida = set(), []
    for req, docs in brutos:
        for d in docs:
            problemas, entregues = _problemas(d, req, as_builts)
            if problemas:
                continue
            for e in entregues:
                if e.id not in vistos:
                    vistos.add(e.id)
                    saida.append(((req.secao or req.descricao)[:100], e))
    return saida


def montar_pacote(db: Session, h: Handover, user) -> DocumentPackage:
    """Cria o pacote de entrega emitido, com revisões fixadas."""
    from indoc.engineering import pacotes

    pacote = DocumentPackage(
        projeto_id=h.projeto_id, codigo=f"HO-{h.id}", nome=f"Entrega — {h.nome}"[:300],
        descricao=f"Pacote de entrega do handover {h.id}.",
        tipo=TipoPacote.HANDOVER.value, status=StatusPacote.RASCUNHO.value,
        criado_por_id=user.id,
    )
    db.add(pacote)
    db.flush()
    for secao, doc in documentos_de_entrega(db, h):
        # A vigência já foi julgada pelo requisito (`exige_vigente`); repetir a
        # regra aqui recusaria o que a avaliação acabou de aceitar.
        pacotes.adicionar_item(db, pacote, doc, secao=secao, exigir_vigencia=False)
    pacotes.emitir(db, pacote, user)
    return pacote


def concluir(db: Session, h: Handover, user, perms) -> DocumentPackage:
    exigir_aberto(h)
    situacao = avaliar(db, h, perms)
    if not situacao["requisitos_total"]:
        raise HandoverInvalido("Cadastre ao menos um requisito antes de concluir")
    if not situacao["pronto"]:
        raise HandoverInvalido(
            f"Há pendências: {situacao['requisitos_total'] - situacao['requisitos_atendidos']} "
            f"requisito(s) não atendido(s) e {situacao['pendencias_manuais_abertas']} "
            "pendência(s) aberta(s)")
    pacote = montar_pacote(db, h, user)
    h.pacote_id = pacote.id
    h.status = StatusHandover.CONCLUIDO.value
    h.concluido_em = utcnow()
    h.concluido_por_id = user.id
    return pacote


__all__ = ["HandoverInvalido", "avaliar", "candidatos", "concluir", "documentos_de_entrega",
           "exigir_aberto", "montar_pacote"]
