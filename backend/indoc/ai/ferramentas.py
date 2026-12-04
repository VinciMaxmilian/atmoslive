"""Ferramentas internas seguras (FASES 75 e 79, e o servidor MCP).

"Quantos documentos mecânicos estão atrasados?" não é pergunta para
embedding: a resposta está no banco estruturado. E a FASE 79 é explícita:
"nunca permitir SQL arbitrário produzido pelo LLM contra produção".

Por isso o modelo nunca escreve consulta. Ele ESCOLHE uma ferramenta deste
catálogo e preenche ARGUMENTOS, que são validados aqui (tipo, enum, faixa,
tamanho, chave desconhecida = erro) antes de qualquer acesso ao banco. Cada
ferramenta é uma consulta ORM parametrizada que:

- só lê — não há ferramenta que escreva;
- passa pela ACL de quem pergunta (`PermissionService`), com os mesmos
  filtros dos painéis e da busca, reaproveitados e não reescritos
  (`metrics.service._docs`, `kpis.calcular`, `painel_fornecedores`,
  `inbox.consultar`, `busca_global`);
- resolve nomes ("Projeto Ponte", "mecânica") só entre o que o usuário enxerga,
  e responde "não encontrado" igual para o inexistente e o proibido.

O mesmo catálogo serve ao planejador do assistente (`AIService`) e às
ferramentas do servidor MCP (`indoc/mcp`): uma implementação, duas portas.
"""
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Callable, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from indoc.ai import texto
from indoc.permissions.constants import Permission

MAX_TEXTO = 300
MAX_GRUPOS = 20


class ErroFerramenta(ValueError):
    """Argumento inválido ou alvo não encontrado. Mensagem segura para o usuário."""


@dataclass(frozen=True)
class Parametro:
    nome: str
    tipo: str                       # string | integer | number | boolean | array
    descricao: str
    obrigatorio: bool = False
    enum: Optional[tuple] = None
    padrao: Any = None
    minimo: Optional[float] = None
    maximo: Optional[float] = None

    def esquema(self) -> dict:
        e: dict = {"type": self.tipo, "description": self.descricao}
        if self.tipo == "array":
            e["items"] = {"type": "string", **({"enum": list(self.enum)} if self.enum else {})}
        elif self.enum:
            e["enum"] = list(self.enum)
        if self.minimo is not None:
            e["minimum"] = self.minimo
        if self.maximo is not None:
            e["maximum"] = self.maximo
        if self.padrao is not None:
            e["default"] = self.padrao
        return e


@dataclass(frozen=True)
class Ferramenta:
    nome: str
    descricao: str
    executar: Callable[[Session, Any, dict], dict]
    parametros: tuple[Parametro, ...] = field(default_factory=tuple)
    # Oferecida ao planejador do assistente (as demais só pelo MCP).
    planejador: bool = True

    def esquema(self) -> dict:
        return {
            "type": "object",
            "properties": {p.nome: p.esquema() for p in self.parametros},
            "required": [p.nome for p in self.parametros if p.obrigatorio],
            "additionalProperties": False,
        }

    def validar(self, argumentos: Optional[dict]) -> dict:
        argumentos = dict(argumentos or {})
        conhecidos = {p.nome for p in self.parametros}
        desconhecidos = set(argumentos) - conhecidos
        if desconhecidos:
            raise ErroFerramenta(f"Argumento desconhecido: {', '.join(sorted(desconhecidos))}")
        saida = {}
        for p in self.parametros:
            valor = argumentos.get(p.nome)
            if valor is None or valor == "":
                if p.obrigatorio:
                    raise ErroFerramenta(f"Informe '{p.nome}'")
                saida[p.nome] = p.padrao
                continue
            saida[p.nome] = _coagir(p, valor)
        return saida

    def como_dict(self) -> dict:
        return {"nome": self.nome, "descricao": self.descricao, "parametros": self.esquema()}


def _coagir(p: Parametro, valor):
    try:
        if p.tipo == "integer":
            if isinstance(valor, bool):
                raise ValueError
            v = int(valor)
        elif p.tipo == "number":
            v = float(valor)
        elif p.tipo == "boolean":
            if isinstance(valor, str):
                v = valor.strip().lower() in ("1", "true", "sim", "yes")
            else:
                v = bool(valor)
        elif p.tipo == "array":
            itens = valor if isinstance(valor, list) else str(valor).split(",")
            v = [str(i).strip()[:MAX_TEXTO] for i in itens if str(i).strip()][:20]
            if p.enum:
                fora = [i for i in v if i not in p.enum]
                if fora:
                    raise ErroFerramenta(f"'{p.nome}': valores inválidos {fora}")
            return v
        else:
            v = str(valor).strip()[:MAX_TEXTO]
    except (TypeError, ValueError):
        raise ErroFerramenta(f"'{p.nome}' deve ser {p.tipo}") from None
    if p.enum and v not in p.enum:
        raise ErroFerramenta(f"'{p.nome}' deve ser um de: {', '.join(map(str, p.enum))}")
    if p.minimo is not None and v < p.minimo:
        raise ErroFerramenta(f"'{p.nome}' mínimo {p.minimo}")
    if p.maximo is not None and v > p.maximo:
        raise ErroFerramenta(f"'{p.nome}' máximo {p.maximo}")
    return v


# ────────────────────────── resolução de nomes ──────────────────────────

def _data(valor: Optional[str], nome: str) -> Optional[date]:
    if not valor:
        return None
    try:
        return datetime.strptime(valor[:10], "%Y-%m-%d").date()
    except ValueError:
        raise ErroFerramenta(f"'{nome}' deve estar no formato AAAA-MM-DD") from None


def _projetos(db: Session, perms):
    from indoc.hierarchy.models import Projeto

    q = db.query(Projeto)
    legiveis = perms.projetos_legiveis(Permission.READ)
    if legiveis is not None:
        if not legiveis:
            return []
        q = q.filter(Projeto.id.in_(legiveis))
    return q.order_by(Projeto.nome).all()


def resolver_projeto(db: Session, perms, valor) -> Optional[int]:
    """Id de projeto a partir de id, código ou nome — só entre os legíveis."""
    if valor in (None, ""):
        return None
    projetos = _projetos(db, perms)
    alvo = str(valor).strip()
    if alvo.isdigit():
        for p in projetos:
            if p.id == int(alvo):
                return p.id
    n = texto.normalizar(alvo)
    n = n[len("projeto "):] if n.startswith("projeto ") else n
    exatos = [p for p in projetos if n in (texto.normalizar(p.nome), texto.normalizar(p.codigo))]
    if len(exatos) == 1:
        return exatos[0].id
    parciais = [p for p in projetos if n and (n in texto.normalizar(p.nome)
                                             or n in texto.normalizar(p.codigo))]
    if len(parciais) == 1:
        return parciais[0].id
    if len(parciais) > 1:
        nomes = ", ".join(p.nome for p in parciais[:5])
        raise ErroFerramenta(f"Mais de um projeto corresponde a '{alvo}': {nomes}")
    raise ErroFerramenta(f"Projeto '{alvo}' não encontrado entre os que você pode ver")


def itens_taxonomia(db: Session, slug: str) -> list:
    from indoc.taxonomy.models import Taxonomy, TaxonomyItem

    return (db.query(TaxonomyItem).join(Taxonomy, Taxonomy.id == TaxonomyItem.taxonomia_id)
            .filter(Taxonomy.slug == slug, TaxonomyItem.ativo.is_(True))
            .order_by(TaxonomyItem.ordem, TaxonomyItem.nome).all())


def resolver_item(db: Session, slug: str, valor) -> Optional[int]:
    """Item de taxonomia por id, código ou nome; "mecânicos" acha "Mecânica"."""
    if valor in (None, ""):
        return None
    itens = itens_taxonomia(db, slug)
    alvo = str(valor).strip()
    if alvo.isdigit():
        for i in itens:
            if i.id == int(alvo):
                return i.id
    n = texto.normalizar(alvo)
    for i in itens:
        if n in (texto.normalizar(i.codigo), texto.normalizar(i.nome)):
            return i.id
    raiz = n[:5]
    parecidos = [i for i in itens if len(raiz) >= 4 and texto.normalizar(i.nome).startswith(raiz)]
    if len(parecidos) == 1:
        return parecidos[0].id
    rotulo = slug.replace("_", " ")
    raise ErroFerramenta(f"{rotulo.capitalize()} '{alvo}' não encontrada")


def resolver_documento(db: Session, perms, valor):
    """Documento por id ou código, só se legível. Inexistente e proibido dão
    a mesma resposta — "não encontrado" não pode virar oráculo de existência."""
    from indoc.documents.models import Documento
    from indoc.permissions.service import documento as rec_documento

    alvo = str(valor or "").strip()
    q = db.query(Documento).options(
        joinedload(Documento.projeto), joinedload(Documento.disciplina),
        joinedload(Documento.tipo_documental), joinedload(Documento.revisao_atual),
        joinedload(Documento.atividade_atual))
    doc = None
    if alvo.isdigit():
        doc = q.filter(Documento.id == int(alvo)).first()
    if doc is None and alvo:
        doc = q.filter(func.upper(Documento.codigo) == alvo.upper()).first()
    if doc is None or not perms.pode(Permission.READ, rec_documento(doc.id)):
        raise ErroFerramenta(f"Documento '{alvo}' não encontrado")
    return doc


# ────────────────────────── consultas ──────────────────────────

def somente_legiveis(q, perms):
    """Tira da query os documentos com `deny` no próprio documento.

    `metrics.service._docs` filtra por PROJETO legível — basta para um número
    agregado de painel, não para uma ferramenta que devolve código e título.
    Um documento negado ao usuário não pode aparecer numa lista da IA, nem
    entrar numa contagem que permita deduzi-lo.
    """
    from indoc.documents.models import Documento

    if perms.projetos_legiveis(Permission.READ) is None:
        return q
    _, negados = perms.documentos_com_regra_propria(Permission.READ)
    return q.filter(~Documento.id.in_(negados)) if negados else q


SITUACOES = ("todos", "atrasados", "vencendo", "em_aprovacao", "entregues", "pendentes")
AGRUPAMENTOS = ("nenhum", "disciplina", "projeto", "tipo_documental", "status_documental",
                "atividade")


def _base_documentos(db: Session, perms, args: dict):
    from indoc.documents.models import Documento
    from indoc.metrics import service as metricas
    from indoc.workflow.models import Atividade
    from indoc.workflow.tipos import TipoNo

    filtros = {
        "projeto_id": resolver_projeto(db, perms, args.get("projeto")),
        "disciplina_id": resolver_item(db, "disciplina", args.get("disciplina")),
    }
    q = somente_legiveis(metricas._docs(db, perms, {k: v for k, v in filtros.items() if v}),
                         perms)
    tipo_id = resolver_item(db, "tipo_documental", args.get("tipo_documental"))
    if tipo_id:
        q = q.filter(Documento.tipo_documental_id == tipo_id)
    hoje = date.today()
    situacao = args.get("situacao") or "todos"
    if situacao == "atrasados":
        q = q.filter(Documento.data_real.is_(None), Documento.data_prevista.isnot(None),
                     Documento.data_prevista < hoje)
    elif situacao == "vencendo":
        q = q.filter(Documento.data_real.is_(None), Documento.data_prevista >= hoje,
                     Documento.data_prevista <= hoje + timedelta(days=metricas.DIAS_VENCENDO))
    elif situacao == "em_aprovacao":
        q = q.filter(Documento.atividade_atual_id.in_(
            db.query(Atividade.id).filter(Atividade.tipo == TipoNo.APROVACAO.value)))
    elif situacao == "entregues":
        q = q.filter(Documento.data_real.isnot(None))
    elif situacao == "pendentes":
        q = q.filter(Documento.data_real.is_(None))
    return q, filtros


def _linha_doc(d) -> dict:
    return {"id": d.id, "codigo": d.codigo, "titulo": d.nome,
            "projeto": d.projeto.nome if d.projeto else None,
            "disciplina": d.disciplina.nome if d.disciplina else None,
            "revisao": d.revisao_atual.rotulo if d.revisao_atual else None,
            "status_documental": d.status_documental,
            "atividade": d.atividade_atual.nome if d.atividade_atual else None,
            "data_prevista": d.data_prevista.isoformat() if d.data_prevista else None,
            "data_real": d.data_real.isoformat() if d.data_real else None}


def _opcoes():
    from indoc.documents.models import Documento

    return (joinedload(Documento.projeto), joinedload(Documento.disciplina),
            joinedload(Documento.revisao_atual), joinedload(Documento.atividade_atual))


def contar_documentos(db: Session, perms, args: dict) -> dict:
    from indoc.documents.models import Documento
    from indoc.hierarchy.models import Projeto
    from indoc.taxonomy.models import TaxonomyItem
    from indoc.workflow.models import Atividade

    q, _ = _base_documentos(db, perms, args)
    total = q.count()
    grupos = []
    agrupar = args.get("agrupar_por") or "nenhum"
    if agrupar != "nenhum":
        coluna, tabela, nome = {
            "disciplina": (Documento.disciplina_id, TaxonomyItem, TaxonomyItem.nome),
            "tipo_documental": (Documento.tipo_documental_id, TaxonomyItem, TaxonomyItem.nome),
            "projeto": (Documento.projeto_id, Projeto, Projeto.nome),
            "atividade": (Documento.atividade_atual_id, Atividade, Atividade.nome),
            "status_documental": (Documento.status_documental, None, None),
        }[agrupar]
        contagens = q.with_entities(coluna, func.count(Documento.id)).group_by(coluna).all()
        rotulos = {}
        if tabela is not None:
            ids = [c for c, _ in contagens if c is not None]
            rotulos = dict(db.query(tabela.id, nome).filter(tabela.id.in_(ids)).all()) if ids else {}
        grupos = sorted(({"grupo": rotulos.get(c, c) if c is not None else "(não informado)",
                          "total": n} for c, n in contagens), key=lambda g: -g["total"])
        grupos = grupos[:MAX_GRUPOS]
    return {"total": total, "situacao": args.get("situacao") or "todos",
            "agrupado_por": agrupar, "grupos": grupos}


def listar_documentos(db: Session, perms, args: dict) -> dict:
    from indoc.documents.models import Documento

    q, _ = _base_documentos(db, perms, args)
    limite = args.get("limite") or 20
    docs = q.options(*_opcoes()).order_by(Documento.data_prevista.is_(None),
                                          Documento.data_prevista, Documento.id).limit(limite).all()
    linhas = [_linha_doc(d) for d in docs]
    if (args.get("situacao") or "") == "atrasados":
        hoje = date.today()
        for linha, d in zip(linhas, docs, strict=True):
            linha["dias_de_atraso"] = (hoje - d.data_prevista).days if d.data_prevista else None
    return {"total": q.count(), "linhas": linhas, "referencias": [d.id for d in docs]}


def aguardando_aprovacao(db: Session, perms, args: dict) -> dict:
    """Documentos parados em nó de aprovação há pelo menos N dias.

    "Desde quando" é o início do prazo aberto da atividade (FASE 12); sem
    prazo, a última entrada do histórico naquela atividade; sem histórico, a
    criação do documento.
    """
    from indoc.core.time import utcnow
    from indoc.documents.models import Documento
    from indoc.workflow.models import HistoricoWorkflow
    from indoc.workflow.prazo import WorkflowDeadline

    q, _ = _base_documentos(db, perms, {**args, "situacao": "em_aprovacao"})
    docs = q.options(*_opcoes()).order_by(Documento.id).limit(2000).all()
    ids = [d.id for d in docs]
    inicio_prazo, inicio_hist = {}, {}
    if ids:
        for doc_id, ativ, quando in db.query(WorkflowDeadline.documento_id,
                                             WorkflowDeadline.atividade_id,
                                             WorkflowDeadline.iniciado_em).filter(
                WorkflowDeadline.documento_id.in_(ids), WorkflowDeadline.concluido_em.is_(None)):
            inicio_prazo[(doc_id, ativ)] = max(quando, inicio_prazo.get((doc_id, ativ), quando))
        for doc_id, ativ, quando in db.query(HistoricoWorkflow.documento_id,
                                             HistoricoWorkflow.atividade_destino_id,
                                             func.max(HistoricoWorkflow.created_at)).filter(
                HistoricoWorkflow.documento_id.in_(ids)).group_by(
                HistoricoWorkflow.documento_id, HistoricoWorkflow.atividade_destino_id):
            inicio_hist[(doc_id, ativ)] = quando
    agora = utcnow()
    minimo = args.get("dias_minimos")
    minimo = 7 if minimo is None else minimo
    linhas = []
    for d in docs:
        chave = (d.id, d.atividade_atual_id)
        desde = inicio_prazo.get(chave) or inicio_hist.get(chave) or d.created_at
        dias = (agora - desde).days if desde else None
        if dias is not None and dias >= minimo:
            linhas.append({**_linha_doc(d), "aguardando_desde": desde.isoformat(),
                           "dias_aguardando": dias})
    linhas.sort(key=lambda linha: -linha["dias_aguardando"])
    limite = args.get("limite") or 20
    return {"total": len(linhas), "dias_minimos": minimo, "linhas": linhas[:limite],
            "referencias": [linha["id"] for linha in linhas[:limite]]}


def fornecedores_com_comentarios_abertos(db: Session, perms, args: dict) -> dict:
    """Do painel de fornecedores (FASE 43): comentários ainda pendentes
    (abertos ou respondidos) nos documentos originados por cada organização."""
    from indoc.metrics import service as metricas

    filtros = {}
    projeto_id = resolver_projeto(db, perms, args.get("projeto"))
    if projeto_id:
        filtros["projeto_id"] = projeto_id
    if perms.eh_externo:
        # Externo vê só a própria organização — nem o nome das outras.
        filtros["organizacao_id"] = perms.user.organizacao_externa_id
    painel = metricas.painel_fornecedores(db, perms, filtros)
    linhas = [{"organizacao": p["organizacao"], "tipo": p["tipo"],
               "comentarios_pendentes": p["comentarios_pendentes"], "documentos": p["documentos"]}
              for p in painel if p["comentarios_pendentes"]]
    linhas.sort(key=lambda linha: -linha["comentarios_pendentes"])
    return {"total": len(linhas), "linhas": linhas}


def _periodo(args):
    from indoc.metrics import kpis

    de, ate = _data(args.get("de"), "de"), _data(args.get("ate"), "ate")
    if de and ate and de > ate:
        raise ErroFerramenta("'de' depois de 'ate'")
    return kpis.periodo(de, ate)


def consultar_kpis(db: Session, perms, args: dict) -> dict:
    from indoc.metrics import kpis

    filtros = {
        "projeto_id": resolver_projeto(db, perms, args.get("projeto")),
        "disciplina_id": resolver_item(db, "disciplina", args.get("disciplina")),
    }
    p = _periodo(args)
    resultado = kpis.calcular(db, perms, args.get("chaves") or None,
                              {k: v for k, v in filtros.items() if v}, p)
    definicoes = {k.chave: k.definicao for k in kpis.CATALOGO}
    for r in resultado:
        r["definicao"] = definicoes.get(r["chave"])
    return {"de": p.de.isoformat() if p.de else None, "ate": p.ate.isoformat(),
            "kpis": resultado}


def kpi_por_grupo(db: Session, perms, args: dict) -> dict:
    """Um KPI quebrado por disciplina ou projeto — "atraso do Projeto X por
    disciplina". Grupos só entre o que o usuário enxerga."""
    from indoc.documents.models import Documento
    from indoc.metrics import kpis
    from indoc.metrics import service as metricas

    chave = args["chave"]
    definicao = kpis.POR_CHAVE[chave]
    projeto_id = resolver_projeto(db, perms, args.get("projeto"))
    p = _periodo(args)
    agrupar = args.get("agrupar_por") or "disciplina"
    base = metricas._docs(db, perms, {"projeto_id": projeto_id} if projeto_id else {})
    if agrupar == "disciplina":
        from indoc.taxonomy.models import TaxonomyItem

        ids = [i for (i,) in base.with_entities(Documento.disciplina_id).distinct() if i]
        grupos = db.query(TaxonomyItem.id, TaxonomyItem.nome).filter(
            TaxonomyItem.id.in_(ids)).order_by(TaxonomyItem.nome).all() if ids else []
        def montar(gid):
            return {"projeto_id": projeto_id, "disciplina_id": gid}
    else:
        from indoc.hierarchy.models import Projeto

        ids = [i for (i,) in base.with_entities(Documento.projeto_id).distinct() if i]
        grupos = db.query(Projeto.id, Projeto.nome).filter(
            Projeto.id.in_(ids)).order_by(Projeto.nome).all() if ids else []
        def montar(gid):
            return {"projeto_id": gid}
    linhas = []
    for gid, nome in grupos[:MAX_GRUPOS]:
        filtros = {k: v for k, v in montar(gid).items() if v}
        ind = definicao.calcular(db, perms, filtros, p)
        linhas.append({"grupo": nome, "valor": ind.valor, "unidade": ind.unidade,
                       "amostra": ind.amostra})
    return {"kpi": chave, "nome": definicao.nome, "definicao": definicao.definicao,
            "sentido": definicao.sentido, "agrupado_por": agrupar,
            "de": p.de.isoformat() if p.de else None, "ate": p.ate.isoformat(),
            "linhas": linhas}


def listar_tarefas(db: Session, perms, args: dict) -> dict:
    from indoc.inbox import service as inbox

    r = inbox.consultar(db, perms.user, args.get("categoria") or inbox.Categoria.MINHAS,
                        limit=args.get("limite") or 20)
    itens = [{k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in i.items()}
             for i in r["itens"]]
    return {"total": r["total"], "linhas": itens,
            "referencias": [i["documento_id"] for i in itens]}


def listar_projetos(db: Session, perms, args: dict) -> dict:
    return {"linhas": [{"id": p.id, "nome": p.nome, "codigo": p.codigo}
                       for p in _projetos(db, perms)]}


def buscar_documentos(db: Session, perms, args: dict) -> dict:
    from indoc.search import service as busca

    projeto_id = resolver_projeto(db, perms, args.get("projeto"))
    limite = args.get("limite") or 10
    r = busca.busca_global(db, perms, args["texto"], ["documentos", "conteudo"],
                           projeto_id=projeto_id, limite=limite)
    vistos, linhas = set(), []
    for item in r["documentos"] + r["conteudo"]:
        if item["id"] in vistos:
            continue
        vistos.add(item["id"])
        linhas.append({k: item.get(k) for k in ("id", "codigo", "titulo", "projeto",
                                                "disciplina", "revisao", "status_documental",
                                                "trecho")})
    return {"total": len(linhas), "linhas": linhas[:limite],
            "referencias": [linha["id"] for linha in linhas[:limite]]}


def obter_documento(db: Session, perms, args: dict) -> dict:
    from indoc.documents.models import DocumentoArquivo, ValorCampo
    from indoc.documents.revisao import Revisao

    doc = resolver_documento(db, perms, args["documento"])
    revisoes = db.query(Revisao).filter(Revisao.documento_id == doc.id).order_by(Revisao.indice).all()
    campos = (db.query(ValorCampo).options(joinedload(ValorCampo.campo))
              .filter(ValorCampo.documento_id == doc.id).all())
    arquivos = db.query(DocumentoArquivo.id, DocumentoArquivo.arquivo_nome,
                        DocumentoArquivo.revisao_id).filter(
        DocumentoArquivo.documento_id == doc.id).all()
    rotulo = {r.id: r.rotulo for r in revisoes}
    return {
        **_linha_doc(doc),
        "descricao": doc.descricao,
        "tipo_documental": doc.tipo_documental.nome if doc.tipo_documental else None,
        "revisoes": [{"rotulo": r.rotulo, "indice": r.indice, "status": r.status,
                      "emitida_em": r.emitida_em.isoformat() if r.emitida_em else None}
                     for r in revisoes],
        "campos": {v.campo.nome: v.valor for v in campos if v.campo},
        "arquivos": [{"id": a, "nome": n, "revisao": rotulo.get(rid)} for a, n, rid in arquivos],
        "referencias": [doc.id],
    }


def buscar_trechos(db: Session, perms, args: dict) -> dict:
    from indoc.ai import recuperacao

    doc_id = resolver_documento(db, perms, args["documento"]).id if args.get("documento") else None
    projeto_id = resolver_projeto(db, perms, args.get("projeto"))
    fontes = recuperacao.recuperar(db, perms, args["pergunta"], k=args.get("limite") or 8,
                                   documento_id=doc_id, projeto_id=projeto_id,
                                   todas_revisoes=bool(args.get("todas_revisoes")))
    return {"total": len(fontes), "trechos": [f.publica(1500) for f in fontes],
            "referencias": sorted({f.documento_id for f in fontes})}


def comparar_revisoes(db: Session, perms, args: dict) -> dict:
    from indoc.documents import comparacao
    from indoc.documents.revisao import Revisao

    doc = resolver_documento(db, perms, args["documento"])
    revisoes = db.query(Revisao).options(joinedload(Revisao.arquivos)).filter(
        Revisao.documento_id == doc.id).all()

    def achar(valor: str):
        for r in revisoes:
            if str(r.indice) == valor or r.rotulo.upper() == valor.upper():
                return r
        raise ErroFerramenta(f"Revisão '{valor}' não encontrada neste documento")

    a, b = achar(args["revisao_a"]), achar(args["revisao_b"])
    resultado = comparacao.comparar(db, a, b, excluir_bloqueados=True)
    return {"documento": doc.codigo, "revisao_a": a.rotulo, "revisao_b": b.rotulo,
            "itens": comparacao.itens_de_mudanca(resultado), "sem_par_a": resultado["sem_par_a"],
            "sem_par_b": resultado["sem_par_b"], "referencias": [doc.id]}


# ────────────────────────── catálogo ──────────────────────────

def _p_projeto():
    return Parametro("projeto", "string", "Projeto: id, código ou nome (opcional)")


def _p_limite(padrao=20, maximo=100):
    return Parametro("limite", "integer", "Quantidade máxima de linhas", padrao=padrao,
                     minimo=1, maximo=maximo)


def _catalogo() -> dict[str, Ferramenta]:
    from indoc.inbox.service import CATEGORIAS, Categoria
    from indoc.metrics.kpis import CATALOGO

    chaves_kpi = tuple(k.chave for k in CATALOGO)
    filtros_doc = (
        _p_projeto(),
        Parametro("disciplina", "string", "Disciplina: código ou nome (ex.: mecânica)"),
        Parametro("tipo_documental", "string", "Tipo documental: código ou nome"),
        Parametro("situacao", "string", "Recorte: atrasados = previsto vencido sem entrega; "
                  "vencendo = entrega nos próximos dias; em_aprovacao = parado em nó de "
                  "aprovação", enum=SITUACOES, padrao="todos"),
    )
    lista = [
        Ferramenta("listar_projetos", "Projetos que o usuário pode ver.", listar_projetos),
        Ferramenta("buscar_documentos",
                   "Busca documentos por código, título, metadados e conteúdo do arquivo.",
                   buscar_documentos,
                   (Parametro("texto", "string", "Termos da busca", obrigatorio=True),
                    _p_projeto(), _p_limite(10, 50))),
        Ferramenta("obter_documento",
                   "Metadados completos de um documento: revisões, status, workflow, "
                   "campos e arquivos.", obter_documento,
                   (Parametro("documento", "string", "Id ou código do documento",
                              obrigatorio=True),)),
        Ferramenta("contar_documentos",
                   "Conta documentos com filtros, opcionalmente agrupando "
                   "(ex.: quantos documentos mecânicos estão atrasados).", contar_documentos,
                   (*filtros_doc,
                    Parametro("agrupar_por", "string", "Agrupamento", enum=AGRUPAMENTOS,
                              padrao="nenhum"))),
        Ferramenta("listar_documentos",
                   "Lista documentos com filtros (ex.: os atrasados de um projeto).",
                   listar_documentos, (*filtros_doc, _p_limite())),
        Ferramenta("aguardando_aprovacao",
                   "Documentos parados em aprovação há pelo menos N dias.",
                   aguardando_aprovacao,
                   (_p_projeto(),
                    Parametro("dias_minimos", "integer", "Dias mínimos aguardando", padrao=7,
                              minimo=0, maximo=3650),
                    _p_limite())),
        Ferramenta("fornecedores_com_comentarios_abertos",
                   "Fornecedores/organizações externas com comentários técnicos pendentes "
                   "nos documentos que originaram.", fornecedores_com_comentarios_abertos,
                   (_p_projeto(),)),
        Ferramenta("consultar_kpis",
                   "Valores dos KPIs documentais (turnaround, SLA, atraso médio, aderência, "
                   "backlog…) num período, com definição e amostra.", consultar_kpis,
                   (Parametro("chaves", "array", "KPIs desejados (vazio = todos)",
                              enum=chaves_kpi),
                    _p_projeto(),
                    Parametro("disciplina", "string", "Disciplina: código ou nome"),
                    Parametro("de", "string", "Início do período AAAA-MM-DD"),
                    Parametro("ate", "string", "Fim do período AAAA-MM-DD (padrão: hoje)"))),
        Ferramenta("kpi_por_grupo",
                   "Um KPI quebrado por disciplina ou por projeto "
                   "(ex.: atraso médio do Projeto X por disciplina).", kpi_por_grupo,
                   (Parametro("chave", "string", "KPI", obrigatorio=True, enum=chaves_kpi),
                    Parametro("agrupar_por", "string", "Agrupamento",
                              enum=("disciplina", "projeto"), padrao="disciplina"),
                    _p_projeto(),
                    Parametro("de", "string", "Início do período AAAA-MM-DD"),
                    Parametro("ate", "string", "Fim do período AAAA-MM-DD"))),
        Ferramenta("listar_tarefas", "Tarefas da caixa de entrada do usuário.", listar_tarefas,
                   (Parametro("categoria", "string", "Aba da caixa de entrada",
                              enum=CATEGORIAS, padrao=Categoria.MINHAS.value),
                    _p_limite())),
        Ferramenta("buscar_trechos",
                   "Trechos do CONTEÚDO dos documentos mais relevantes para uma pergunta, "
                   "com documento, revisão e arquivo de origem (recuperação do RAG).",
                   buscar_trechos,
                   (Parametro("pergunta", "string", "Pergunta ou termos", obrigatorio=True),
                    Parametro("documento", "string", "Restringe a um documento (id ou código)"),
                    _p_projeto(),
                    Parametro("todas_revisoes", "boolean",
                              "Incluir revisões antigas (padrão: só a atual)", padrao=False),
                    _p_limite(8, 20)), planejador=False),
        Ferramenta("comparar_revisoes",
                   "Diferenças de texto entre duas revisões de um documento "
                   "(adicionado, removido, alterado), com arquivo e linha.", comparar_revisoes,
                   (Parametro("documento", "string", "Id ou código", obrigatorio=True),
                    Parametro("revisao_a", "string", "Rótulo ou índice da revisão base",
                              obrigatorio=True),
                    Parametro("revisao_b", "string", "Rótulo ou índice da revisão nova",
                              obrigatorio=True)), planejador=False),
    ]
    return {f.nome: f for f in lista}


_CACHE: dict[str, Ferramenta] = {}


def catalogo() -> dict[str, Ferramenta]:
    if not _CACHE:
        _CACHE.update(_catalogo())
    return _CACHE


def executar(db: Session, perms, nome: str, argumentos: Optional[dict]) -> dict:
    f = catalogo().get(nome)
    if f is None:
        raise ErroFerramenta(f"Ferramenta '{nome}' não existe")
    return f.executar(db, perms, f.validar(argumentos))


__all__ = ["ErroFerramenta", "Ferramenta", "Parametro", "catalogo", "executar",
           "itens_taxonomia", "resolver_documento", "resolver_item", "resolver_projeto"]
