"""Extração de metadados e classificação assistida (FASES 77 e 78).

    documento → texto extraído → modelo (ou regras) → SUGESTÃO com confiança
    → pessoa aceita ou rejeita → decisão registrada (e auditada)

## Nada é gravado em silêncio

A sugestão vira linha em `ia_sugestoes` com status `pendente`. Só uma pessoa
com `manage_metadata` no documento a aceita — e aceitar passa pelas MESMAS
validações de `PUT /documentos/{id}/metadados` (item da taxonomia certa,
layout e regras de negócio da FASE 48). A exceção é a regra explícita
`IA_AUTOAPLICAR_CAMPOS` (desligada por padrão): só disciplina e tipo
documental, só se o campo estiver VAZIO, só acima de
`IA_AUTOAPLICAR_CONFIANCA` — e mesmo assim a sugestão fica marcada
`aplicada_regra` e a alteração vai para a auditoria.

## Campos

| campo | aplicável | onde grava |
|---|---|---|
| `disciplina` | sim | `Documento.disciplina_id` |
| `tipo_documental` | sim | `Documento.tipo_documental_id` |
| `titulo`, `tags`, `equipamento`, `fornecedor` | não | só a decisão fica registrada |

O Indoc não tem coluna de tags, equipamento ou fornecedor no documento, nem
endpoint que renomeie documento (o título participa da codificação). Inventar
onde gravar seria decidir modelo de dados por conta da IA; a sugestão aceita
fica registrada e a tela mostra o valor para quem quiser usar.

## Valores fora da lista são descartados

Disciplina, tipo e fornecedor só valem se existirem no cadastro. Um modelo que
"inventa" a disciplina "Hidráulica" tem a sugestão descartada, não criada.
"""
import logging
import re
from collections import Counter

from sqlalchemy.orm import Session

import config
from indoc import antivirus
from indoc.ai import prompts, provedores, texto
from indoc.ai.models import StatusSugestao, SugestaoIA
from indoc.core.time import utcnow

logger = logging.getLogger("indoc.ai")

CAMPOS = ("titulo", "disciplina", "tipo_documental", "tags", "equipamento", "fornecedor")
CAMPOS_APLICAVEIS = {"disciplina": "disciplina_id", "tipo_documental": "tipo_documental_id"}
CLASSIFICACAO = ("disciplina", "tipo_documental")
MAX_TEXTO_ANALISE = 12_000

# Vocabulário auxiliar das regras, por CÓDIGO do item semente. Item renomeado
# ou criado pelo admin ainda conta pelo próprio nome.
VOCABULARIO = {
    "disciplina": {
        "CIV": ("civil", "concreto", "fundacao", "estrutura", "armadura", "laje", "terraplenagem"),
        "MEC": ("mecanic", "bomba", "compressor", "rotor", "mancal", "vazao", "redutor"),
        "TUB": ("tubulacao", "flange", "isometrico", "suporte de tubo", "spool"),
        "ELE": ("eletric", "painel", "cabo", "tensao", "subestacao", "disjuntor", "transformador"),
        "INS": ("instrument", "transmissor", "malha", "psv", "valvula de controle", "medidor"),
        "AUT": ("automacao", "clp", "supervisorio", "scada", "logica"),
        "PRO": ("processo", "balanco de massa", "fluxograma de processo", "p&id"),
        "SEG": ("seguranca", "incendio", "risco", "hazop", "rota de fuga"),
    },
    "tipo_documental": {
        "DWG": ("desenho", "planta", "corte", "elevacao", "detalhe"),
        "MEM": ("memorial",),
        "ESP": ("especificacao",),
        "LST": ("lista de", "lista"),
        "REL": ("relatorio",),
        "DAT": ("datasheet", "folha de dados"),
        "PRC": ("procedimento",),
        "FLX": ("fluxograma",),
        "MAN": ("manual",),
        "CER": ("certificado",),
    },
}


class ErroSugestao(ValueError):
    pass


# ────────────────────────── texto do documento ──────────────────────────

def texto_do_documento(db: Session, doc, limite: int = MAX_TEXTO_ANALISE) -> str:
    """Texto extraído dos arquivos da revisão atual, sem arquivo bloqueado."""
    from indoc.documents.models import DocumentoArquivo
    from indoc.search.backends import STATUS_COM_TEXTO
    from indoc.search.models import ConteudoArquivo

    q = (db.query(ConteudoArquivo.texto, DocumentoArquivo.antivirus_status)
         .join(DocumentoArquivo, DocumentoArquivo.id == ConteudoArquivo.arquivo_id)
         .filter(DocumentoArquivo.documento_id == doc.id,
                 ConteudoArquivo.status.in_(STATUS_COM_TEXTO)))
    if doc.revisao_atual_id:
        q = q.filter((DocumentoArquivo.revisao_id == doc.revisao_atual_id)
                     | DocumentoArquivo.revisao_id.is_(None))
    partes = [t for t, status in q.order_by(DocumentoArquivo.id).all()
              if t and not antivirus.bloqueado(status)]
    return texto.cortar("\n".join(partes), limite)


def _opcoes(db: Session, perms) -> dict:
    from indoc.ai import ferramentas

    opcoes = {slug: [i.nome for i in ferramentas.itens_taxonomia(db, slug)] for slug in CLASSIFICACAO}
    opcoes["fornecedor"] = [] if perms.eh_externo else _fornecedores(db)
    return opcoes


def _fornecedores(db: Session) -> list[str]:
    from indoc.portal.models import OrganizacaoExterna

    return [n for (n,) in db.query(OrganizacaoExterna.nome).filter(
        OrganizacaoExterna.ativo.is_(True)).order_by(OrganizacaoExterna.nome).limit(200)]


# ────────────────────────── regras (provedor local) ──────────────────────────

def _ocorrencias(alvo: str, termo: str) -> int:
    return len(re.findall(rf"\b{re.escape(termo)}", alvo)) if termo else 0


def _classificar(db: Session, slug: str, titulo_n: str, texto_n: str) -> dict | None:
    from indoc.ai import ferramentas

    pontos: dict = {}
    for item in ferramentas.itens_taxonomia(db, slug):
        termos = {texto.normalizar(item.nome)}
        termos |= set(VOCABULARIO.get(slug, {}).get(item.codigo, ()))
        p = sum(3 * _ocorrencias(titulo_n, t) + _ocorrencias(texto_n, t) for t in termos if len(t) >= 3)
        if p:
            pontos[item] = p
    if not pontos:
        return None
    item, melhor = max(pontos.items(), key=lambda par: (par[1], -par[0].id))
    fatia = melhor / sum(pontos.values())
    confianca = round(min(0.95, 0.5 * fatia + 0.45 * min(1.0, melhor / 6)), 2)
    return {"valor": item.id, "rotulo": item.nome, "confianca": confianca,
            "justificativa": f"{melhor} ocorrência(s) de termos de '{item.nome}' no título/conteúdo"}


def _por_regras(db: Session, perms, doc, conteudo: str) -> dict:
    titulo_n, texto_n = texto.normalizar(doc.nome), texto.normalizar(conteudo)
    saida: dict = {}
    for slug in CLASSIFICACAO:
        r = _classificar(db, slug, titulo_n, texto_n)
        if r:
            saida[slug] = r

    tags = Counter(t.upper() for t in texto.TAG_EQUIPAMENTO.findall(conteudo))
    if tags:
        valor = [t for t, _ in tags.most_common(10)]
        saida["equipamento"] = {"valor": valor, "rotulo": ", ".join(valor), "confianca": 0.9,
                                "justificativa": "Padrão de tag de equipamento/instrumento"}

    palavras = Counter(t for t in texto.tokens(conteudo) if len(t) >= 5 and not t[0].isdigit())
    if palavras:
        valor = [t for t, _ in palavras.most_common(5)]
        saida["tags"] = {"valor": valor, "rotulo": ", ".join(valor), "confianca": 0.4,
                         "justificativa": "Termos mais frequentes no conteúdo"}

    for nome in ([] if perms.eh_externo else _fornecedores(db)):
        if _ocorrencias(texto_n, texto.normalizar(nome)):
            saida["fornecedor"] = {"valor": nome, "rotulo": nome, "confianca": 0.7,
                                   "justificativa": "Nome da organização citado no conteúdo"}
            break

    for linha in conteudo.splitlines():
        linha = " ".join(linha.split())
        if 10 <= len(linha) <= 150 and linha.upper() != (doc.codigo or "").upper():
            if texto.normalizar(linha) != titulo_n:
                saida["titulo"] = {"valor": linha, "rotulo": linha, "confianca": 0.5,
                                   "justificativa": "Primeira linha significativa do conteúdo"}
            break
    return saida


# ────────────────────────── modelo de linguagem ──────────────────────────

def _confianca(v) -> float:
    try:
        return max(0.0, min(1.0, float(v)))
    except (TypeError, ValueError):
        return 0.5


def _por_modelo(db: Session, perms, doc, conteudo: str, llm) -> tuple[dict, provedores.Resposta]:
    from indoc.ai import ferramentas

    opcoes = _opcoes(db, perms)
    resposta = llm.gerar(prompts.SISTEMA_SUGESTAO,
                         [{"role": "user",
                           "content": prompts.mensagem_sugestao(doc.nome, conteudo, opcoes)}],
                         max_tokens=1500)
    dados = prompts.extrair_json(resposta.texto) or {}
    saida: dict = {}
    for campo in CAMPOS:
        bruto = dados.get(campo)
        if not isinstance(bruto, dict) or bruto.get("valor") in (None, "", []):
            continue
        valor, conf = bruto["valor"], _confianca(bruto.get("confianca"))
        just = texto.cortar(str(bruto.get("justificativa") or ""), 500) or None
        if campo in CLASSIFICACAO:
            try:
                item_id = ferramentas.resolver_item(db, campo, str(valor))
            except ferramentas.ErroFerramenta:
                continue                     # fora do cadastro: descartada
            nome = next(i.nome for i in ferramentas.itens_taxonomia(db, campo) if i.id == item_id)
            saida[campo] = {"valor": item_id, "rotulo": nome, "confianca": conf,
                            "justificativa": just}
        elif campo == "fornecedor":
            nome = next((n for n in opcoes["fornecedor"]
                         if texto.normalizar(n) == texto.normalizar(str(valor))), None)
            if nome:
                saida[campo] = {"valor": nome, "rotulo": nome, "confianca": conf,
                                "justificativa": just}
        elif campo in ("tags", "equipamento"):
            itens = valor if isinstance(valor, list) else [valor]
            itens = [texto.cortar(str(i), 60) for i in itens if str(i).strip()][:10]
            if itens:
                saida[campo] = {"valor": itens, "rotulo": ", ".join(itens), "confianca": conf,
                                "justificativa": just}
        else:
            valor = texto.cortar(str(valor), 250)
            saida[campo] = {"valor": valor, "rotulo": valor, "confianca": conf,
                            "justificativa": just}
    return saida, resposta


# ────────────────────────── gerar e decidir ──────────────────────────

def gerar(db: Session, perms, doc, llm, usuario_id: int | None) -> tuple[list[SugestaoIA], dict]:
    """Cria as sugestões do documento. Devolve (sugestões, uso do provedor)."""
    conteudo = texto_do_documento(db, doc)
    uso: dict = {"provedor": llm.nome, "modelo": llm.modelo}
    if llm.deterministico:
        propostas = _por_regras(db, perms, doc, conteudo)
    else:
        propostas, resposta = _por_modelo(db, perms, doc, conteudo, llm)
        uso.update(modelo=resposta.modelo, tokens_entrada=resposta.tokens_entrada,
                   tokens_saida=resposta.tokens_saida)

    novas: list[SugestaoIA] = []
    for campo, p in propostas.items():
        db.query(SugestaoIA).filter(
            SugestaoIA.documento_id == doc.id, SugestaoIA.campo == campo,
            SugestaoIA.status == StatusSugestao.PENDENTE.value,
        ).update({"status": StatusSugestao.SUBSTITUIDA.value}, synchronize_session=False)
        s = SugestaoIA(documento_id=doc.id, campo=campo,
                       tipo="classificacao" if campo in CLASSIFICACAO else "metadados",
                       valor=p["valor"], rotulo=texto.cortar(str(p.get("rotulo") or ""), 300),
                       confianca=p.get("confianca"), justificativa=p.get("justificativa"),
                       provedor=uso["provedor"], modelo=texto.cortar(str(uso["modelo"] or ""), 80),
                       criado_por_id=usuario_id)
        db.add(s)
        novas.append(s)
    db.commit()
    for s in novas:
        db.refresh(s)
    return novas, uso


def _gravar_no_documento(db: Session, doc, sugestao: SugestaoIA, user) -> dict:
    """Aplica disciplina/tipo com as validações do endpoint de metadados."""
    from indoc.forms import service as formularios
    from indoc.taxonomy.service import validar_item

    coluna = CAMPOS_APLICAVEIS[sugestao.campo]
    try:
        validar_item(db, int(sugestao.valor), sugestao.campo)
    except (TypeError, ValueError) as e:
        raise ErroSugestao(f"Valor sugerido não é mais válido: {e}") from None
    antes = {coluna: getattr(doc, coluna)}
    setattr(doc, coluna, int(sugestao.valor))
    resultado, _ = formularios.validar(db, doc, user=user, dinamicos=False)
    if not resultado.ok:
        db.rollback()
        raise ErroSugestao("; ".join(f"{k}: {v}" for k, v in resultado.erros.items())
                           or "Metadados com erros")
    return antes


def decidir(db: Session, perms, sugestao: SugestaoIA, aceitar: bool,
            observacao: str | None = None) -> SugestaoIA:
    """Registra a decisão. Aceitar um campo aplicável grava no documento."""
    from indoc.audit.actions import Action
    from indoc.audit.service import registrar
    from indoc.documents.models import Documento

    if sugestao.status != StatusSugestao.PENDENTE.value:
        raise ErroSugestao(f"Sugestão já decidida ({sugestao.status})")
    doc = db.query(Documento).filter(Documento.id == sugestao.documento_id).first()
    if doc is None:
        raise ErroSugestao("Documento não encontrado")

    antes = None
    if aceitar and sugestao.campo in CAMPOS_APLICAVEIS:
        antes = _gravar_no_documento(db, doc, sugestao, perms.user)
        sugestao.aplicada = True
    sugestao.status = (StatusSugestao.ACEITA if aceitar else StatusSugestao.REJEITADA).value
    sugestao.decidido_por_id = perms.user.id
    sugestao.decidido_em = utcnow()
    sugestao.observacao = texto.cortar(observacao, 500) if observacao else None
    db.commit()
    db.refresh(sugestao)

    if antes is not None:
        coluna = CAMPOS_APLICAVEIS[sugestao.campo]
        registrar(db, Action.ALTERACAO_METADATA, user=perms.user, entity_type="documento",
                  entity_id=doc.id, project_id=doc.projeto_id, document_id=doc.id,
                  before=antes, after={coluna: int(sugestao.valor)},
                  metadata={"via": "sugestao_ia", "sugestao_id": sugestao.id})
    registrar(db, Action.IA, user=perms.user, entity_type="sugestao_ia", entity_id=sugestao.id,
              project_id=doc.projeto_id, document_id=doc.id,
              metadata={"operacao": "decisao_sugestao", "campo": sugestao.campo,
                        "decisao": sugestao.status, "aplicada": sugestao.aplicada,
                        "confianca": sugestao.confianca, "provedor": sugestao.provedor})
    return sugestao


def autoaplicar(db: Session, doc, sugestoes: list[SugestaoIA]) -> list[SugestaoIA]:
    """Regra explícita IA_AUTOAPLICAR_CAMPOS: só campo vazio e confiança alta."""
    from indoc.audit.actions import Action
    from indoc.audit.service import registrar
    from indoc.forms import service as formularios

    aplicadas = []
    for s in sugestoes:
        coluna = CAMPOS_APLICAVEIS.get(s.campo)
        if (coluna is None or s.campo not in config.IA_AUTOAPLICAR_CAMPOS
                or getattr(doc, coluna) is not None
                or (s.confianca or 0) < config.IA_AUTOAPLICAR_CONFIANCA):
            continue
        setattr(doc, coluna, int(s.valor))
        resultado, _ = formularios.validar(db, doc, user=None, dinamicos=False)
        if not resultado.ok:
            db.rollback()
            continue
        s.status, s.aplicada, s.decidido_em = StatusSugestao.APLICADA_REGRA.value, True, utcnow()
        db.commit()
        registrar(db, Action.ALTERACAO_METADATA, entity_type="documento", entity_id=doc.id,
                  project_id=doc.projeto_id, document_id=doc.id,
                  before={coluna: None}, after={coluna: int(s.valor)},
                  metadata={"via": "ia_regra_autoaplicar", "sugestao_id": s.id,
                            "confianca": s.confianca})
        aplicadas.append(s)
    return aplicadas


def como_dict(s: SugestaoIA) -> dict:
    return {"id": s.id, "documento_id": s.documento_id, "tipo": s.tipo, "campo": s.campo,
            "valor": s.valor, "rotulo": s.rotulo, "confianca": s.confianca,
            "justificativa": s.justificativa, "provedor": s.provedor, "modelo": s.modelo,
            "status": s.status, "aplicada": s.aplicada,
            "aplicavel": s.campo in CAMPOS_APLICAVEIS,
            "criado_em": s.criado_em, "decidido_em": s.decidido_em,
            "decidido_por_id": s.decidido_por_id, "observacao": s.observacao}


__all__ = ["CAMPOS", "CAMPOS_APLICAVEIS", "ErroSugestao", "autoaplicar", "como_dict", "decidir",
           "gerar", "texto_do_documento"]
