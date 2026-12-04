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
    modulos: int                 # quantos módulos o plano cobre
    desconto_padrao: float       # % sobre a soma dos módulos
    integracoes: bool            # integrações entre módulos liberadas


# O plano é CONSEQUÊNCIA de quantos módulos estão ligados, não uma escolha
# separada: guardar os dois abriria espaço para discordarem ("Essencial" com
# três módulos ativos).
PLANOS: dict[str, Plano] = {p.chave: p for p in (
    Plano("essencial", "Essencial", 1, 0.0, False),
    Plano("combo", "Combo", 2, 10.0, False),
    Plano("completo", "Completo", 3, 20.0, True),
)}


def plano_para(qtd_modulos: int) -> Plano | None:
    for p in PLANOS.values():
        if p.modulos == qtd_modulos:
            return p
    return None


@dataclass(frozen=True)
class Integracao:
    chave: str
    nome: str
    descricao: str
    exige: tuple[str, ...] = field(default_factory=tuple)


INTEGRACOES: dict[str, Integracao] = {i.chave: i for i in (
    Integracao("pasta_pessoa", "Pasta da pessoa no Documentos",
               "Cada pessoa tem uma pasta no Documentos (contrato, ASO, certificados).",
               (DOCUMENTOS, PESSOAS)),
    Integracao("busca_unica", "Busca única",
               "Procurar uma pessoa traz também os documentos dela.",
               (DOCUMENTOS, PESSOAS)),
    Integracao("atendimento_documentos", "Atendimento usa os documentos",
               "O assistente responde dúvidas com os documentos do Documentos.",
               (ATENDIMENTO, DOCUMENTOS)),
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
