"""Customização de tela e regras de negócio (FASES 46 e 48).

## Layout de campo sistêmico (FASE 46)

Os campos sistêmicos (`Documento.CAMPOS_SISTEMICOS`) são colunas fixas, mas a
TELA deles é configurável por tipo de documento: rótulo, visível, obrigatório,
seção e ordem. Sem linha de layout, vale o padrão (visível, opcional, rótulo
de `CAMPOS_SISTEMICOS`). `codigo` e `nome` não podem ser ocultados — sem eles
o documento não é identificável.

## Regra de negócio (FASE 48)

Independente do workflow: avaliada quando metadados ou campos do documento
são SALVOS. Condição na mesma DSL JSON do motor de regras (sem `eval`) e um
efeito declarativo:

| efeito | o que faz |
|---|---|
| `exigir` | o `campo` passa a ser obrigatório |
| `bloquear` | recusa a gravação com a `mensagem` |
| `avisar` | grava, mas devolve a `mensagem` como aviso |

O exemplo do plano — "SE tipo == Desenho ENTÃO disciplina obrigatório" — é:

    condicao = {"campo": "tipo_documental", "op": "==", "valor": "DWG"}
    efeito   = {"tipo": "exigir", "campo": "disciplina_id"}

"Enviar para aprovação gerencial se valor > X" é roteamento, e já mora nas
condições de transição do workflow (FASE 9) — a mesma DSL.
"""
from sqlalchemy import JSON, Boolean, Column, DateTime, ForeignKey, Integer, String, UniqueConstraint

from indoc.core.database import Base
from indoc.core.time import utcnow


class LayoutCampo(Base):
    __tablename__ = "layout_campos"

    id = Column(Integer, primary_key=True)
    tipo_documento_id = Column(Integer, ForeignKey("tipos_documento.id"), nullable=False, index=True)
    campo = Column(String(60), nullable=False)   # chave de CAMPOS_SISTEMICOS
    rotulo = Column(String(200), nullable=True)
    visivel = Column(Boolean, nullable=False, default=True)
    obrigatorio = Column(Boolean, nullable=False, default=False)
    secao = Column(String(100), nullable=True)
    ordem = Column(Integer, nullable=False, default=0)

    __table_args__ = (UniqueConstraint("tipo_documento_id", "campo", name="uq_layout_tipo_campo"),)


class RegraNegocio(Base):
    __tablename__ = "regras_negocio"

    id = Column(Integer, primary_key=True)
    nome = Column(String(200), nullable=False)
    # Escopo. Nulo = qualquer.
    tipo_documento_id = Column(Integer, ForeignKey("tipos_documento.id"), nullable=True)
    projeto_id = Column(Integer, ForeignKey("projetos.id"), nullable=True)
    condicao_json = Column(JSON, nullable=True)
    efeito_json = Column(JSON, nullable=False)
    ativo = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    created_by_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)


__all__ = ["LayoutCampo", "RegraNegocio"]
