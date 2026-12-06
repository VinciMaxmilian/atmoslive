"""Regras da plataforma: quem é a organização, qual o plano, que módulos e
recursos ele libera, quais integrações valem, quanto se usa e quanto custa."""
import logging
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import config
from atmos.plataforma import licenca as lic
from atmos.plataforma.catalogo import (
    INTEGRACOES,
    LIMITES,
    MODULOS,
    ORDEM_MODULOS,
    PLANOS,
    RECURSO_IA,
    Plano,
)
from atmos.plataforma.models import Organizacao, PrecoModulo, PrecoPlano, UsoMensal
from indoc.core import cache
from indoc.core.time import utcnow

logger = logging.getLogger("atmos.plataforma")


class ModuloInativo(Exception):
    def __init__(self, modulo: str):
        self.modulo = modulo
        nome = MODULOS[modulo].nome if modulo in MODULOS else modulo
        super().__init__(f"Módulo {nome} não faz parte do plano desta instalação")


class RecursoInativo(Exception):
    def __init__(self, recurso: str):
        self.recurso = recurso
        nome = "Inteligência artificial" if recurso == RECURSO_IA else recurso
        super().__init__(f"{nome} não faz parte do plano desta instalação")


class LimiteAtingido(Exception):
    pass


class OperacaoInvalida(ValueError):
    pass


# ── organização ─────────────────────────────────────────────────────────

def _plano_inicial() -> str:
    p = (config.ATMOS_PLANO_INICIAL or "").strip().lower()
    return p if p in PLANOS else "premium"


def organizacao(db: Session) -> Organizacao:
    org = db.get(Organizacao, 1)
    if org is None:
        org = Organizacao(id=1, nome=config.ATMOS_ORGANIZACAO_NOME,
                          segmento=config.ATMOS_SEGMENTO or "empresa", plano=_plano_inicial())
        db.add(org)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            org = db.get(Organizacao, 1)
    return org


def garantir(db: Session) -> None:
    """Semente idempotente: organização e tabelas de preço."""
    organizacao(db)
    novos = False
    for chave in PLANOS:
        if db.get(PrecoPlano, chave) is None:
            db.add(PrecoPlano(plano=chave))
            novos = True
    for chave in ORDEM_MODULOS:
        if db.get(PrecoModulo, chave) is None:
            db.add(PrecoModulo(modulo=chave))
            novos = True
    if novos:
        try:
            db.commit()
        except IntegrityError:
            db.rollback()


# ── licença ─────────────────────────────────────────────────────────────

def licenca_atual(db: Session) -> Optional[lic.Licenca]:
    """Licença válida em vigor, ou None (modo livre ou licença ausente/inválida)."""
    if lic.modo_livre():
        return None
    org = organizacao(db)
    if not org.licenca_token:
        return None
    try:
        return lic.ler(org.licenca_token)
    except lic.LicencaInvalida as e:
        logger.warning("Licença em vigor não é válida: %s", e)
        return None


def instalar_licenca(db: Session, token: str) -> lic.Licenca:
    if lic.modo_livre():
        raise OperacaoInvalida("Instalação em modo livre: configure ATMOS_LICENCA_CHAVE_PUBLICA")
    dados = lic.ler(token.strip())
    org = organizacao(db)
    org.licenca_token = token.strip()
    if dados.organizacao:
        org.nome = dados.organizacao
    db.commit()
    return dados


# ── plano ───────────────────────────────────────────────────────────────

# Toda requisição de módulo pergunta isto (guard 402): fica no cache seletivo
# do núcleo, invalidado por qualquer commit na organização (plano, licença).
# O TTL cobre a expiração da licença.
CACHE = "atmos_plano"
cache.invalidar_ao_alterar(CACHE, Organizacao)


def _chave_plano(db: Session) -> Optional[str]:
    if lic.modo_livre():
        p = organizacao(db).plano
        return p if p in PLANOS else _plano_inicial()
    atual = licenca_atual(db)
    # Licenciada sem licença válida: nenhum plano — só o núcleo responde
    # (login, usuários, a própria tela de licença).
    return atual.plano if atual else None


def plano_atual(db: Session) -> Optional[Plano]:
    chave = cache.obter(CACHE, "livre" if lic.modo_livre() else "licenca",
                        lambda: _chave_plano(db) or "")
    return PLANOS.get(chave)


def definir_plano(db: Session, chave: str, usuario_id: Optional[int] = None) -> Plano:
    if chave not in PLANOS:
        raise OperacaoInvalida(f"Plano desconhecido: {chave}")
    if not lic.modo_livre():
        raise OperacaoInvalida("O plano desta instalação vem da licença")
    org = organizacao(db)
    org.plano = chave
    org.alterado_por_id = usuario_id
    db.commit()
    return PLANOS[chave]


def modulos_ativos(db: Session) -> list[str]:
    plano = plano_atual(db)
    return [m for m in ORDEM_MODULOS if plano and m in plano.modulos]


def modulo_ativo(db: Session, chave: str) -> bool:
    return chave in modulos_ativos(db)


def exigir_modulo(db: Session, chave: str) -> None:
    if not modulo_ativo(db, chave):
        raise ModuloInativo(chave)


def recurso_ativo(db: Session, recurso: str) -> bool:
    plano = plano_atual(db)
    if recurso == RECURSO_IA:
        return bool(plano and plano.ia)
    return False


def exigir_recurso(db: Session, recurso: str) -> None:
    if not recurso_ativo(db, recurso):
        raise RecursoInativo(recurso)


def ia_ativa(db: Session) -> bool:
    return recurso_ativo(db, RECURSO_IA)


# ── integrações ─────────────────────────────────────────────────────────

def integracao_ativa(db: Session, chave: str) -> bool:
    integ = INTEGRACOES[chave]
    ativos = set(modulos_ativos(db))
    return all(m in ativos for m in integ.exige) and (not integ.exige_ia or ia_ativa(db))


def integracoes(db: Session) -> list[dict]:
    ativos = set(modulos_ativos(db))
    ia = ia_ativa(db)
    saida = []
    for i in INTEGRACOES.values():
        faltam = [m for m in i.exige if m not in ativos]
        sem_ia = i.exige_ia and not ia
        saida.append({
            "chave": i.chave, "nome": i.nome, "descricao": i.descricao,
            "exige": list(i.exige), "exige_ia": i.exige_ia, "modulos_faltando": faltam,
            "ativa": not faltam and not sem_ia,
            "motivo": None if (not faltam and not sem_ia) else (
                "módulos fora do plano" if faltam else "exige o plano com IA"),
        })
    return saida


# ── uso e limites ───────────────────────────────────────────────────────

def _inicio_mes(hoje: Optional[date] = None):
    from datetime import datetime
    hoje = hoje or utcnow().date()
    return datetime(hoje.year, hoje.month, 1)


def medir(db: Session, metrica: str) -> int:
    if metrica == "usuarios":
        from indoc.users.models import User
        return db.query(func.count(User.id)).filter(User.is_active.is_(True)).scalar() or 0
    if metrica == "armazenamento_mb":
        from indoc.documents.models import DocumentoArquivo
        total = db.query(func.coalesce(func.sum(DocumentoArquivo.tamanho_bytes), 0)).scalar() or 0
        try:
            from atmos.pessoas.models import PessoaArquivo
            total += db.query(func.coalesce(func.sum(PessoaArquivo.tamanho_bytes), 0)).scalar() or 0
        except Exception:  # pragma: no cover
            pass
        return int(total) // (1024 * 1024)
    if metrica == "pessoas":
        from atmos.pessoas.models import Pessoa
        return db.query(func.count(Pessoa.id)).filter(Pessoa.excluido_em.is_(None)).scalar() or 0
    if metrica == "representantes":
        from atmos.comercial.models import Representante
        return db.query(func.count(Representante.id)).filter(Representante.ativo.is_(True)).scalar() or 0
    if metrica == "conversas_mes":
        from atmos.atendimento.models import Conversa
        return db.query(func.count(Conversa.id)).filter(
            Conversa.criado_em >= _inicio_mes()).scalar() or 0
    raise ValueError(metrica)


def limites(db: Session) -> dict[str, int]:
    atual = licenca_atual(db)
    return dict(atual.limites) if atual else {}


def uso(db: Session) -> list[dict]:
    lims = limites(db)
    return [{"metrica": m, "nome": nome, "valor": medir(db, m), "limite": lims.get(m)}
            for m, nome in LIMITES.items()]


def verificar_limite(db: Session, metrica: str, acrescimo: int = 1) -> None:
    limite = limites(db).get(metrica)
    if limite is None:
        return
    if medir(db, metrica) + acrescimo > limite:
        raise LimiteAtingido(f"Limite da licença atingido: {LIMITES[metrica]} ({limite})")


def registrar_uso_mensal(db: Session, competencia: Optional[str] = None) -> list[UsoMensal]:
    competencia = competencia or utcnow().strftime("%Y-%m")
    linhas = []
    for m in LIMITES:
        valor = medir(db, m)
        linha = db.query(UsoMensal).filter_by(competencia=competencia, metrica=m).first()
        if linha is None:
            linha = UsoMensal(competencia=competencia, metrica=m, valor=valor)
            db.add(linha)
        else:
            linha.valor = valor
            linha.medido_em = utcnow()
        linhas.append(linha)
    db.commit()
    return linhas


# ── fatura estimada ─────────────────────────────────────────────────────

def fatura_estimada(db: Session) -> dict:
    plano = plano_atual(db)
    if plano is None:
        return {"competencia": utcnow().strftime("%Y-%m"), "plano": None, "mensalidade": "0.00",
                "itens": [], "excedentes": "0.00", "total": "0.00"}
    preco_plano = db.get(PrecoPlano, plano.chave)
    mensalidade = Decimal(preco_plano.valor_mensal if preco_plano else 0)
    itens, excedentes = [], Decimal("0")
    for chave in modulos_ativos(db):
        mod = MODULOS[chave]
        preco = db.get(PrecoModulo, chave) or PrecoModulo(modulo=chave, valor_unidade=0, franquia=0)
        qtd = medir(db, mod.metrica)
        excedente = max(0, qtd - (preco.franquia or 0))
        valor = Decimal(preco.valor_unidade or 0) * excedente
        excedentes += valor
        itens.append({
            "modulo": chave, "nome": mod.nome, "metrica": mod.metrica_nome, "quantidade": qtd,
            "franquia": preco.franquia, "valor_unidade": str(preco.valor_unidade),
            "excedente": excedente, "valor": str(valor.quantize(Decimal("0.01"))),
        })
    return {
        "competencia": utcnow().strftime("%Y-%m"),
        "plano": plano.chave,
        "mensalidade": str(mensalidade.quantize(Decimal("0.01"))),
        "itens": itens,
        "excedentes": str(excedentes.quantize(Decimal("0.01"))),
        "total": str((mensalidade + excedentes).quantize(Decimal("0.01"))),
    }
