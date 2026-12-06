"""Permissões dos módulos novos (Pessoas e Atendimento).

O Documentos continua com a ACL hierárquica do Thoth (`indoc.permissions`),
que resolve permissão por ambiente/área/projeto/documento. Os módulos novos
não têm essa hierarquia: a permissão é global, no formato `modulo:acao`, e
é concedida pelos MESMOS perfis do núcleo (`PerfilPermissao`). Um perfil pode
misturar as duas famílias — "Gestor de RH" com `read` no Documentos e
`pessoas:editar`.

Sem imports da aplicação de propósito: `indoc.permissions.schemas` importa
daqui para aceitar estes códigos, e um ciclo derrubaria os dois.
"""

PESSOAS_LER = "pessoas:ler"
PESSOAS_EDITAR = "pessoas:editar"
PESSOAS_EXCLUIR = "pessoas:excluir"
PESSOAS_DOCUMENTOS = "pessoas:documentos"      # documentos/validades da pessoa
PESSOAS_FINANCEIRO = "pessoas:financeiro"
PESSOAS_CONFIGURAR = "pessoas:configurar"      # unidades, grupos, categorias, cursos
ATENDIMENTO_LER = "atendimento:ler"
ATENDIMENTO_RESPONDER = "atendimento:responder"
ATENDIMENTO_CONFIGURAR = "atendimento:configurar"
COMERCIAL_USAR = "comercial:usar"               # o representante: prospecta, roteiriza, registra
COMERCIAL_GERIR = "comercial:gerir"             # gestor: vê todos, comissões, base da Receita
PLATAFORMA_ADMIN = "plataforma:admin"           # módulos, licença, rótulos

PERMISSOES_MODULOS: dict[str, str] = {
    PESSOAS_LER: "Ver pessoas e seus vínculos",
    PESSOAS_EDITAR: "Cadastrar e editar pessoas, vínculos, presenças",
    PESSOAS_EXCLUIR: "Excluir pessoas",
    PESSOAS_DOCUMENTOS: "Gerir documentos e validades das pessoas",
    PESSOAS_FINANCEIRO: "Ver e lançar contribuições e despesas",
    PESSOAS_CONFIGURAR: "Configurar unidades, grupos, categorias e cursos",
    ATENDIMENTO_LER: "Ver conversas do atendimento",
    ATENDIMENTO_RESPONDER: "Responder, transferir e encerrar conversas",
    ATENDIMENTO_CONFIGURAR: "Configurar assistente, equipes, canais e base de conhecimento",
    COMERCIAL_USAR: "Comercial: prospectar, montar rotas e registrar visitas, vendas e despesas (os próprios)",
    COMERCIAL_GERIR: "Comercial: ver todos os representantes, comissões e a base da Receita",
    PLATAFORMA_ADMIN: "Administrar módulos, licença e rótulos",
}

# Curinga por módulo: "pessoas:*" concede todas as ações do módulo.
CURINGAS = {"pessoas:*", "atendimento:*", "comercial:*", "plataforma:*"}


def valida(codigo: str) -> bool:
    return codigo in PERMISSOES_MODULOS or codigo in CURINGAS


PERFIS_MODULOS: dict[str, tuple[str, tuple[str, ...]]] = {
    "gestor_pessoas": (
        "Pessoas: acesso completo ao cadastro, documentos, presenças e financeiro.",
        ("pessoas:*",),
    ),
    "secretaria_pessoas": (
        "Pessoas: cadastra e atualiza pessoas e presenças, sem excluir nem ver financeiro.",
        (PESSOAS_LER, PESSOAS_EDITAR, PESSOAS_DOCUMENTOS),
    ),
    "consulta_pessoas": (
        "Pessoas: somente leitura.",
        (PESSOAS_LER,),
    ),
    "atendente": (
        "Atendimento: acompanha e responde conversas.",
        (ATENDIMENTO_LER, ATENDIMENTO_RESPONDER),
    ),
    "gestor_atendimento": (
        "Atendimento: acesso completo, inclusive configuração do assistente.",
        ("atendimento:*",),
    ),
    "representante": (
        "Comercial: representante — prospecta, monta rotas, registra visitas, vendas e despesas.",
        (COMERCIAL_USAR,),
    ),
    "gestor_comercial": (
        "Comercial: gestor da equipe de representantes.",
        ("comercial:*",),
    ),
}
