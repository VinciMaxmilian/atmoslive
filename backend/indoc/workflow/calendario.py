"""Calendário corporativo e cálculo de prazo (FASES 13 e 12).

Prazo de engenharia se conta em dia útil. "48 horas" a partir de sexta-feira
não vence domingo — vence terça, se segunda for feriado.

`Calendario` guarda quais dias da semana são úteis e quais datas são exceção
(feriado, ou dia útil extra num sábado de mutirão). Sem calendário configurado,
o cálculo cai em horas corridas, que é o comportamento óbvio e previsível.
"""
from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Session, relationship

from indoc.core.database import Base
from indoc.core.time import utcnow

# Bitmask dos dias úteis: bit 0 = segunda … bit 6 = domingo.
# 0b0011111 = segunda a sexta.
SEG_A_SEX = 0b0011111
TODOS_OS_DIAS = 0b1111111


class Calendario(Base):
    __tablename__ = "calendarios"

    id = Column(Integer, primary_key=True)
    nome = Column(String(200), nullable=False, unique=True)
    descricao = Column(Text, nullable=True)

    # Bitmask de dias úteis (ver SEG_A_SEX).
    dias_uteis = Column(Integer, nullable=False, default=SEG_A_SEX)
    # Jornada considerada num dia útil. Prazo em horas é convertido em dias
    # com base nisto: 16h de prazo com jornada de 8h = 2 dias úteis.
    horas_por_dia = Column(Integer, nullable=False, default=8)

    padrao = Column(Boolean, nullable=False, default=False)
    ativo = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=utcnow)

    excecoes = relationship(
        "ExcecaoCalendario", back_populates="calendario",
        cascade="all, delete-orphan", order_by="ExcecaoCalendario.data",
    )


class ExcecaoCalendario(Base):
    """Um dia que foge da regra semanal.

    `util=False` é feriado; `util=True` é dia trabalhado fora do padrão.
    """

    __tablename__ = "calendario_excecoes"

    id = Column(Integer, primary_key=True)
    calendario_id = Column(Integer, ForeignKey("calendarios.id"), nullable=False, index=True)
    data = Column(Date, nullable=False)
    descricao = Column(String(200), nullable=True)
    util = Column(Boolean, nullable=False, default=False)

    calendario = relationship("Calendario", back_populates="excecoes")

    __table_args__ = (
        UniqueConstraint("calendario_id", "data", name="uq_excecao_calendario_data"),
    )


# ────────────────────────── cálculo ──────────────────────────

def _excecoes(db: Session, calendario_id: int) -> dict[date, bool]:
    linhas = db.query(ExcecaoCalendario.data, ExcecaoCalendario.util).filter(
        ExcecaoCalendario.calendario_id == calendario_id
    ).all()
    return {d: u for d, u in linhas}


def dia_util(dia: date, dias_uteis: int, excecoes: dict[date, bool]) -> bool:
    """A exceção manda sobre a regra semanal."""
    if dia in excecoes:
        return excecoes[dia]
    return bool(dias_uteis & (1 << dia.weekday()))


def calendario_padrao(db: Session) -> Optional[Calendario]:
    return db.query(Calendario).filter(
        Calendario.padrao.is_(True), Calendario.ativo.is_(True)
    ).first()


def prazo_em(
    db: Session,
    inicio: datetime,
    horas: int,
    calendario: Optional[Calendario] = None,
) -> datetime:
    """Vencimento de um prazo de `horas` a partir de `inicio`.

    Sem calendário, são horas corridas. Com calendário, as horas viram dias
    úteis pela jornada configurada, e só dias úteis são contados.

    O limite de 3650 iterações evita laço infinito num calendário configurado
    sem nenhum dia útil — situação que só aparece por engano, mas que travaria
    o worker.
    """
    if horas is None or horas <= 0:
        return inicio
    if calendario is None:
        return inicio + timedelta(hours=horas)

    excecoes = _excecoes(db, calendario.id)
    jornada = max(1, calendario.horas_por_dia)

    dias_inteiros, resto = divmod(horas, jornada)
    atual = inicio
    restantes = dias_inteiros

    percorridos = 0
    while restantes > 0:
        atual += timedelta(days=1)
        percorridos += 1
        if percorridos > 3650:
            # Calendário sem dia útil: degrada para horas corridas em vez de
            # travar. Quem configurou vê o prazo estranho e corrige.
            return inicio + timedelta(hours=horas)
        if dia_util(atual.date(), calendario.dias_uteis, excecoes):
            restantes -= 1

    if resto:
        atual += timedelta(hours=resto)
        # Se o resto empurrou para um dia não útil, anda até o próximo útil.
        percorridos = 0
        while not dia_util(atual.date(), calendario.dias_uteis, excecoes):
            atual += timedelta(days=1)
            percorridos += 1
            if percorridos > 3650:
                return inicio + timedelta(hours=horas)

    return atual


def dias_uteis_entre(db: Session, inicio: date, fim: date,
                     calendario: Optional[Calendario] = None) -> int:
    """Dias úteis no intervalo [inicio, fim). Negativo se `fim` < `inicio`."""
    if fim == inicio:
        return 0
    sinal = 1 if fim > inicio else -1
    a, b = (inicio, fim) if sinal > 0 else (fim, inicio)

    if calendario is None:
        return (b - a).days * sinal

    excecoes = _excecoes(db, calendario.id)
    total = 0
    atual = a
    while atual < b:
        if dia_util(atual, calendario.dias_uteis, excecoes):
            total += 1
        atual += timedelta(days=1)
    return total * sinal


__all__ = [
    "Calendario",
    "ExcecaoCalendario",
    "prazo_em",
    "dias_uteis_entre",
    "dia_util",
    "calendario_padrao",
    "SEG_A_SEX",
    "TODOS_OS_DIAS",
]
