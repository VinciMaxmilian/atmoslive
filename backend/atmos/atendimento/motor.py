"""Motor do atendimento: o que acontece quando chega uma mensagem.

Portado do worker do Automa (`worker/tasks.py`), síncrono, com três mudanças:

- a IA é a do núcleo (`indoc.ai.provedores`: Anthropic, OpenAI-compatível,
  LM Studio…), sem config por provedor no banco;
- as ações da IA (transferir, encerrar, registrar pedido) vêm como marcadores
  no fim da resposta em vez de *tool calling* — funciona igual em qualquer
  provedor, inclusive modelo local sem suporte a ferramentas;
- as fontes do contexto incluem o acervo do Documentos e a ficha da pessoa,
  quando as integrações estão ligadas.

Ordem da decisão (igual ao Automa):

1. conversa aguardando nota e a mensagem é 1–5 → grava nota, agradece;
2. pedido de reembolso (chave PIX + banco) → registra pedido e avisa a equipe;
3. conversa escalada ou com equipe/atendente → IA fica calada;
4. figurinha → resposta fixa;
5. pedido de humano ou palavrão → escala;
6. plano sem IA (Completo) → vai para a fila dos atendentes, com aviso;
7. IA desligada/indisponível → escala com a mensagem padrão; senão a IA
   responde, com as fontes, e os marcadores viram ações.
"""
import logging
import re
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy.orm import Session

import config
from atmos.atendimento import conhecimento, regras
from atmos.atendimento.models import (
    ABERTA,
    ASSISTENTE,
    CLIENTE,
    ESCALADA,
    RESOLVIDA,
    SISTEMA,
    ConfiguracaoAtendimento,
    Conversa,
    Equipe,
    EquipeMembro,
    Mensagem,
    PedidoAtendimento,
)
from atmos.plataforma import service as plataforma
from atmos.plataforma.acesso import usuarios_com
from atmos.plataforma.permissoes import ATENDIMENTO_RESPONDER
from indoc.ai import provedores
from indoc.collab.notificacoes import notificar
from indoc.core.time import utcnow

logger = logging.getLogger("atmos.atendimento")

RESPOSTA_FIGURINHA = "Desculpe, ainda não consigo ver figurinhas. Pode me explicar por texto?"
AVISO_REEMBOLSO = "Recebemos seus dados para o reembolso. Um atendente vai conferir e retornar."

_PEDIDO = re.compile(r"\[\[\s*PEDIDO\s*:\s*([^\]]*)\]\]([^\n]*)", re.IGNORECASE)
_OUTRAS = re.compile(r"\[\[\s*(TRANSFERIR|ENCERRAR)\s*(?::\s*([^\]]*))?\]\]", re.IGNORECASE)


@dataclass
class Resultado:
    conversa: Optional[Conversa]
    respostas: list[str] = field(default_factory=list)
    acao: Optional[str] = None       # duplicada|avaliada|escalada|transferida|encerrada|respondida|silenciosa


# ── configuração ────────────────────────────────────────────────────────

PROMPT_PADRAO = (
    "Você é o assistente de atendimento da organização {org}. Responda em português, "
    "com cordialidade e objetividade, em mensagens curtas próprias para WhatsApp. "
    "Use apenas as informações das FONTES fornecidas; se a resposta não estiver nelas, "
    "diga que vai encaminhar para um atendente. Nunca invente preços, prazos ou políticas."
)


def configuracao(db: Session) -> ConfiguracaoAtendimento:
    cfg = db.get(ConfiguracaoAtendimento, 1)
    if cfg is None:
        cfg = ConfiguracaoAtendimento(id=1)
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return cfg


# ── conversa ────────────────────────────────────────────────────────────

def conversa_ativa(db: Session, contato: str) -> Optional[Conversa]:
    return db.query(Conversa).filter(
        Conversa.contato == contato,
        (Conversa.status.in_([ABERTA, ESCALADA])) | (Conversa.aguardando_avaliacao.is_(True)),
    ).order_by(Conversa.id.desc()).first()


def identificar_pessoa(db: Session, contato: str) -> Optional[int]:
    """Integração atendimento_pessoas: acha a pessoa pelo telefone.

    WhatsApp manda DDI+DDD+número (5511999998888); o cadastro guarda o que o
    usuário digitou. Compara pelos últimos 8 dígitos e confirma o sufixo.
    """
    if not plataforma.integracao_ativa(db, "atendimento_pessoas"):
        return None
    from atmos.pessoas.models import Pessoa

    digitos = re.sub(r"\D", "", contato)
    if len(digitos) < 8:
        return None
    candidatos = db.query(Pessoa).filter(
        Pessoa.excluido_em.is_(None),
        (Pessoa.telefone.like(f"%{digitos[-8:]}")) | (Pessoa.telefone2.like(f"%{digitos[-8:]}")),
    ).limit(5).all()
    for p in candidatos:
        for tel in (p.telefone, p.telefone2):
            t = re.sub(r"\D", "", tel or "")
            if t and (digitos.endswith(t[-10:]) or t.endswith(digitos[-10:])):
                return p.id
    return None


def _msg(db: Session, conversa: Conversa, papel: str, conteudo: str, **extra) -> Mensagem:
    m = Mensagem(conversa_id=conversa.id, papel=papel, conteudo=conteudo, criado_em=utcnow(), **extra)
    db.add(m)
    conversa.atualizado_em = utcnow()
    return m


def _alvos(db: Session, conversa: Conversa) -> set[int]:
    if conversa.atendente_id:
        return {conversa.atendente_id}
    if conversa.equipe_id:
        membros = {u for (u,) in db.query(EquipeMembro.usuario_id).filter_by(equipe_id=conversa.equipe_id).all()}
        if membros:
            return membros
    return usuarios_com(db, ATENDIMENTO_RESPONDER)


def _avisar(db: Session, conversa: Conversa, tipo: str, titulo: str, mensagem: str = "") -> None:
    notificar(db, _alvos(db, conversa), tipo, titulo, mensagem,
              link=f"/atendimento/conversas/{conversa.id}", commit=False)


def escalar(db: Session, conversa: Conversa, motivo: str, equipe_id: Optional[int] = None) -> None:
    conversa.status = ESCALADA
    conversa.motivo_escalada = motivo
    if equipe_id:
        conversa.equipe_id = equipe_id
    _msg(db, conversa, SISTEMA, f"[escalada: {motivo}]")
    nome = conversa.nome_contato or conversa.contato
    _avisar(db, conversa, "atendimento_escalado", f"Conversa #{conversa.id} precisa de atendente",
            f"{nome} — motivo: {motivo}")


def registrar_pedido(db: Session, conversa: Conversa, tipo: str, descricao: str,
                     dados: Optional[dict] = None) -> PedidoAtendimento:
    p = PedidoAtendimento(conversa_id=conversa.id, pessoa_id=conversa.pessoa_id, tipo=tipo[:40],
                          descricao=descricao, dados=dados, criado_em=utcnow())
    db.add(p)
    db.flush()
    _avisar(db, conversa, "atendimento_pedido", f"Pedido '{tipo}' na conversa #{conversa.id}",
            descricao[:500])
    return p


def encerrar(db: Session, conversa: Conversa, cfg: ConfiguracaoAtendimento) -> None:
    conversa.status = RESOLVIDA
    conversa.resolvido_em = utcnow()
    conversa.aguardando_avaliacao = bool(cfg.pedir_avaliacao) and conversa.canal != "interno"


# ── IA ──────────────────────────────────────────────────────────────────

def _ficha_pessoa(db: Session, pessoa_id: Optional[int]) -> str:
    if not pessoa_id:
        return ""
    from atmos.pessoas.models import Pessoa, PessoaDocumento

    p = db.get(Pessoa, pessoa_id)
    if p is None:
        return ""
    linhas = [f"Nome: {p.nome}", f"Situação: {p.situacao}"]
    if p.categoria:
        linhas.append(f"Vínculo: {p.categoria.nome}")
    if p.unidade:
        linhas.append(f"Unidade: {p.unidade.nome}")
    if p.cargo:
        linhas.append(f"Cargo: {p.cargo}")
    docs = db.query(PessoaDocumento).filter(PessoaDocumento.pessoa_id == p.id,
                                            PessoaDocumento.substituido_por_id.is_(None)).all()
    for d in docs[:10]:
        validade = f"válido até {d.valido_ate:%d/%m/%Y}" if d.valido_ate else "sem validade"
        linhas.append(f"Documento {d.tipo}: {validade}")
    pedidos = db.query(PedidoAtendimento).filter_by(pessoa_id=p.id, status="aberto").limit(5).all()
    for pd in pedidos:
        linhas.append(f"Pedido em aberto: {pd.tipo} — {pd.descricao[:120]}")
    # Sem CPF, RG, endereço: o assistente não precisa e não deve repetir.
    return "\n".join(linhas)


def montar_prompt(db: Session, cfg: ConfiguracaoAtendimento, conversa: Conversa,
                  fontes: list[conhecimento.Fonte]) -> str:
    org = plataforma.organizacao(db).nome
    partes = [(cfg.prompt_sistema or PROMPT_PADRAO).replace("{org}", org)]
    equipes = db.query(Equipe).filter(Equipe.ativo.is_(True)).all()
    acoes = [
        "AÇÕES — se precisar, termine a resposta com UMA linha de ação, exatamente assim:",
        "[[ENCERRAR]] quando o cliente confirmar que a dúvida foi resolvida "
        "(não escreva despedida nem peça avaliação; o sistema faz isso).",
        "[[PEDIDO:<tipo>]] <descrição> para registrar uma solicitação do cliente "
        "(segunda via, agendamento, reclamação).",
    ]
    if equipes:
        acoes.append("[[TRANSFERIR:<id>]] para passar a conversa a uma equipe humana. Equipes: "
                     + "; ".join(f"{e.id} = {e.nome}: {e.descricao_para_ia}" for e in equipes))
    else:
        acoes.append("[[TRANSFERIR:0]] para passar a conversa a um atendente humano.")
    partes.append("\n".join(acoes))
    ficha = _ficha_pessoa(db, conversa.pessoa_id)
    if ficha:
        partes.append("CLIENTE IDENTIFICADO NO CADASTRO:\n" + ficha)
    if fontes:
        partes.append("FONTES:\n" + "\n---\n".join(f"[F{i}] {f.titulo}\n{f.texto}"
                                                    for i, f in enumerate(fontes, 1)))
    else:
        partes.append("FONTES: nenhuma fonte relevante encontrada.")
    return "\n\n".join(partes)


def historico(db: Session, conversa: Conversa) -> list[dict]:
    msgs = db.query(Mensagem).filter(Mensagem.conversa_id == conversa.id,
                                     Mensagem.papel.in_([CLIENTE, ASSISTENTE, "atendente"])).order_by(
        Mensagem.id.desc()).limit(config.ATENDIMENTO_HISTORICO_MENSAGENS).all()
    saida: list[dict] = []
    for m in reversed(msgs):
        papel = "user" if m.papel == CLIENTE else "assistant"
        if saida and saida[-1]["role"] == papel:
            saida[-1]["content"] += "\n" + m.conteudo
        else:
            saida.append({"role": papel, "content": m.conteudo})
    while saida and saida[0]["role"] != "user":
        saida.pop(0)
    return saida


def interpretar(resposta: str) -> tuple[str, list[tuple[str, str]]]:
    """Separa o texto para o cliente dos marcadores de ação.

    `[[PEDIDO:tipo]] descrição` leva o resto da linha como descrição (não vai
    para o cliente); `[[TRANSFERIR:id]]` e `[[ENCERRAR]]` somem do texto.
    """
    acoes: list[tuple[str, str]] = []

    def _pedido(m):
        acoes.append(("PEDIDO", f"{m.group(1).strip()}|{m.group(2).strip()}"))
        return ""

    texto = _PEDIDO.sub(_pedido, resposta)
    for m in _OUTRAS.finditer(texto):
        acoes.append((m.group(1).upper(), (m.group(2) or "").strip()))
    return _OUTRAS.sub("", texto).strip(), acoes


def gerar(db: Session, cfg: ConfiguracaoAtendimento, conversa: Conversa, pergunta: str):
    """Devolve (texto, ações, fontes) ou levanta IAIndisponivel/ErroProvedor."""
    llm = provedores.provedor()
    if not llm.disponivel() or llm.deterministico:
        raise provedores.IAIndisponivel(llm.motivo_indisponivel() or "provedor sem geração de texto")
    fontes = conhecimento.contexto(db, cfg, pergunta)
    sistema = montar_prompt(db, cfg, conversa, fontes)
    msgs = historico(db, conversa) or [{"role": "user", "content": pergunta}]
    r = llm.gerar(sistema, msgs, max_tokens=min(config.IA_MAX_TOKENS_RESPOSTA, 1500))
    texto_limpo, acoes = interpretar(r.texto or "")
    return texto_limpo, acoes, fontes


# ── pipeline ────────────────────────────────────────────────────────────

def receber(db: Session, *, contato: str, texto: str = "", canal: str = "whatsapp",
            nome: Optional[str] = None, midia_tipo: Optional[str] = None,
            id_externo: Optional[str] = None) -> Resultado:
    cfg = configuracao(db)
    if id_externo and db.query(Mensagem.id).filter(Mensagem.id_externo == id_externo).first():
        return Resultado(None, acao="duplicada")

    conversa = conversa_ativa(db, contato)

    # 1. nota de avaliação
    if conversa is not None and conversa.aguardando_avaliacao:
        n = regras.nota(texto)
        if n is not None:
            _msg(db, conversa, CLIENTE, texto, id_externo=id_externo)
            conversa.avaliacao, conversa.aguardando_avaliacao = n, False
            _msg(db, conversa, SISTEMA, f"[avaliação: {n}]")
            _msg(db, conversa, ASSISTENTE, cfg.mensagem_agradecimento)
            db.commit()
            return Resultado(conversa, [cfg.mensagem_agradecimento], "avaliada")
        # Não é nota: fecha a janela; a mensagem abre uma conversa nova.
        conversa.aguardando_avaliacao = False
        db.commit()
        conversa = None

    nova = conversa is None
    if nova:
        conversa = Conversa(contato=contato, nome_contato=nome, canal=canal, status=ABERTA,
                            criado_em=utcnow(), atualizado_em=utcnow(),
                            pessoa_id=identificar_pessoa(db, contato))
        db.add(conversa)
        db.flush()
    elif nome and conversa.nome_contato != nome:
        conversa.nome_contato = nome

    figurinha = midia_tipo == "sticker"
    conteudo = ("[figurinha]" if figurinha else texto) or f"[{midia_tipo or 'mídia'}]"
    _msg(db, conversa, CLIENTE, conteudo, midia_tipo=midia_tipo, id_externo=id_externo)
    db.flush()

    if nova:
        try:
            # contagem já inclui a conversa recém-criada
            plataforma.verificar_limite(db, "conversas_mes", 0)
        except plataforma.LimiteAtingido:
            escalar(db, conversa, "limite_licenca")
            db.commit()
            return Resultado(conversa, [cfg.mensagem_escalada], "escalada")

    respostas: list[str] = []

    # 2. reembolso
    reembolso = regras.pedido_reembolso(texto)
    if reembolso and not db.query(PedidoAtendimento.id).filter_by(
            conversa_id=conversa.id, tipo="reembolso", status="aberto").first():
        registrar_pedido(db, conversa, "reembolso",
                         f"Reembolso: {reembolso['banco']} · PIX {reembolso['chave_pix']}", reembolso)
        if conversa.status == ESCALADA:
            _msg(db, conversa, ASSISTENTE, AVISO_REEMBOLSO)
            respostas.append(AVISO_REEMBOLSO)

    # 3. humano no comando
    if conversa.status == ESCALADA or conversa.equipe_id or conversa.atendente_id:
        db.commit()
        return Resultado(conversa, respostas, "silenciosa")

    # 4. figurinha
    if figurinha:
        _msg(db, conversa, ASSISTENTE, RESPOSTA_FIGURINHA)
        db.commit()
        return Resultado(conversa, [RESPOSTA_FIGURINHA], "respondida")

    # 5. pedido de humano / linguagem
    motivo = regras.motivo_escalada(texto)
    if motivo:
        escalar(db, conversa, motivo)
        _msg(db, conversa, ASSISTENTE, cfg.mensagem_transferencia)
        db.commit()
        return Resultado(conversa, respostas + [cfg.mensagem_transferencia], "escalada")

    # 6. Plano sem IA (Completo): o atendimento é humano. A primeira mensagem
    # entra na fila dos atendentes com o aviso; as seguintes ficam caladas
    # (passo 3) até alguém responder.
    if not plataforma.ia_ativa(db):
        escalar(db, conversa, "atendimento_humano")
        _msg(db, conversa, ASSISTENTE, cfg.mensagem_escalada)
        db.commit()
        return Resultado(conversa, respostas + [cfg.mensagem_escalada], "escalada")

    # 7. IA
    if not cfg.ia_ativa:
        escalar(db, conversa, "ia_desligada")
        _msg(db, conversa, ASSISTENTE, cfg.mensagem_fallback)
        db.commit()
        return Resultado(conversa, respostas + [cfg.mensagem_fallback], "escalada")
    db.commit()
    try:
        resposta, acoes, fontes = gerar(db, cfg, conversa, texto or conteudo)
    except provedores.IAIndisponivel:
        escalar(db, conversa, "ia_indisponivel")
        _msg(db, conversa, ASSISTENTE, cfg.mensagem_fallback)
        db.commit()
        return Resultado(conversa, respostas + [cfg.mensagem_fallback], "escalada")
    except Exception:
        logger.exception("IA falhou na conversa %s", conversa.id)
        escalar(db, conversa, "erro_ia")
        _msg(db, conversa, ASSISTENTE, cfg.mensagem_fallback)
        db.commit()
        return Resultado(conversa, respostas + [cfg.mensagem_fallback], "escalada")

    refs = [f.ref | {"origem": f.origem, "titulo": f.titulo} for f in fontes] or None
    acao = "respondida"
    for tipo, arg in acoes:
        if tipo == "PEDIDO":
            t, _, desc = arg.partition("|")
            registrar_pedido(db, conversa, t or "solicitacao", desc or texto or "")
    for tipo, arg in acoes:
        if tipo == "TRANSFERIR":
            equipe_id = int(arg) if arg.isdigit() and int(arg) > 0 else None
            if equipe_id and db.get(Equipe, equipe_id) is None:
                equipe_id = None
            escalar(db, conversa, "transferida_pela_ia", equipe_id)
            resposta = resposta or cfg.mensagem_transferencia
            acao = "transferida"
            break
        if tipo == "ENCERRAR":
            encerrar(db, conversa, cfg)
            resposta = resposta or cfg.mensagem_despedida
            acao = "encerrada"
            break
    resposta = resposta or cfg.mensagem_fallback
    _msg(db, conversa, ASSISTENTE, resposta, fontes=refs)
    respostas.append(resposta)
    if acao == "encerrada" and conversa.aguardando_avaliacao:
        _msg(db, conversa, ASSISTENTE, cfg.mensagem_avaliacao)
        respostas.append(cfg.mensagem_avaliacao)
    db.commit()
    return Resultado(conversa, respostas, acao)


def responder_como_atendente(db: Session, conversa: Conversa, texto: str, usuario_id: int) -> Mensagem:
    """Atendente humano responde: assume a conversa e a IA fica calada."""
    m = _msg(db, conversa, "atendente", texto, autor_id=usuario_id)
    if conversa.status == ABERTA:
        conversa.status = ESCALADA
        conversa.motivo_escalada = conversa.motivo_escalada or "assumida"
    conversa.atendente_id = conversa.atendente_id or usuario_id
    db.commit()
    db.refresh(m)
    return m


# ── varreduras (beat) ───────────────────────────────────────────────────

def varrer(db: Session) -> dict:
    """Escala conversas abertas cuja última mensagem é do cliente e ficou sem
    resposta; fecha janelas de avaliação vencidas."""
    from datetime import timedelta

    agora = utcnow()
    escaladas = 0
    limite = agora - timedelta(minutes=config.ATENDIMENTO_INATIVIDADE_MINUTOS)
    for c in db.query(Conversa).filter(Conversa.status == ABERTA, Conversa.atualizado_em < limite).all():
        ultima = db.query(Mensagem).filter(Mensagem.conversa_id == c.id).order_by(Mensagem.id.desc()).first()
        if ultima is not None and ultima.papel == CLIENTE and ultima.criado_em < limite:
            escalar(db, c, "inatividade")
            escaladas += 1
    fim_aval = agora - timedelta(minutes=config.ATENDIMENTO_AVALIACAO_MINUTOS)
    expiradas = db.query(Conversa).filter(Conversa.aguardando_avaliacao.is_(True),
                                          Conversa.atualizado_em < fim_aval).update(
        {"aguardando_avaliacao": False}, synchronize_session=False)
    db.commit()
    return {"escaladas": escaladas, "avaliacoes_expiradas": expiradas}
