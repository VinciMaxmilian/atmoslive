"""Versões de configuração (FASE 82).

Uma linha = a fotografia COMPLETA de uma configuração (um escopo: um fluxo,
uma taxonomia, a matriz de distribuição de um projeto…) logo depois de um
commit que a alterou. Imutável: não há endpoint que edite ou apague versão —
"nunca alterar retroativamente histórico". Restaurar a v3 cria a v8 com o
conteúdo da v3.

## Por que não reaproveitar o `before/after` da auditoria

A auditoria (FASE 3) guarda o DELTA de uma operação, com os campos que o
chamador escolheu, sanitizado, e só nos pontos que a registram — mover um nó
no editor, criar uma transição ou trocar a ordem de uma atividade são
registros soltos (ou nenhum). Reconstruir "como estava o fluxo 7 no dia 3"
exigiria reaplicar deltas parciais desde o início, e bastaria um ponto sem
registro para o resultado estar errado sem ninguém perceber.

A versão guarda o ESTADO inteiro do escopo, o que torna diff e restauração
triviais e verificáveis. O que a auditoria já tem (IP, user-agent, sessão) não
é copiado: a versão guarda só `autor_id` e `request_id`, que levam ao registro
de auditoria da mesma requisição quando houver.
"""
from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
)

from indoc.core.database import Base
from indoc.core.time import utcnow


class ConfigVersao(Base):
    __tablename__ = "config_versoes"

    id = Column(Integer, primary_key=True)
    # Tipo de configuração (`indoc/configversions/escopos.py`) e qual delas:
    # o id do fluxo, da taxonomia, do projeto… 0 = a configuração global.
    escopo = Column(String(40), nullable=False)
    chave = Column(Integer, nullable=False)
    numero = Column(Integer, nullable=False)
    # Nome legível congelado (o fluxo pode ser renomeado ou excluído depois).
    rotulo = Column(String(300), nullable=True)
    conteudo_json = Column(JSON, nullable=False)
    # sha256 do conteúdo canônico: commit que não mudou nada não vira versão.
    hash = Column(String(64), nullable=False)
    # edicao | restauracao | captura | template
    origem = Column(String(30), nullable=False, default="edicao")
    restaurada_de_id = Column(Integer, ForeignKey("config_versoes.id"), nullable=True)
    autor_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    request_id = Column(String(64), nullable=True)
    criado_em = Column(DateTime, nullable=False, default=utcnow)

    # Sem unique em (escopo, chave, numero) de propósito: a versão entra na
    # transação da alteração, e duas edições concorrentes do mesmo fluxo
    # disputariam o mesmo número — com unique, uma delas teria a OPERAÇÃO de
    # negócio recusada por causa do histórico. Empate de número se desfaz pelo id.
    __table_args__ = (
        Index("ix_config_versao_escopo_chave", "escopo", "chave", "numero"),
    )


# Registra os eventos do ORM que criam as versões. Aqui, e não no router, para
# valer em todo processo que importa `models` — API, worker, scripts.
from indoc.configversions import ganchos  # noqa: E402,F401

__all__ = ["ConfigVersao"]
