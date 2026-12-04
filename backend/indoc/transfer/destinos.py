"""Campos do Indoc que uma coluna da planilha pode alimentar (FASES 57/58/83).

É o contrato entre importação, exportação e migração: a exportação escreve
`metadados.csv` com estes nomes de coluna, e a sugestão de mapeamento da
importação os reconhece — o ZIP exportado volta sem mapear nada à mão.

Campo dinâmico do form builder (FASE 47) entra como `campo:<Nome>`.
"""
import re
import unicodedata
from typing import Optional

PREFIXO_CAMPO = "campo:"

# destino -> (rótulo, aceito só na migração)
DESTINOS: dict[str, tuple[str, bool]] = {
    "codigo": ("Código documental", False),
    "nome": ("Título", False),
    "projeto": ("Projeto (id, código ou nome)", False),
    "tipo_documento": ("Tipo de documento (formulário)", False),
    "descricao": ("Descrição", False),
    "disciplina": ("Disciplina (código ou nome)", False),
    "tipo_documental": ("Tipo documental (código ou nome)", False),
    "categoria": ("Categoria (código ou nome)", False),
    "confidencialidade": ("Confidencialidade (código ou nome)", False),
    "status_documental": ("Status documental (VIG, SUB, OBS, CAN)", False),
    "data_emissao": ("Data de emissão", False),
    "data_prevista": ("Data prevista", False),
    "data_real": ("Data real", False),
    "data_aprovacao_prevista": ("Aprovação prevista", False),
    "data_aprovacao_real": ("Aprovação real", False),
    "responsavel": ("Responsável (usuário ou e-mail)", False),
    "originador": ("Originador (usuário ou e-mail)", False),
    "aprovador": ("Aprovador (usuário ou e-mail)", False),
    "idioma": ("Idioma", False),
    "formato": ("Formato", False),
    "paginas": ("Páginas", False),
    "notas": ("Notas", False),
    "arquivo": ("Arquivo(s) dentro do ZIP", False),
    "observacao": ("Observação do arquivo", False),
    "revisao": ("Revisão (rótulo na origem)", False),
    # ── FASE 83: só a migração preserva o passado ──
    "descricao_revisao": ("Descrição da revisão", True),
    "status_revisao": ("Status da revisão", True),
    "data_revisao": ("Data da revisão", True),
    "data_criacao": ("Data de criação na origem", True),
    "autor_revisao": ("Autor da revisão (usuário ou e-mail)", True),
    "atividade": ("Etapa do workflow (nome da atividade)", True),
}

# Datas: o que a validação converte para `date`.
DESTINOS_DATA = ("data_emissao", "data_prevista", "data_real", "data_aprovacao_prevista",
                 "data_aprovacao_real", "data_revisao", "data_criacao")
DESTINOS_USUARIO = ("responsavel", "originador", "aprovador", "autor_revisao")
# destino -> slug da taxonomia (FASE 5)
DESTINOS_TAXONOMIA = {
    "disciplina": "disciplina",
    "tipo_documental": "tipo_documental",
    "categoria": "categoria",
    "confidencialidade": "confidencialidade",
}

# Sinônimos comuns de cabeçalho em GEDs e planilhas de controle documental.
ALIASES: dict[str, tuple[str, ...]] = {
    "codigo": ("codigo", "codigo documental", "cod", "numero", "numero documento",
               "n documento", "document number", "doc number", "code", "documento"),
    "nome": ("nome", "titulo", "title", "descricao do documento", "name"),
    "projeto": ("projeto", "project", "obra", "contrato", "projeto id"),
    "tipo_documento": ("tipo documento", "tipo de documento", "formulario", "template"),
    "descricao": ("descricao", "description", "resumo"),
    "disciplina": ("disciplina", "discipline", "especialidade"),
    "tipo_documental": ("tipo documental", "tipo", "document type", "doc type", "tipo doc"),
    "categoria": ("categoria", "category"),
    "confidencialidade": ("confidencialidade", "classificacao", "sigilo", "confidentiality"),
    "status_documental": ("status documental", "status", "situacao", "estado"),
    "data_emissao": ("data emissao", "emissao", "data de emissao", "issue date", "emitido em"),
    "data_prevista": ("data prevista", "previsto", "planned date", "previsao"),
    "data_real": ("data real", "realizado", "actual date"),
    "data_aprovacao_prevista": ("aprovacao prevista", "data aprovacao prevista"),
    "data_aprovacao_real": ("aprovacao real", "data aprovacao real", "data aprovacao",
                            "aprovado em"),
    "responsavel": ("responsavel", "owner", "responsible"),
    "originador": ("originador", "autor", "author", "elaborador", "criado por"),
    "aprovador": ("aprovador", "approver", "aprovado por"),
    "idioma": ("idioma", "language", "lingua"),
    "formato": ("formato", "format", "tamanho folha"),
    "paginas": ("paginas", "pages", "folhas", "n paginas"),
    "notas": ("notas", "notes", "observacoes", "comentarios"),
    "arquivo": ("arquivo", "arquivos", "file", "files", "caminho", "path", "caminho no pacote",
                "anexo"),
    "observacao": ("observacao", "obs"),
    "revisao": ("revisao", "rev", "revision", "versao"),
    "descricao_revisao": ("descricao revisao", "descricao da revisao", "motivo revisao"),
    "status_revisao": ("status revisao", "status da revisao"),
    "data_revisao": ("data revisao", "data da revisao", "revision date"),
    "data_criacao": ("data criacao", "criado em", "created", "data de cadastro", "cadastro"),
    "autor_revisao": ("autor revisao", "revisado por"),
    "atividade": ("atividade", "etapa", "fase do workflow", "workflow"),
}


def chave(texto: str) -> str:
    """Cabeçalho comparável: sem acento, minúsculo, só letras/números/espaço."""
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = "".join(c for c in texto if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", " ", texto).strip()


_POR_ALIAS = {chave(a): d for d, aliases in ALIASES.items() for a in aliases}
_POR_ALIAS.update({chave(d): d for d in DESTINOS})
_POR_ALIAS.update({chave(rotulo): d for d, (rotulo, _) in DESTINOS.items()})


def destino_valido(destino: str, migracao: bool) -> bool:
    if destino.startswith(PREFIXO_CAMPO):
        return bool(destino[len(PREFIXO_CAMPO):].strip())
    if destino not in DESTINOS:
        return False
    return migracao or not DESTINOS[destino][1]


def sugerir(colunas: list[str], migracao: bool, campos_dinamicos: list[str] = ()) -> dict:
    """{coluna: destino} pelo nome do cabeçalho. Um destino só uma vez."""
    dinamicos = {chave(n): f"{PREFIXO_CAMPO}{n}" for n in campos_dinamicos}
    usados: set[str] = set()
    sugestao: dict[str, str] = {}
    for coluna in colunas:
        k = chave(coluna)
        if coluna.strip().lower().startswith(PREFIXO_CAMPO):
            destino: Optional[str] = f"{PREFIXO_CAMPO}{coluna.split(':', 1)[1].strip()}"
        else:
            # Campo dinâmico de mesmo nome vence o sinônimo: quem criou o
            # campo "Contrato" quer a coluna "Contrato" nele, não no projeto.
            destino = dinamicos.get(k) or _POR_ALIAS.get(k)
        if destino and destino not in usados and destino_valido(destino, migracao):
            sugestao[coluna] = destino
            usados.add(destino)
    return sugestao


def catalogo(migracao: bool) -> list[dict]:
    return [{"destino": d, "rotulo": rotulo, "so_migracao": so_migracao}
            for d, (rotulo, so_migracao) in DESTINOS.items() if migracao or not so_migracao]


# Colunas de `metadados.csv` da exportação — na ordem em que saem.
COLUNAS_EXPORTACAO = (
    "codigo", "nome", "projeto", "tipo_documento", "revisao", "descricao", "disciplina",
    "tipo_documental", "categoria", "confidencialidade", "status_documental",
    "data_emissao", "data_prevista", "data_real", "data_aprovacao_prevista",
    "data_aprovacao_real", "responsavel", "originador", "aprovador", "idioma", "formato",
    "paginas", "notas", "status_revisao", "data_revisao", "data_criacao", "arquivo",
)


__all__ = ["DESTINOS", "DESTINOS_DATA", "DESTINOS_USUARIO", "DESTINOS_TAXONOMIA",
           "PREFIXO_CAMPO", "COLUNAS_EXPORTACAO", "catalogo", "chave", "destino_valido",
           "sugerir"]
