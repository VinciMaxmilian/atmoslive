"""Regras da plataforma: quem é a organização, que módulos estão ligados,
qual o plano, quais integrações valem, quanto se usa e quanto isso custa."""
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
    Plano,
    plano_para,
)
from atmos.plataforma.models import DescontoPlano, ModuloAtivo, Organizacao, PrecoModulo, UsoMensal
from indoc.core import cache
from indoc.core.time import utcnow

logger = logging.getLogger("atmos.plataforma")


class ModuloInativo(Exception):
    def __init__(self, modulo: str):
        self.modulo = modulo
        nome = MODULOS[modulo].nome if modulo in MODULOS else modulo
        super().__init__(f"Módulo {nome} não está ativo nesta instalação")


class LimiteAtingido(Exception):
    pass


class OperacaoInvalida(ValueError):
    pass


# ── organização ─────────────────────────────────────────────────────────

def organizacao(db: Session) -> Organizacao:
    org = db.get(Organizacao, 1)
    if org is None:
        org = Organizacao(id=1, nome=config.ATMOS_ORGANIZACAO_NOME,
                          segmento=config.ATMOS_SEGMENTO or "empresa")
        db.add(org)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            org = db.get(Organizacao, 1)
    return org


def garantir(db: Session) -> None:
    """Semente idempotente: organização e módulos iniciais (modo livre)."""
    organizacao(db)
    existentes = {m.modulo for m in db.query(ModuloAtivo).all()}
    novos = False
    for chave in ORDEM_MODULOS:
        if chave not in existentes:
            db.add(ModuloAtivo(modulo=chave, ativo=chave in config.ATMOS_MODULOS_INICIAIS))
            novos = True
    for p in PLANOS.values():
        if db.get(DescontoPlano, p.chave) is None:
            db.add(DescontoPlano(plano=p.chave, percentual=Decimal(str(p.desconto_padrao))))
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


# ── módulos ─────────────────────────────────────────────────────────────

# Toda requisição de módulo pergunta isto (guard 402): fica no cache seletivo
# do núcleo e é invalidado por qualquer commit que mexa em módulo ou licença.
# O TTL cobre a expiração da licença.
CACHE = "atmos_modulos"
cache.invalidar_ao_alterar(CACHE, ModuloAtivo, Organizacao)


def modulos_ativos(db: Session) -> list[str]:
    chave = "licenca" if not lic.modo_livre() else "livre"
    return list(cache.obter(CACHE, chave, lambda: _modulos_ativos(db)))


def _modulos_ativos(db: Session) -> list[str]:
    if not lic.modo_livre():
        atual = licenca_atual(db)
        # Licenciada mas sem licença válida: nada liga. O núcleo (login,
        # usuários, a própria tela de licença) continua respondendo.
        return [m for m in ORDEM_MODULOS if atual and m in atual.modulos]
    ativos = {m.modulo for m in db.query(ModuloAtivo).filter(ModuloAtivo.ativo.is_(True)).all()}
    return [m for m in ORDEM_MODULOS if m in ativos]


def modulo_ativo(db: Session, chave: str) -> bool:
    return chave in modulos_ativos(db)


def exigir_modulo(db: Session, chave: str) -> None:
    if not modulo_ativo(db, chave):
        raise ModuloInativo(chave)


def definir_modulo(db: Session, chave: str, ativo: bool, usuario_id: Optional[int] = None) -> None:
    if chave not in MODULOS:
        raise OperacaoInvalida(f"Módulo desconhecido: {chave}")
    if not lic.modo_livre():
        raise OperacaoInvalida("Os módulos desta instalação vêm da licença")
    linha = db.get(ModuloAtivo, chave)
    if linha is None:
        linha = ModuloAtivo(modulo=chave)
        db.add(linha)
    if not ativo:
        restantes = [m for m in modulos_ativos(db) if m != chave]
        if not restantes:
            raise OperacaoInvalida("Ao menos um módulo precisa ficar ativo")
    linha.ativo = ativo
    linha.alterado_por_id = usuario_id
    linha.alterado_em = utcnow()
    db.commit()


# ── plano e integrações ─────────────────────────────────────────────────

def plano_atual(db: Session) -> Optional[Plano]:
    return plano_para(len(modulos_ativos(db)))


def integracoes_liberadas(db: Session) -> bool:
    atual = licenca_atual(db)
    if atual is not None and atual.integracoes is not None:
        return atual.integracoes
    org = organizacao(db)
    if lic.modo_livre() and org.integracoes_liberadas is not None:
        return org.integracoes_liberadas
    plano = plano_atual(db)
    return bool(plano and plano.integracoes)


def integracao_ativa(db: Session, chave: str) -> bool:
    integ = INTEGRACOES[chave]
    ativos = set(modulos_ativos(db))
    return all(m in ativos for m in integ.exige) and integracoes_liberadas(db)


def integracoes(db: Session) -> list[dict]:
    ativos = set(modulos_ativos(db))
    liberadas = integracoes_liberadas(db)
    saida = []
    for i in INTEGRACOES.values():
        faltam = [m for m in i.exige if m not in ativos]
        saida.append({
            "chave": i.chave, "nome": i.nome, "descricao": i.descricao,
            "exige": list(i.exige), "modulos_faltando": faltam,
            "ativa": not faltam and liberadas,
            "motivo": None if (not faltam and liberadas) else (
                "módulos não contratados" if faltam else "integrações não liberadas no plano"),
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
    ativos = modulos_ativos(db)
    plano = plano_atual(db)
    itens = []
    subtotal = Decimal("0")
    for chave in ativos:
        mod = MODULOS[chave]
        preco = db.get(PrecoModulo, chave) or PrecoModulo(modulo=chave, valor_base=0, valor_unidade=0, franquia=0)
        qtd = medir(db, mod.metrica)
        excedente = max(0, qtd - (preco.franquia or 0))
        valor = Decimal(preco.valor_base or 0) + Decimal(preco.valor_unidade or 0) * excedente
        subtotal += valor
        itens.append({
            "modulo": chave, "nome": mod.nome, "metrica": mod.metrica_nome, "quantidade": qtd,
            "franquia": preco.franquia, "valor_base": str(preco.valor_base),
            "valor_unidade": str(preco.valor_unidade), "excedente": excedente,
            "valor": str(valor.quantize(Decimal("0.01"))),
        })
    pct = Decimal("0")
    if plano is not None:
        d = db.get(DescontoPlano, plano.chave)
        pct = Decimal(d.percentual) if d else Decimal(str(plano.desconto_padrao))
    desconto = (subtotal * pct / 100).quantize(Decimal("0.01"))
    return {
        "competencia": utcnow().strftime("%Y-%m"),
        "plano": plano.chave if plano else None,
        "itens": itens,
        "subtotal": str(subtotal.quantize(Decimal("0.01"))),
        "desconto_percentual": str(pct),
        "desconto": str(desconto),
        "total": str((subtotal - desconto).quantize(Decimal("0.01"))),
    }
