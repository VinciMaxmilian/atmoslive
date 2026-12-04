"""Montar e aplicar template de projeto (FASE 81).

## Reaproveita a FASE 82

A configuração de projeto já está declarada como escopos por projeto em
`indoc/configversions/escopos.py` (codificação, distribuição, regras, pesos de
avanço, numeração de GRD, retenção). O template guarda a FOTOGRAFIA de cada um
— o mesmo formato das versões — e aplicar é `configversions.service.aplicar`
com `clonar=True` no projeto novo. Escopo que a FASE 82 passar a versionar
entra no template sem mudança aqui.

O que não é escopo versionado e entra mesmo assim, por ser estrutura do
projeto: ACL por grupo/perfil (por usuário não — template é estrutura, não
pessoas), requisitos de handover (os genéricos, por tipo/disciplina/papel — o
que aponta para um documento ou ativo específico do projeto de origem não
faz sentido no novo), definição das LDs (sem itens) e o esquema de revisão.

## Taxonomia

Taxonomias são globais. O template leva, para cada item usado pela
configuração, `(slug, código, nome)`; ao aplicar, o item é encontrado pelo
código e criado se faltar. Os ids da fotografia são remapeados. Item que não
pode ser garantido (a taxonomia nem existe) RECUSA a aplicação: trocar o id
por nulo transformaria "disciplina MEC" em "qualquer disciplina".

## Workflow

Fluxos são globais (o documento escolhe o fluxo). O template pode levar
fluxos: ao aplicar, um fluxo com o mesmo nome é reaproveitado; senão é criado
a partir da fotografia, com número novo.
"""
from typing import Optional

from sqlalchemy.orm import Session

from indoc.configversions import escopos
from indoc.configversions import service as versoes
from indoc.core.time import utcnow
from indoc.engineering.models import Handover, HandoverRequisito
from indoc.hierarchy.models import Projeto
from indoc.ld.models import ListaDocumentos, StatusLD
from indoc.permissions.models import ACLEntry, Grupo, Perfil
from indoc.projtemplates.models import AplicacaoTemplateProjeto, TemplateProjeto
from indoc.taxonomy.models import Taxonomy, TaxonomyItem
from indoc.workflow.models import Fluxo

FORMATO = 1

_CAMPOS_REQUISITO = ("descricao", "tipo_documental_id", "disciplina_id", "papel", "quantidade_minima",
                     "exige_vigente", "exige_revisao_aprovada", "exige_as_built", "secao", "ordem")


class TemplateInvalido(Exception):
    pass


def _colunas_taxonomia(modelo) -> list[str]:
    """Colunas que apontam para item de taxonomia — descobertas pela FK, para
    valerem também em escopo acrescentado depois."""
    return [c.name for c in modelo.__table__.columns
            if any(fk.column.table.name == "taxonomia_itens" for fk in c.foreign_keys)]


# ────────────────────────── montar ──────────────────────────

def montar(db: Session, projeto: Projeto, *, fluxo_ids: Optional[list[int]] = None,
           incluir_acl: bool = True, incluir_handover: bool = True,
           incluir_listas: bool = True) -> dict:
    itens_tax: set[int] = set()
    conteudo_escopos = {}
    for esc in escopos.POR_PROJETO:
        foto = versoes.fotografar(db, esc, projeto.id)
        if versoes.vazio(foto):
            continue
        conteudo_escopos[esc.nome] = foto
        for t in esc.tabelas:
            cols = _colunas_taxonomia(t.modelo)
            for row in foto["tabelas"].get(t.nome, []):
                itens_tax.update(row[c] for c in cols if row.get(c))

    acl = []
    if incluir_acl:
        for e in db.query(ACLEntry).filter(ACLEntry.resource_type == "projeto",
                                           ACLEntry.resource_id == projeto.id,
                                           ACLEntry.subject_type.in_(("grupo", "perfil"))
                                           ).order_by(ACLEntry.id):
            acl.append({"subject_type": e.subject_type, "subject_id": e.subject_id,
                        "permission": e.permission, "allow": e.allow})

    handovers = []
    if incluir_handover:
        for h in db.query(Handover).filter(Handover.projeto_id == projeto.id).order_by(Handover.id):
            reqs = []
            for r in sorted(h.requisitos, key=lambda x: (x.ordem, x.id)):
                if r.documento_id or r.ativo_id:
                    continue   # aponta para algo do projeto de origem
                reqs.append({c: getattr(r, c) for c in _CAMPOS_REQUISITO})
                itens_tax.update(i for i in (r.tipo_documental_id, r.disciplina_id) if i)
            handovers.append({"nome": h.nome, "descricao": h.descricao, "requisitos": reqs})

    listas = []
    if incluir_listas:
        for ld in db.query(ListaDocumentos).filter(ListaDocumentos.projeto_id == projeto.id,
                                                   ListaDocumentos.origem_id.is_(None)
                                                   ).order_by(ListaDocumentos.id):
            listas.append({"nome": ld.nome, "descricao": ld.descricao,
                           "filtros_json": ld.filtros_json, "colunas_json": ld.colunas_json})

    fluxos = []
    for fid in fluxo_ids or []:
        f = db.get(Fluxo, fid)
        if f is None:
            raise TemplateInvalido(f"Fluxo {fid} não encontrado")
        fluxos.append({"nome": f.nome, "conteudo": versoes.fotografar(db, escopos.FLUXO, fid)})

    taxonomia = {}
    for item in db.query(TaxonomyItem).filter(TaxonomyItem.id.in_(itens_tax)).all() if itens_tax else []:
        tax = db.get(Taxonomy, item.taxonomia_id)
        pai = db.get(TaxonomyItem, item.parent_id) if item.parent_id else None
        taxonomia[str(item.id)] = {"slug": tax.slug, "codigo": item.codigo, "nome": item.nome,
                                   "parent_codigo": pai.codigo if pai else None}

    return {
        "formato": FORMATO,
        "projeto": {"esquema_revisao": projeto.esquema_revisao},
        "escopos": conteudo_escopos,
        "taxonomia": taxonomia,
        "acl": acl,
        "handover": handovers,
        "listas": listas,
        "fluxos": fluxos,
    }


def resumo_conteudo(conteudo: dict) -> dict:
    """Contagem do que o template leva — para a tela listar sem baixar tudo."""
    esc = {nome: sum(len(v) for v in foto.get("tabelas", {}).values())
           for nome, foto in (conteudo.get("escopos") or {}).items()}
    return {
        "escopos": esc,
        "acl": len(conteudo.get("acl") or []),
        "handover": sum(len(h.get("requisitos") or []) for h in conteudo.get("handover") or []),
        "listas": len(conteudo.get("listas") or []),
        "fluxos": [f["nome"] for f in conteudo.get("fluxos") or []],
        "itens_taxonomia": len(conteudo.get("taxonomia") or {}),
    }


# ────────────────────────── aplicar ──────────────────────────

def _garantir_taxonomia(db: Session, taxonomia: dict, resumo: dict) -> dict[int, int]:
    mapa: dict[int, int] = {}
    # Pais primeiro: o item sem pai, ou cujo pai não está no template.
    pendentes = sorted(taxonomia.items(), key=lambda kv: kv[1].get("parent_codigo") is not None)
    for antigo, info in pendentes:
        tax = db.query(Taxonomy).filter(Taxonomy.slug == info["slug"]).first()
        if tax is None:
            raise TemplateInvalido(f"Taxonomia '{info['slug']}' não existe nesta instalação")
        item = db.query(TaxonomyItem).filter(TaxonomyItem.taxonomia_id == tax.id,
                                             TaxonomyItem.codigo == info["codigo"]).first()
        if item is None:
            pai = None
            if info.get("parent_codigo"):
                pai = db.query(TaxonomyItem).filter(TaxonomyItem.taxonomia_id == tax.id,
                                                    TaxonomyItem.codigo == info["parent_codigo"]).first()
            item = TaxonomyItem(taxonomia_id=tax.id, codigo=info["codigo"], nome=info["nome"],
                                parent_id=pai.id if pai else None, ativo=True)
            db.add(item)
            db.flush()
            resumo["taxonomia_criados"].append(f"{info['slug']}:{info['codigo']}")
        elif not item.ativo:
            # Não reativa: desativar foi decisão do administrador do catálogo.
            resumo["avisos"].append(f"Item {info['slug']}:{info['codigo']} está inativo")
        mapa[int(antigo)] = item.id
    return mapa


def _remapear(foto: dict, escopo: escopos.Escopo, mapa_tax: dict[int, int]) -> dict:
    tabelas = {}
    for t in escopo.tabelas:
        cols = _colunas_taxonomia(t.modelo)
        linhas = []
        for row in foto.get("tabelas", {}).get(t.nome, []):
            row = dict(row)
            for c in cols:
                if row.get(c) is not None:
                    if row[c] not in mapa_tax:
                        raise TemplateInvalido(f"Item de taxonomia {row[c]} ({t.nome}.{c}) "
                                               "não está no template")
                    row[c] = mapa_tax[row[c]]
            linhas.append(row)
        tabelas[t.nome] = linhas
    return {"tabelas": tabelas}


def _aplicar_fluxos(db: Session, fluxos: list, resumo: dict) -> None:
    for f in fluxos:
        existente = db.query(Fluxo).filter(Fluxo.nome == f["nome"]).first()
        if existente is not None:
            resumo["fluxos"].append({"nome": f["nome"], "id": existente.id, "situacao": "reaproveitado"})
            continue

        def ajustar(tabela, valores):
            if tabela.modelo is Fluxo:
                valores["numero"] = escopos.proximo_numero_fluxo(db)

        mapa = versoes.aplicar(db, escopos.FLUXO, None, f["conteudo"], clonar=True, ajustar=ajustar)
        novo_id = next(iter(mapa["fluxos"].values()))
        versoes.registrar_versao(db, "fluxo", novo_id, origem="template")
        resumo["fluxos"].append({"nome": f["nome"], "id": novo_id, "situacao": "criado"})


def aplicar(db: Session, template: TemplateProjeto, projeto: Projeto, usuario) -> dict:
    """Aplica o template no projeto. Não faz commit.

    Escopo que o projeto JÁ tem configurado é mantido como está (não mistura
    duas matrizes nem sobrescreve) — aplicar em projeto existente nunca apaga.
    """
    conteudo = template.conteudo_json or {}
    if conteudo.get("formato") != FORMATO:
        raise TemplateInvalido("Formato de template não suportado")
    resumo = {"escopos": {}, "fluxos": [], "taxonomia_criados": [], "acl": 0,
              "handover": 0, "listas": 0, "avisos": []}

    mapa_tax = _garantir_taxonomia(db, conteudo.get("taxonomia") or {}, resumo)
    _aplicar_fluxos(db, conteudo.get("fluxos") or [], resumo)

    if not projeto.esquema_revisao and (conteudo.get("projeto") or {}).get("esquema_revisao"):
        projeto.esquema_revisao = conteudo["projeto"]["esquema_revisao"]

    for nome, foto in (conteudo.get("escopos") or {}).items():
        esc = escopos.REGISTRO.get(nome)
        if esc is None or not esc.por_projeto:
            resumo["avisos"].append(f"Configuração '{nome}' não é mais suportada; ignorada")
            continue
        if any(t.linhas(db, projeto.id) for t in esc.tabelas):
            resumo["escopos"][nome] = "mantido"
            continue
        db.info.setdefault("cv_origem", {})[(nome, projeto.id)] = ("template", None)
        mapa = versoes.aplicar(db, esc, projeto.id, _remapear(foto, esc, mapa_tax), clonar=True)
        resumo["escopos"][nome] = sum(len(v) for v in mapa.values())

    for e in conteudo.get("acl") or []:
        modelo = Grupo if e["subject_type"] == "grupo" else Perfil
        if db.get(modelo, e["subject_id"]) is None:
            resumo["avisos"].append(f"ACL: {e['subject_type']} {e['subject_id']} não existe; ignorada")
            continue
        existe = db.query(ACLEntry.id).filter(
            ACLEntry.subject_type == e["subject_type"], ACLEntry.subject_id == e["subject_id"],
            ACLEntry.resource_type == "projeto", ACLEntry.resource_id == projeto.id,
            ACLEntry.permission == e["permission"]).first()
        if existe:
            continue
        db.add(ACLEntry(subject_type=e["subject_type"], subject_id=e["subject_id"],
                        resource_type="projeto", resource_id=projeto.id,
                        permission=e["permission"], allow=e["allow"],
                        created_by_id=getattr(usuario, "id", None)))
        resumo["acl"] += 1

    for h in conteudo.get("handover") or []:
        novo = Handover(projeto_id=projeto.id, nome=h["nome"], descricao=h.get("descricao"),
                        criado_por_id=getattr(usuario, "id", None), criado_em=utcnow())
        db.add(novo)
        db.flush()
        for r in h.get("requisitos") or []:
            dados = {c: r.get(c) for c in _CAMPOS_REQUISITO if c in r}
            for c in ("tipo_documental_id", "disciplina_id"):
                if dados.get(c) is not None:
                    dados[c] = mapa_tax.get(dados[c])
            db.add(HandoverRequisito(handover_id=novo.id, **dados))
            resumo["handover"] += 1

    for ld in conteudo.get("listas") or []:
        filtros = dict(ld.get("filtros_json") or {})
        if "projeto_id" in filtros:
            filtros["projeto_id"] = projeto.id
        db.add(ListaDocumentos(nome=ld["nome"], descricao=ld.get("descricao"), projeto_id=projeto.id,
                               filtros_json=filtros or None, colunas_json=ld.get("colunas_json"),
                               status=StatusLD.RASCUNHO.value,
                               created_by_id=getattr(usuario, "id", None)))
        resumo["listas"] += 1

    db.flush()
    db.add(AplicacaoTemplateProjeto(template_id=template.id, projeto_id=projeto.id,
                                    resumo_json=resumo, aplicado_por_id=getattr(usuario, "id", None)))
    db.flush()
    return resumo


def aplicacao(db: Session, template_id: int, projeto_id: int) -> Optional[AplicacaoTemplateProjeto]:
    return db.query(AplicacaoTemplateProjeto).filter(
        AplicacaoTemplateProjeto.template_id == template_id,
        AplicacaoTemplateProjeto.projeto_id == projeto_id).first()


__all__ = ["FORMATO", "TemplateInvalido", "aplicacao", "aplicar", "montar", "resumo_conteudo"]
