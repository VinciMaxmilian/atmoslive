"""Planejador por regras (FASES 75 e 79) — a pergunta vira UMA ferramenta.

Com provedor de linguagem configurado, quem escolhe a ferramenta é o modelo
(`prompts.SISTEMA_PLANEJADOR`). Sem ele (`IA_PROVIDER=local`) — e nos testes —
estas regras cobrem as perguntas do plano:

- "Quantos documentos mecânicos estão atrasados?" → `contar_documentos`
- "Quais fornecedores possuem comentários abertos?" → `fornecedores_com_comentarios_abertos`
- "Quais documentos aguardam aprovação há mais de 7 dias?" → `aguardando_aprovacao`
- "Mostre atraso documental do Projeto X por disciplina." → `kpi_por_grupo`

Nos dois casos a saída é a mesma coisa: nome de ferramenta do catálogo e
argumentos, que `ferramentas.executar` valida. A regra não tem acesso ao
banco além de resolver nomes — e resolve só entre o que o usuário enxerga.
"""
import re

from sqlalchemy.orm import Session

from indoc.ai import ferramentas, texto

# Ordem importa: o primeiro que casar vence ("atraso médio" antes de "atraso").
PALAVRAS_KPI = (
    ("ciclo de aprovacao", "ciclo_aprovacao"),
    ("primeira submissao", "primeira_submissao"),
    ("revisoes por documento", "revisoes_por_documento"),
    ("turnaround", "turnaround"),
    ("sla", "sla"),
    ("atraso medio", "atraso_medio"),
    ("atraso", "atraso_medio"),
    ("aderencia", "aderencia"),
    ("planejado", "aderencia"),
    ("backlog", "backlog"),
)
SITUACOES = (
    ("atrasad", "atrasados"),
    ("vencend", "vencendo"),
    ("vence", "vencendo"),
    ("em aprovacao", "em_aprovacao"),
    ("entregue", "entregues"),
    ("pendente", "pendentes"),
)
_DIAS = re.compile(r"(\d{1,4})\s*dias?")


def _contem(frase: str, termo: str) -> bool:
    return re.search(rf"\b{re.escape(termo)}", frase) is not None


def _projeto(db: Session, perms, q: str):
    """Nome ou código de projeto legível citado na pergunta."""
    melhor = None
    for p in ferramentas._projetos(db, perms):
        for rotulo in (p.nome, p.codigo):
            n = texto.normalizar(rotulo)
            if n and len(n) >= 3 and _contem(q, n) and (melhor is None or len(n) > melhor[1]):
                melhor = (p.id, len(n))
    return str(melhor[0]) if melhor else None


def _item(db: Session, slug: str, q: str):
    """Item de taxonomia citado: "mecânicos" acha "Mecânica" pela raiz."""
    palavras = set(re.findall(r"[a-z0-9]+", q))
    for i in ferramentas.itens_taxonomia(db, slug):
        nome = texto.normalizar(i.nome)
        if nome and _contem(q, nome):
            return str(i.id)
        raiz = nome[:5]
        if len(raiz) >= 5 and any(p.startswith(raiz) for p in palavras):
            return str(i.id)
    return None


def planejar(db: Session, perms, pergunta: str, somente_kpi: bool = False):
    """(nome_da_ferramenta, argumentos) ou None (vai para o RAG)."""
    q = texto.normalizar(pergunta)
    projeto = _projeto(db, perms, q)
    base = {"projeto": projeto} if projeto else {}
    por = ("disciplina" if "por disciplina" in q else
           "projeto" if "por projeto" in q else None)

    kpi = next((chave for termo, chave in PALAVRAS_KPI
                if _contem(q, termo) and not _contem(q, "atrasad")), None)
    if kpi is None and somente_kpi and _contem(q, "atrasad"):
        kpi = "atraso_medio"
    if kpi and por:
        return "kpi_por_grupo", {**base, "chave": kpi, "agrupar_por": por}
    if kpi or _contem(q, "indicador") or _contem(q, "kpi"):
        args = dict(base)
        if kpi:
            args["chaves"] = [kpi]
        disciplina = _item(db, "disciplina", q)
        if disciplina:
            args["disciplina"] = disciplina
        return "consultar_kpis", args
    if somente_kpi:
        return "consultar_kpis", dict(base)

    if (_contem(q, "aguard") or _contem(q, "parad")) and _contem(q, "aprova"):
        dias = _DIAS.search(q)
        return "aguardando_aprovacao", {**base, "dias_minimos": int(dias.group(1)) if dias else 7}
    if _contem(q, "fornecedor") and _contem(q, "coment"):
        return "fornecedores_com_comentarios_abertos", base
    if _contem(q, "tarefa") or "minha caixa" in q or "caixa de entrada" in q:
        return "listar_tarefas", {}

    situacao = next((s for termo, s in SITUACOES if _contem(q, termo)), None)
    filtros = dict(base)
    if situacao:
        filtros["situacao"] = situacao
    disciplina = _item(db, "disciplina", q)
    if disciplina:
        filtros["disciplina"] = disciplina
    tipo = _item(db, "tipo_documental", q)
    if tipo:
        filtros["tipo_documental"] = tipo
    if any(_contem(q, t) for t in ("quantos", "quantas", "numero de", "total de")):
        if por:
            filtros["agrupar_por"] = por
        return "contar_documentos", filtros
    if situacao and any(_contem(q, t) for t in ("quais", "liste", "listar", "mostre", "lista")):
        return "listar_documentos", filtros
    return None


__all__ = ["planejar"]
