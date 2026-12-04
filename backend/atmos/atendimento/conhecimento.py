"""Base de conhecimento do assistente.

Duas fontes, na ordem:

1. textos cadastrados no próprio módulo (perguntas frequentes, políticas) —
   fatiados e ranqueados com o mesmo BM25 (+ embedding, se houver) do núcleo;
2. com a integração `atendimento_documentos`, o acervo do módulo Documentos,
   lido com a ACL de um USUÁRIO DE SERVIÇO: o assistente só enxerga o que o
   administrador liberou para ele. É a mesma regra da IA do Thoth — nada que
   o usuário não possa ler chega ao prompt — aplicada a um cliente anônimo.
"""
import logging
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy.orm import Session

import config
from atmos.atendimento.models import BaseConhecimento, ConfiguracaoAtendimento, TrechoConhecimento
from atmos.plataforma import service as plataforma
from indoc.ai import provedores, texto
from indoc.core.time import utcnow

logger = logging.getLogger("atmos.atendimento.conhecimento")

USUARIO_SERVICO = "atendimento.assistente"


@dataclass
class Fonte:
    origem: str              # conhecimento|documento
    titulo: str
    texto: str
    ref: dict = field(default_factory=dict)
    pontuacao: float = 0.0


def indexar(db: Session, base: BaseConhecimento) -> None:
    try:
        db.query(TrechoConhecimento).filter_by(base_id=base.id).delete()
        fatias = texto.fatiar(base.texto, config.IA_RAG_TAMANHO_TRECHO, config.IA_RAG_SOBREPOSICAO)
        vetores: list[Optional[list[float]]] = [None] * len(fatias)
        emb = provedores.embedding()
        if fatias and emb.disponivel():
            try:
                vetores = emb.vetores([f.texto for f in fatias])
            except Exception:
                logger.exception("Embedding falhou; segue só com BM25")
        for f, v in zip(fatias, vetores):
            db.add(TrechoConhecimento(base_id=base.id, ordem=f.ordem, texto=f.texto,
                                      tokens=" ".join(texto.tokens(f.texto)), embedding=v))
        base.status, base.erro = "pronto", None
        db.commit()
    except Exception as e:
        db.rollback()
        base.status, base.erro = "erro", str(e)[:2000]
        db.commit()
        raise


def buscar_base(db: Session, consulta: str, k: int = 3) -> list[Fonte]:
    termos = texto.termos_unicos(consulta)
    if not termos:
        return []
    trechos = db.query(TrechoConhecimento, BaseConhecimento.titulo).join(
        BaseConhecimento, BaseConhecimento.id == TrechoConhecimento.base_id).filter(
        BaseConhecimento.status == "pronto").limit(config.IA_RAG_MAX_CANDIDATOS).all()
    if not trechos:
        return []
    pontos = texto.bm25(termos, [t.tokens.split() for t, _ in trechos])
    vetor = None
    emb = provedores.embedding()
    if emb.disponivel() and any(t.embedding for t, _ in trechos):
        try:
            vetor = emb.vetores([consulta])[0]
        except Exception:
            logger.exception("Embedding da consulta falhou")
    saida = []
    for (t, titulo), p in zip(trechos, pontos):
        if vetor and t.embedding:
            p += 2.0 * texto.cosseno(vetor, t.embedding)
        if p > 0:
            saida.append(Fonte("conhecimento", titulo, t.texto, {"trecho_id": t.id}, p))
    saida.sort(key=lambda f: -f.pontuacao)
    return saida[:k]


def usuario_servico(db: Session, cfg: ConfiguracaoAtendimento):
    """Usuário cuja ACL o assistente usa para ler o Documentos. Criado sem
    perfil nenhum (a ACL é default-deny): o administrador libera o que quiser."""
    from indoc.auth.password import hash_password
    from indoc.users.models import User

    if cfg.usuario_documentos_id:
        return db.get(User, cfg.usuario_documentos_id)
    u = db.query(User).filter(User.username == USUARIO_SERVICO).first()
    if u is None:
        import secrets
        u = User(username=USUARIO_SERVICO, email=f"{USUARIO_SERVICO}@atmos.local",
                 hashed_password=hash_password(secrets.token_urlsafe(32)), role="user",
                 cargo="Usuário de serviço do Atendimento")
        db.add(u)
        db.flush()
    cfg.usuario_documentos_id = u.id
    db.commit()
    return u


def buscar_documentos(db: Session, cfg: ConfiguracaoAtendimento, consulta: str, k: int = 3) -> list[Fonte]:
    if not (cfg.usar_documentos and plataforma.integracao_ativa(db, "atendimento_documentos")):
        return []
    from indoc.ai.recuperacao import recuperar
    from indoc.permissions.service import PermissionService

    u = usuario_servico(db, cfg)
    if u is None or not u.is_active:
        return []
    try:
        achados = recuperar(db, PermissionService(db, u), consulta, k=k)
    except Exception:
        logger.exception("Recuperação no Documentos falhou")
        return []
    return [Fonte("documento", f"{f.codigo} — {f.titulo}", f.texto,
                  {"documento_id": f.documento_id, "trecho_id": f.trecho_id, "revisao": f.revisao},
                  f.pontuacao) for f in achados]


def contexto(db: Session, cfg: ConfiguracaoAtendimento, consulta: str) -> list[Fonte]:
    fontes: list[Fonte] = []
    if cfg.usar_base_conhecimento:
        fontes += buscar_base(db, consulta)
    fontes += buscar_documentos(db, cfg, consulta)
    orcamento, saida = config.IA_MAX_CONTEXTO_CARACTERES, []
    for f in fontes:
        if orcamento - len(f.texto) < 0 and saida:
            break
        orcamento -= len(f.texto)
        saida.append(f)
    return saida


def criar(db: Session, titulo: str, conteudo: str) -> BaseConhecimento:
    b = BaseConhecimento(titulo=titulo, texto=conteudo, status="pendente", criado_em=utcnow())
    db.add(b)
    db.commit()
    db.refresh(b)
    return b
