"""Catálogo fechado de módulos, planos e integrações.

Declarado em código pelo mesmo motivo do catálogo de flags do Thoth: a tela
de administração oferece exatamente o que o código sabe ligar e desligar.
"""
from dataclasses import dataclass, field

DOCUMENTOS = "documentos"
PESSOAS = "pessoas"
ATENDIMENTO = "atendimento"


@dataclass(frozen=True)
class Modulo:
    chave: str
    nome: str
    origem: str          # sistema de onde o módulo veio
    descricao: str
    # Como o módulo cobra: a métrica que vai para a fatura.
    metrica: str
    metrica_nome: str


MODULOS: dict[str, Modulo] = {m.chave: m for m in (
    Modulo(DOCUMENTOS, "Documentos", "Thoth",
           "Gestão e versionamento de documentos.",
           "usuarios", "usuários ativos"),
    Modulo(PESSOAS, "Pessoas", "Irenio",
           "Cadastro, documentação e dados de pessoas: funcionários, membros, "
           "alunos ou associados.",
           "pessoas", "pessoas cadastradas"),
    Modulo(ATENDIMENTO, "Atendimento", "Automa",
           "Atendimento automatizado ao cliente (WhatsApp, Instagram e site).",
           "conversas_mes", "conversas no mês"),
)}

ORDEM_MODULOS = (DOCUMENTOS, PESSOAS, ATENDIMENTO)


@dataclass(frozen=True)
class Plano:
    chave: str
    nome: str
    nivel: int
    modulos: tuple[str, ...]
    ia: bool                     # IA em todos os módulos
    descricao: str


# Planos CUMULATIVOS: cada um contém o anterior. A porta de entrada é o
# Pessoas (Irenio); depois entra o Documentos (Thoth), depois o Atendimento
# (Automa), e o plano mais alto liga a IA em tudo — assistente e consulta do
# Documentos, resposta automática do Atendimento, resumo da ficha no Pessoas.
PLANOS: dict[str, Plano] = {p.chave: p for p in (
    Plano("essencial", "Essencial", 1, (PESSOAS,), False,
          "Cadastro, documentação e dados de pessoas."),
    Plano("profissional", "Profissional", 2, (PESSOAS, DOCUMENTOS), False,
          "Pessoas + gestão e versionamento de documentos, com a pasta de cada pessoa."),
    Plano("completo", "Completo", 3, (PESSOAS, DOCUMENTOS, ATENDIMENTO), False,
          "Pessoas + Documentos + atendimento ao cliente (WhatsApp, Instagram, site) por atendentes."),
    Plano("premium", "Premium", 4, (PESSOAS, DOCUMENTOS, ATENDIMENTO), True,
          "Tudo, com IA: assistente nos documentos, atendimento automático e resumos de pessoas."),
)}

ORDEM_PLANOS = ("essencial", "profissional", "completo", "premium")

# Recursos que não são módulo: ligam por plano.
RECURSO_IA = "ia"


@dataclass(frozen=True)
class Integracao:
    chave: str
    nome: str
    descricao: str
    exige: tuple[str, ...] = field(default_factory=tuple)
    exige_ia: bool = False


INTEGRACOES: dict[str, Integracao] = {i.chave: i for i in (
    Integracao("pasta_pessoa", "Pasta da pessoa no Documentos",
               "Cada pessoa tem uma pasta no Documentos (contrato, ASO, certificados).",
               (DOCUMENTOS, PESSOAS)),
    Integracao("busca_unica", "Busca única",
               "Procurar uma pessoa traz também os documentos dela.",
               (DOCUMENTOS, PESSOAS)),
    Integracao("atendimento_documentos", "Atendimento usa os documentos",
               "O assistente responde dúvidas com os documentos do Documentos.",
               (ATENDIMENTO, DOCUMENTOS), exige_ia=True),
    Integracao("atendimento_pessoas", "Atendimento consulta o cadastro",
               "O atendimento identifica a pessoa pelo telefone e registra pedidos na ficha.",
               (ATENDIMENTO, PESSOAS)),
)}

# Limites que uma licença pode impor. Ausente = sem limite.
LIMITES = {
    "usuarios": "Usuários ativos",
    "armazenamento_mb": "Armazenamento (MB)",
    "pessoas": "Pessoas cadastradas",
    "conversas_mes": "Conversas por mês",
}
