"""Estado gravado das feature flags (FASE 96).

Uma linha por funcionalidade do catálogo (`indoc/flags/catalogo.py`), criada
só quando o administrador mexe nela. Sem linha, vale o padrão do catálogo.

## Público

`habilitada=False` desliga para todos. Com `habilitada=True`:

- listas de público vazias → ligada para todos;
- alguma lista preenchida → ligada só para quem estiver em ALGUMA delas
  (usuário listado, membro de grupo listado ou com perfil listado).

É o "habilitar gradualmente" do plano: liga para o grupo piloto, depois para
todos. Listas em JSON e não em tabela de associação porque são curtas, lidas
inteiras de uma vez (e cacheadas) e nunca consultadas ao contrário — ninguém
pergunta "quais flags tem o grupo X".
"""
from sqlalchemy import JSON, Boolean, Column, DateTime, ForeignKey, Integer, String, Text

from indoc.core.database import Base
from indoc.core.time import utcnow


class FeatureFlag(Base):
    __tablename__ = "feature_flags"

    id = Column(Integer, primary_key=True)
    chave = Column(String(60), nullable=False, unique=True)
    habilitada = Column(Boolean, nullable=False, default=True)
    perfis_json = Column(JSON, nullable=True)     # ids de Perfil
    grupos_json = Column(JSON, nullable=True)     # ids de Grupo
    usuarios_json = Column(JSON, nullable=True)   # ids de User
    observacao = Column(Text, nullable=True)
    atualizado_em = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)
    atualizado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)


__all__ = ["FeatureFlag"]
