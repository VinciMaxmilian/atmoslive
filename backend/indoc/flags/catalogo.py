"""Catálogo das funcionalidades ligáveis (FASE 96).

Catálogo FECHADO, declarado em código — como o `Action` da auditoria: a tela
de administração oferece exatamente o que o código sabe desligar. Uma flag
gravada com chave inventada não desligaria nada e daria a falsa impressão de
que desligou.

`padrao=True` em todas: sem linha gravada, a funcionalidade continua como era
antes da FASE 96. A flag só passa a valer quando um administrador mexe nela.

Flag não substitui a variável de ambiente que diz se a INFRAESTRUTURA existe
(`OCR_PROVIDER`, `IA_PROVIDER`, `DWG_CONVERSOR_CMD`…): a variável diz "esta
instalação consegue", a flag diz "esta instalação quer, e para quem".
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Funcionalidade:
    chave: str
    nome: str
    descricao: str
    # Onde a flag é aplicada — aparece na tela para o administrador saber o
    # que exatamente some quando desliga.
    efeito: str
    padrao: bool = True


CATALOGO: dict[str, Funcionalidade] = {f.chave: f for f in (
    Funcionalidade(
        "ocr", "OCR",
        "Reconhecimento de texto em PDF escaneado e imagem na extração de conteúdo.",
        "A extração passa a ignorar o OCR (o texto nativo continua sendo extraído). "
        "Vale para a instalação inteira: a extração roda em segundo plano, sem usuário.",
    ),
    Funcionalidade(
        "ia", "Inteligência artificial",
        "Assistente, resumo, comparação, sugestões de metadados e consulta estruturada.",
        "API /ia responde 404; menu do assistente e telas de IA somem.",
    ),
    Funcionalidade(
        "cad", "Visualização CAD",
        "Prévia de DXF, DWG, IFC, STEP e modelos 3D no navegador.",
        "O visualizador trata esses formatos como sem prévia; o download continua.",
    ),
    Funcionalidade(
        "portal", "Portal de fornecedores e clientes",
        "Acesso de usuários externos e a administração de organizações externas.",
        "Usuário externo deixa de entrar (403); API /portal responde 404, menos /portal/me.",
    ),
    Funcionalidade(
        "assinatura", "Assinatura eletrônica",
        "Assinar, verificar e revogar assinaturas de documento.",
        "API de assinaturas responde 404; o quadro de assinaturas some do documento.",
    ),
)}


def existe(chave: str) -> bool:
    return chave in CATALOGO


__all__ = ["CATALOGO", "Funcionalidade", "existe"]
