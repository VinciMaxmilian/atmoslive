"""AIService — o único lugar que fala com modelo de linguagem (FASE 71).

Router nenhum chama provedor. Tudo passa por aqui, e é aqui que ficam as
quatro garantias que valem para TODA operação de IA:

1. **disponibilidade** — sem provedor (`IA_PROVIDER=nenhum`) ou sem chave, a
   operação levanta `IAIndisponivel` (503 com o motivo) antes de qualquer
   trabalho;
2. **limite** — tamanho da pergunta (`IA_MAX_PERGUNTA_CARACTERES`) e
   operações por usuário e hora (`IA_LIMITE_POR_HORA`);
3. **ACL antes do modelo** — o contexto vem de `recuperacao` e de
   `ferramentas`, que só devolvem o que o usuário pode ler (FASE 73);
4. **auditoria** — cada uso grava `Action.IA` com operação, provedor, modelo,
   tokens, documentos usados como fonte e a pergunta (hash, ou o texto com
   `IA_AUDITAR_TEXTO`).

## Rotas de resposta do chat (FASES 74 e 75)

    pergunta → planejador ─┬─ ferramenta estruturada → banco (ACL) → resposta + consulta
                           └─ "documentos" → RAG (ACL) → resposta citando [F#]

Pergunta presa a um documento (`documento_id`) vai sempre pelo RAG. O
planejador é o modelo (JSON com nome da ferramenta e argumentos) ou, no
provedor `local`, as regras de `planejador.py`. Em nenhum caso o modelo
escreve consulta: escolhe do catálogo, e os argumentos são validados.

Sem trecho recuperado não há resposta factual: o serviço responde que não
encontrou referência SEM chamar o modelo (FASE 74).
"""
import hashlib
import logging
import re
import time
from datetime import timedelta
from types import SimpleNamespace

from sqlalchemy import func
from sqlalchemy.orm import Session

import config
from indoc.ai import (
    ferramentas,
    guias,
    planejador,
    prompts,
    provedores,
    recuperacao,
    sugestoes,
    texto,
)
from indoc.ai.models import SugestaoIA
from indoc.ai.provedores import ErroProvedor, IAIndisponivel
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.core.time import utcnow
from indoc.permissions.constants import Permission

logger = logging.getLogger("indoc.ai")

ENTIDADE_USO = "ia"
MAX_HISTORICO = 6
SEM_REFERENCIA = ("Não encontrei, nos documentos que você pode acessar, referência para "
                  "responder a esta pergunta. Tente citar o código do documento, um termo "
                  "técnico ou a tag do equipamento.")
AVISO_EXTRATIVO = ("Modo extrativo (sem modelo de linguagem): trechos mais relevantes "
                   "dos documentos que você pode acessar.")
FERRAMENTAS_KPI = ("consultar_kpis", "kpi_por_grupo")
_REF = re.compile(r"\[([FG]\d+)\]")
_REF_MUDANCA = re.compile(r"\[(M\d+)\]")
# Pergunta sobre como usar o Indoc (respondida pelos guias da documentação).
_PERGUNTA_DE_USO = re.compile(
    r"^\s*(como\b|onde\b|o que (é|e|significa)\b|para que serve|qual a diferen[cç]a|"
    r"(é|e) poss[ií]vel|posso\b|consigo\b|preciso\b|quem pode\b)", re.IGNORECASE)


class EntradaInvalida(ValueError):
    """Pergunta vazia ou grande demais. Vira 400/413."""

    def __init__(self, mensagem: str, status: int = 400):
        super().__init__(mensagem)
        self.status = status


class LimiteExcedido(Exception):
    """Cota de operações por hora esgotada. Vira 429."""


class NaoEncontrado(LookupError):
    """Inexistente OU sem permissão — a mesma resposta para os dois."""


def _sha256(valor: str) -> str:
    return hashlib.sha256(valor.encode("utf-8")).hexdigest()


def status() -> dict:
    """O que está ligado nesta instalação. Não revela chave nem URL interna."""
    llm, emb = provedores.provedor(), provedores.embedding()
    motivo = llm.motivo_indisponivel()
    return {
        "disponivel": motivo is None,
        "motivo": motivo,
        "provedor": llm.nome,
        "modelo": llm.modelo or None,
        "extrativo": llm.deterministico,
        "embedding": {"provedor": emb.nome, "modelo": emb.modelo or None,
                      "disponivel": emb.disponivel()},
        "recuperacao": "hibrida" if emb.disponivel() else "lexical",
        "limites": {"pergunta_caracteres": config.IA_MAX_PERGUNTA_CARACTERES,
                    "operacoes_por_hora": config.IA_LIMITE_POR_HORA},
        "sugerir_no_upload": config.IA_SUGERIR_NO_UPLOAD,
        "autoaplicar_campos": list(config.IA_AUTOAPLICAR_CAMPOS),
        "mcp_habilitado": config.MCP_HABILITADO,
    }


class AIService:
    def __init__(self, db: Session, perms, llm: provedores.ProvedorLLM | None = None,
                 canal: str = "web", session_id: int | None = None):
        self.db = db
        self.perms = perms
        self.llm = llm or provedores.provedor()
        self.canal = canal
        self.session_id = session_id

    # ────────────────────────── guardas ──────────────────────────

    def _exigir_disponivel(self) -> None:
        motivo = self.llm.motivo_indisponivel()
        if motivo:
            raise IAIndisponivel(motivo)

    def _limitar(self) -> None:
        from indoc.audit.models import AuditLog

        limite = config.IA_LIMITE_POR_HORA
        if limite <= 0:
            return
        desde = utcnow() - timedelta(hours=1)
        usados = self.db.query(func.count(AuditLog.id)).filter(
            AuditLog.user_id == self.perms.user.id, AuditLog.action == Action.IA.value,
            AuditLog.entity_type == ENTIDADE_USO, AuditLog.timestamp >= desde).scalar()
        if usados >= limite:
            raise LimiteExcedido(f"Limite de {limite} operações de IA por hora atingido. "
                                 "Tente novamente mais tarde.")

    def _pergunta(self, pergunta: str | None) -> str:
        pergunta = (pergunta or "").strip()
        if not pergunta:
            raise EntradaInvalida("Escreva a pergunta")
        if len(pergunta) > config.IA_MAX_PERGUNTA_CARACTERES:
            raise EntradaInvalida(
                f"Pergunta com mais de {config.IA_MAX_PERGUNTA_CARACTERES} caracteres", 413)
        return pergunta

    def _preparar(self, pergunta: str | None = None) -> str | None:
        p = self._pergunta(pergunta) if pergunta is not None else None
        self._exigir_disponivel()
        self._limitar()
        return p

    def _documento(self, documento_id):
        try:
            return ferramentas.resolver_documento(self.db, self.perms, str(documento_id))
        except ferramentas.ErroFerramenta:
            raise NaoEncontrado("Documento não encontrado") from None

    def _projeto(self, projeto_id: int | None) -> None:
        if projeto_id is None:
            return
        legiveis = self.perms.projetos_legiveis(Permission.READ)
        if legiveis is not None and projeto_id not in legiveis:
            raise NaoEncontrado("Projeto não encontrado")

    def _gerar(self, sistema: str, mensagens: list[dict], max_tokens: int | None = None):
        return self.llm.gerar(sistema, mensagens, max_tokens)

    def _auditar(self, operacao: str, *, inicio: float, pergunta: str | None = None,
                 fontes=(), documento_id: int | None = None, projeto_id: int | None = None,
                 uso: dict | None = None, extra: dict | None = None) -> None:
        meta: dict = {"operacao": operacao, "canal": self.canal, "provedor": self.llm.nome,
                      "modelo": self.llm.modelo or None,
                      "duracao_ms": int((time.monotonic() - inicio) * 1000)}
        if uso:
            meta.update({k: v for k, v in uso.items() if v is not None})
        if pergunta is not None:
            meta["pergunta_sha256"] = _sha256(pergunta)
            meta["pergunta_tamanho"] = len(pergunta)
            if config.IA_AUDITAR_TEXTO:
                meta["pergunta"] = pergunta
        docs = sorted({f.documento_id for f in fontes if f.documento_id})
        if docs:
            meta["documentos_fonte"] = docs[:50]
        paginas = sorted({f.url for f in fontes if getattr(f, "url", None)})
        if paginas:
            meta["guias_fonte"] = paginas[:20]
        trechos = [f.trecho_id for f in fontes if getattr(f, "trecho_id", None)]
        if trechos:
            meta["trechos"] = trechos[:50]
        if extra:
            meta.update(extra)
        registrar(self.db, Action.IA, user=self.perms.user, session_id=self.session_id,
                  entity_type=ENTIDADE_USO, document_id=documento_id, project_id=projeto_id,
                  metadata=meta)

    @staticmethod
    def _uso(resposta) -> dict:
        if resposta is None:
            return {}
        return {"modelo": resposta.modelo, "tokens_entrada": resposta.tokens_entrada,
                "tokens_saida": resposta.tokens_saida}

    # ────────────────────────── chat (FASES 74 e 75) ──────────────────────────

    def perguntar(self, pergunta: str, documento_id: int | None = None,
                  projeto_id: int | None = None, historico: list[dict] | None = None) -> dict:
        pergunta = self._preparar(pergunta)
        inicio = time.monotonic()
        if documento_id is not None:
            self._documento(documento_id)
        self._projeto(projeto_id)

        plano = None
        # "Como aprovo um documento?" é pergunta de USO do sistema: vai para os
        # guias, não para o planejador — que a leria como "liste as tarefas".
        uso_do_sistema = (documento_id is None and _PERGUNTA_DE_USO.search(pergunta)
                          and guias.buscar(self.perms, pergunta, k=1))
        if documento_id is None and not uso_do_sistema:
            plano = self._planejar(pergunta, projeto_id)
        if plano is not None:
            saida = self._estruturado(pergunta, *plano)
        else:
            saida = self._documental(pergunta, documento_id, projeto_id, historico)
        self._auditar("chat", inicio=inicio, pergunta=pergunta, fontes=saida.pop("_fontes"),
                      documento_id=documento_id, projeto_id=projeto_id, uso=saida.pop("_uso"),
                      extra={"rota": saida["tipo"],
                             **({"ferramenta": saida["consulta"]["ferramenta"]}
                                if saida.get("consulta") else {})})
        return saida

    def _planejar(self, pergunta: str, projeto_id: int | None,
                  permitidas: tuple[str, ...] | None = None):
        """(ferramenta, argumentos, uso) ou None para o RAG."""
        catalogo = ferramentas.catalogo()
        if self.llm.deterministico:
            plano = planejador.planejar(self.db, self.perms, pergunta,
                                        somente_kpi=permitidas == FERRAMENTAS_KPI)
            if plano is None:
                return None
            nome, args, uso = plano[0], plano[1], {}
        else:
            opcoes = [f for f in catalogo.values()
                      if (f.nome in permitidas if permitidas else f.planejador)]
            r = self._gerar(prompts.SISTEMA_PLANEJADOR,
                            [{"role": "user",
                              "content": prompts.mensagem_planejador(opcoes, pergunta)}],
                            max_tokens=800)
            dados = prompts.extrair_json(r.texto) or {}
            nome, args = dados.get("ferramenta"), dados.get("argumentos") or {}
            uso = {"tokens_planejador": (r.tokens_entrada or 0) + (r.tokens_saida or 0)}
            if not isinstance(args, dict):
                args = {}
            if nome not in {f.nome for f in opcoes}:
                if permitidas:
                    nome, args = permitidas[0], {}
                else:
                    return None
        if projeto_id is not None and "projeto" in {p.nome for p in catalogo[nome].parametros}:
            args.setdefault("projeto", str(projeto_id))
        return nome, args, uso

    def _estruturado(self, pergunta: str, nome: str, args: dict, uso: dict,
                     sistema: str = prompts.SISTEMA_DADOS) -> dict:
        try:
            validados = ferramentas.catalogo()[nome].validar(args)
            resultado = ferramentas.executar(self.db, self.perms, nome, validados)
        except ferramentas.ErroFerramenta as e:
            return {"tipo": "estruturada", "resposta": f"Não consegui consultar: {e}",
                    "fontes": [], "consulta": {"ferramenta": nome, "argumentos": args,
                                               "erro": str(e)},
                    "provedor": self.llm.nome, "modelo": self.llm.modelo or None,
                    "_fontes": [], "_uso": uso}
        fontes = self._fontes_registro(resultado.get("referencias") or [])
        if self.llm.deterministico:
            resposta, uso_resposta = texto_de_dados(nome, resultado), {}
        else:
            r = self._gerar(sistema, [{"role": "user", "content": prompts.mensagem_dados(
                pergunta, nome, validados, resultado)}])
            resposta, uso_resposta = r.texto, self._uso(r)
        return {"tipo": "estruturada", "resposta": resposta, "fontes": [f.publica() for f in fontes],
                "consulta": {"ferramenta": nome, "argumentos": validados, "resultado": resultado},
                "provedor": self.llm.nome, "modelo": uso_resposta.get("modelo") or self.llm.modelo or None,
                "_fontes": fontes, "_uso": {**uso, **uso_resposta}}

    def _fontes_registro(self, ids: list[int]) -> list[recuperacao.Fonte]:
        """Documentos citados por uma consulta — já filtrados pela ferramenta,
        conferidos de novo aqui (defesa em profundidade, custo de um IN)."""
        from indoc.documents.models import Documento

        ids = list(dict.fromkeys(i for i in ids if isinstance(i, int)))[:50]
        if not ids:
            return []
        legiveis = self.perms.legiveis(ids, Permission.READ)
        docs = {d.id: d for d in self.db.query(Documento).filter(
            Documento.id.in_(legiveis)).all()} if legiveis else {}
        saida = []
        for i in ids:
            d = docs.get(i)
            if d is not None:
                saida.append(recuperacao.Fonte(
                    tipo="registro", documento_id=d.id, codigo=d.codigo, titulo=d.nome,
                    texto="", projeto_id=d.projeto_id, ref=f"D{len(saida) + 1}"))
        return saida

    def _historico(self, historico: list[dict] | None) -> list[dict]:
        """Turnos anteriores (do cliente), alternados e começando pelo usuário."""
        msgs: list[dict] = []
        for turno in (historico or [])[-MAX_HISTORICO:]:
            papel = {"usuario": "user", "assistente": "assistant"}.get(str(turno.get("papel")))
            conteudo = texto.cortar(str(turno.get("texto") or ""), config.IA_MAX_PERGUNTA_CARACTERES)
            if papel is None or not conteudo.strip():
                continue
            if (not msgs and papel != "user") or (msgs and msgs[-1]["role"] == papel):
                continue
            msgs.append({"role": papel, "content": prompts.sanear(conteudo)})
        if msgs and msgs[-1]["role"] == "user":
            msgs.pop()
        return msgs

    def _documental(self, pergunta: str, documento_id: int | None, projeto_id: int | None,
                    historico: list[dict] | None) -> dict:
        fontes = recuperacao.contexto(self.db, self.perms, pergunta, documento_id, projeto_id)
        # Guias do sistema ("como faço X?") entram na conversa geral, nunca na
        # pergunta sobre um documento específico. O público de cada página é
        # filtrado pelo perfil de quem pergunta (ver indoc/ai/guias.py).
        if documento_id is None:
            fontes = fontes + [
                recuperacao.Fonte(tipo="guia", documento_id=0, codigo=f"Guia {g.caminho}",
                                  titulo=g.titulo, texto=g.texto, url=g.url, ref=f"G{i}")
                for i, g in enumerate(guias.buscar(self.perms, pergunta), 1)]
        base = {"tipo": "documental", "consulta": None, "provedor": self.llm.nome,
                "modelo": self.llm.modelo or None}
        if not fontes:
            return {**base, "tipo": "sem_referencia", "resposta": SEM_REFERENCIA, "fontes": [],
                    "_fontes": [], "_uso": {}}
        if self.llm.deterministico:
            resposta, uso = extrativo(pergunta, fontes), {}
        else:
            msgs = self._historico(historico) + [
                {"role": "user", "content": prompts.mensagem_chat(fontes, pergunta)}]
            r = self._gerar(prompts.SISTEMA_CHAT, msgs)
            resposta, uso = r.texto, self._uso(r)
            base["modelo"] = r.modelo
        citadas = set(_REF.findall(resposta))
        publicas = [{**f.publica(), "citada": f.ref in citadas} for f in fontes]
        return {**base, "resposta": resposta, "fontes": publicas, "citou": bool(citadas),
                "_fontes": fontes, "_uso": uso}

    # ────────────────────────── resumo (FASE 74) ──────────────────────────

    def resumir(self, documento_id: int) -> dict:
        self._preparar()
        inicio = time.monotonic()
        doc = self._documento(documento_id)
        fichas = recuperacao.fichas(self.db, self.perms, "", doc.id)
        trechos = recuperacao.recuperar(self.db, self.perms, "", documento_id=doc.id,
                                        ordem_do_texto=True, k=60)
        fontes = _no_orcamento(fichas + trechos)
        uso: dict = {}
        if not trechos:
            resposta = ("Este documento não tem texto extraído e indexado para resumir "
                        "(arquivo sem texto, bloqueado ou ainda em processamento). "
                        "Abaixo, a ficha do documento.")
        elif self.llm.deterministico:
            resposta = resumo_extrativo(fontes)
        else:
            r = self._gerar(prompts.SISTEMA_RESUMO,
                            [{"role": "user", "content": prompts.mensagem_resumo(fontes)}])
            resposta, uso = r.texto, self._uso(r)
        citadas = set(_REF.findall(resposta))
        self._auditar("resumo", inicio=inicio, fontes=fontes, documento_id=doc.id,
                      projeto_id=doc.projeto_id, uso=uso)
        return {"documento_id": doc.id, "codigo": doc.codigo, "resposta": resposta,
                "fontes": [{**f.publica(), "citada": f.ref in citadas} for f in fontes],
                "provedor": self.llm.nome, "modelo": uso.get("modelo") or self.llm.modelo or None}

    # ────────────────────────── comparação (FASE 76) ──────────────────────────

    def comparar(self, documento_id: int, revisao_a: int, revisao_b: int) -> dict:
        from sqlalchemy.orm import joinedload

        from indoc.documents import comparacao
        from indoc.documents.revisao import Revisao

        self._preparar()
        inicio = time.monotonic()
        doc = self._documento(documento_id)
        revisoes = {r.indice: r for r in self.db.query(Revisao).options(
            joinedload(Revisao.arquivos)).filter(
            Revisao.documento_id == doc.id, Revisao.indice.in_([revisao_a, revisao_b])).all()}
        if revisao_a not in revisoes or revisao_b not in revisoes:
            raise NaoEncontrado("Revisão não encontrada neste documento")
        ra, rb = revisoes[revisao_a], revisoes[revisao_b]
        resultado = comparacao.comparar(self.db, ra, rb, excluir_bloqueados=True)
        itens = comparacao.itens_de_mudanca(resultado)
        grupos = {"adicionado": [], "removido": [], "alterado": []}
        for i in itens:
            grupos[i["tipo"]].append(i)

        uso: dict = {}
        if not itens:
            sem_texto = [p for p in resultado["pares"] if p["situacao"] == "sem_texto"]
            resposta = ("Não há diferença de texto entre as revisões comparadas." if not sem_texto
                        else "Sem texto extraído em parte dos arquivos: não foi possível "
                             "comparar o conteúdo deles.")
        elif self.llm.deterministico:
            resposta = resumo_mudancas(grupos)
        else:
            r = self._gerar(prompts.SISTEMA_COMPARACAO, [{"role": "user", "content":
                            prompts.mensagem_comparacao(doc.codigo, ra.rotulo, rb.rotulo, itens)}])
            resposta, uso = r.texto, self._uso(r)
        citadas = set(_REF_MUDANCA.findall(resposta))
        self._auditar("comparacao", inicio=inicio, documento_id=doc.id, projeto_id=doc.projeto_id,
                      uso=uso, extra={"revisao_a": revisao_a, "revisao_b": revisao_b,
                                      "mudancas": len(itens)})
        return {
            "documento_id": doc.id, "codigo": doc.codigo,
            "revisao_a": ra.rotulo, "revisao_b": rb.rotulo, "resposta": resposta,
            "itens": [{**i, "citada": i["ref"] in citadas} for i in itens],
            "totais": {k: len(v) for k, v in grupos.items()},
            "pares": [{k: p.get(k) for k in ("arquivo_a", "arquivo_b", "situacao",
                                             "linhas_adicionadas", "linhas_removidas", "truncado")}
                      for p in resultado["pares"]],
            "sem_par_a": resultado["sem_par_a"], "sem_par_b": resultado["sem_par_b"],
            "provedor": self.llm.nome, "modelo": uso.get("modelo") or self.llm.modelo or None,
        }

    # ────────────────────────── indicadores (FASE 79) ──────────────────────────

    def indicadores(self, pergunta: str, projeto_id: int | None = None) -> dict:
        pergunta = self._preparar(pergunta)
        inicio = time.monotonic()
        self._projeto(projeto_id)
        nome, args, uso = self._planejar(pergunta, projeto_id, permitidas=FERRAMENTAS_KPI)
        saida = self._estruturado(pergunta, nome, args, uso, sistema=prompts.SISTEMA_INDICADORES)
        if self.llm.deterministico and saida.get("consulta", {}).get("resultado"):
            saida["resposta"] = leitura_kpis(nome, saida["consulta"]["resultado"])
        self._auditar("indicadores", inicio=inicio, pergunta=pergunta, fontes=saida.pop("_fontes"),
                      projeto_id=projeto_id, uso=saida.pop("_uso"), extra={"ferramenta": nome})
        return saida

    # ────────────────────────── sugestões (FASES 77 e 78) ──────────────────────────

    def sugerir(self, documento_id: int) -> list[dict]:
        self._preparar()
        inicio = time.monotonic()
        doc = self._documento(documento_id)
        novas, uso = sugestoes.gerar(self.db, self.perms, doc, self.llm, self.perms.user.id)
        self._auditar("sugestao", inicio=inicio, documento_id=doc.id, projeto_id=doc.projeto_id,
                      uso=uso, extra={"campos": [s.campo for s in novas]})
        return [sugestoes.como_dict(s) for s in novas]

    def listar_sugestoes(self, documento_id: int, todas: bool = False) -> list[dict]:
        doc = self._documento(documento_id)
        q = self.db.query(SugestaoIA).filter(SugestaoIA.documento_id == doc.id)
        if not todas:
            q = q.filter(SugestaoIA.status == "pendente")
        return [sugestoes.como_dict(s) for s in q.order_by(SugestaoIA.id.desc()).limit(200)]

    def decidir(self, sugestao_id: int, aceitar: bool, observacao: str | None = None) -> dict:
        from indoc.permissions.service import documento as rec_documento

        s = self.db.query(SugestaoIA).filter(SugestaoIA.id == sugestao_id).first()
        if s is None:
            raise NaoEncontrado("Sugestão não encontrada")
        self._documento(s.documento_id)             # 404 para quem não lê o documento
        self.perms.exigir(Permission.MANAGE_METADATA, rec_documento(s.documento_id))
        return sugestoes.como_dict(sugestoes.decidir(self.db, self.perms, s, aceitar, observacao))


# ────────────────────────── sem modelo: respostas extrativas ──────────────────────────

def _no_orcamento(fontes: list) -> list:
    orcamento, saida = config.IA_MAX_CONTEXTO_CARACTERES, []
    for f in fontes:
        if orcamento - len(f.texto) < 0 and saida:
            break
        orcamento -= len(f.texto)
        saida.append(f)
    for i, f in enumerate(saida, 1):
        f.ref = f"F{i}"
    return saida


def _frases(conteudo: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.;!?])\s+|\n", conteudo or "") if s.strip()]


def extrativo(pergunta: str, fontes: list) -> str:
    """A frase de cada fonte que mais compartilha termos com a pergunta."""
    termos = set(texto.tokens(pergunta))
    linhas = []
    for f in fontes[:5]:
        frases = _frases(f.texto)
        if not frases:
            continue
        pontos = [(len(termos & set(texto.tokens(s))), s) for s in frases]
        melhor, frase = max(pontos, key=lambda par: par[0])
        if melhor == 0 and linhas:
            continue
        rotulo = f"{f.codigo}" + (f" rev. {f.revisao}" if f.revisao else "")
        linhas.append(f"- {rotulo}: \"{texto.cortar(frase, 300)}\" [{f.ref}]")
    return AVISO_EXTRATIVO + "\n" + "\n".join(linhas)


def resumo_extrativo(fontes: list) -> str:
    linhas = ["Resumo extrativo (sem modelo de linguagem):"]
    for f in fontes:
        if f.tipo == "ficha":
            for linha in f.texto.splitlines()[:4]:
                linhas.append(f"- {linha} [{f.ref}]")
    trechos = [f for f in fontes if f.tipo == "trecho"]
    for f in trechos[:6]:
        frases = _frases(f.texto)
        if frases:
            linhas.append(f"- {texto.cortar(frases[0], 240)} [{f.ref}]")
    return "\n".join(linhas)


def resumo_mudancas(grupos: dict) -> str:
    nomes = {"adicionado": "Adicionado", "removido": "Removido", "alterado": "Alterado"}
    linhas = [f"{sum(len(v) for v in grupos.values())} mudança(s): "
              + ", ".join(f"{len(grupos[k])} {k}(s)" for k in nomes)]
    for chave, titulo in nomes.items():
        if not grupos[chave]:
            continue
        linhas.append(f"\n{titulo}:")
        for i in grupos[chave][:10]:
            trecho = i["para"] if chave != "removido" else i["de"]
            if chave == "alterado":
                trecho = f"{texto.cortar(i['de'], 120)} → {texto.cortar(i['para'], 120)}"
            linhas.append(f"- {texto.cortar(trecho, 260)} [{i['ref']}]")
        if len(grupos[chave]) > 10:
            linhas.append(f"- … e mais {len(grupos[chave]) - 10}")
    return "\n".join(linhas)


def _num(valor, unidade: str = "") -> str:
    if valor is None:
        return "sem amostra"
    v = f"{valor:.1f}".rstrip("0").rstrip(".") if isinstance(valor, float) else str(valor)
    return f"{v} {unidade}".strip()


def texto_de_dados(nome: str, r: dict) -> str:
    """Resultado de ferramenta em texto, sem modelo."""
    if nome == "contar_documentos":
        linhas = [f"Total: {r['total']} documento(s)"
                  + (f" ({r['situacao']})" if r.get("situacao") not in (None, "todos") else "") + "."]
        linhas += [f"- {g['grupo']}: {g['total']}" for g in r.get("grupos") or []]
        return "\n".join(linhas)
    if nome in ("listar_documentos", "aguardando_aprovacao", "buscar_documentos"):
        linhas = [f"{r['total']} documento(s)."]
        for d in r.get("linhas", [])[:15]:
            extra = (f" — {d['dias_aguardando']} dia(s) aguardando" if "dias_aguardando" in d
                     else f" — {d['dias_de_atraso']} dia(s) de atraso" if d.get("dias_de_atraso")
                     else "")
            linhas.append(f"- {d.get('codigo')}: {d.get('titulo')}{extra}")
        return "\n".join(linhas)
    if nome == "fornecedores_com_comentarios_abertos":
        if not r["linhas"]:
            return "Nenhuma organização com comentários pendentes."
        return "\n".join([f"{r['total']} organização(ões) com comentários pendentes:"]
                         + [f"- {x['organizacao']}: {x['comentarios_pendentes']} comentário(s) "
                            f"em {x['documentos']} documento(s)" for x in r["linhas"]])
    if nome in FERRAMENTAS_KPI:
        return leitura_kpis(nome, r)
    if nome == "listar_tarefas":
        return "\n".join([f"{r['total']} tarefa(s)."]
                         + [f"- {i.get('codigo')}: {i.get('nome')} ({i.get('atividade')})"
                            for i in r.get("linhas", [])[:15]])
    if nome == "listar_projetos":
        return "\n".join(f"- {p['nome']}" for p in r.get("linhas", []))
    return texto.cortar(str(r), 2000)


def leitura_kpis(nome: str, r: dict) -> str:
    """Leitura dos KPIs sem modelo: valor, amostra e sentido (FASE 79)."""
    periodo = f"Período: {r.get('de') or 'início'} a {r.get('ate')}."
    if nome == "kpi_por_grupo":
        linhas = [f"{r['nome']} por {r['agrupado_por']}. {periodo}", r.get("definicao") or ""]
        validos = [x for x in r["linhas"] if x["valor"] is not None]
        for x in r["linhas"]:
            linhas.append(f"- {x['grupo']}: {_num(x['valor'], x.get('unidade') or '')}"
                          f" (amostra {x.get('amostra') or 0})")
        if validos:
            pior = (max if r.get("sentido") == "menor_melhor" else min)(validos, key=lambda x: x["valor"])
            if r.get("sentido") in ("menor_melhor", "maior_melhor") and len(validos) > 1:
                linhas.append(f"Ponto de atenção: {pior['grupo']} "
                              f"({_num(pior['valor'], pior.get('unidade') or '')}).")
        else:
            linhas.append("Nenhum grupo tem amostra no período.")
        return "\n".join(x for x in linhas if x)
    linhas = [periodo]
    for k in r.get("kpis", []):
        sentido = {"menor_melhor": "menor é melhor", "maior_melhor": "maior é melhor"}.get(
            k.get("sentido"), "")
        linhas.append(f"- {k.get('nome')}: {_num(k.get('valor'), k.get('unidade') or '')}"
                      f" (amostra {k.get('amostra') or 0}{'; ' + sentido if sentido else ''})")
    return "\n".join(linhas)


# ────────────────────────── tarefa de upload ──────────────────────────

def sugerir_automatico(db: Session, documento_id: int) -> int:
    """Sugestões depois da indexação (IA_SUGERIR_NO_UPLOAD) + regra de
    autoaplicação. Sem usuário: não conta na cota de ninguém."""
    from indoc.documents.models import Documento

    llm = provedores.provedor()
    if not llm.disponivel():
        return 0
    doc = db.query(Documento).filter(Documento.id == documento_id).first()
    if doc is None:
        return 0
    try:
        novas, uso = sugestoes.gerar(db, SimpleNamespace(eh_externo=False), doc, llm, None)
    except (ErroProvedor, IAIndisponivel) as e:
        logger.warning("Sugestão automática falhou no documento %s: %s", documento_id, e)
        return 0
    if config.IA_AUTOAPLICAR_CAMPOS:
        sugestoes.autoaplicar(db, doc, novas)
    registrar(db, Action.IA, entity_type="sugestao_ia", document_id=doc.id,
              project_id=doc.projeto_id,
              metadata={"operacao": "sugestao_automatica", "campos": [s.campo for s in novas],
                        **{k: v for k, v in uso.items() if v is not None}})
    return len(novas)


__all__ = ["AIService", "EntradaInvalida", "ErroProvedor", "IAIndisponivel", "LimiteExcedido",
           "NaoEncontrado", "extrativo", "leitura_kpis", "status", "sugerir_automatico",
           "texto_de_dados"]
