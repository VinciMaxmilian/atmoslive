"""Taxonomias que a aplicação referencia por slug (FASE 5).

O código nunca cita um ITEM pelo nome — só a taxonomia pela slug. Quais
disciplinas existem é decisão do administrador; que existe uma classificação
chamada "disciplina" é decisão da arquitetura.

Os itens abaixo são só a semente inicial de uma instalação nova. Podem ser
renomeados, desativados ou ampliados sem tocar no código.
"""

SLUG_DISCIPLINA = "disciplina"
SLUG_TIPO_DOCUMENTAL = "tipo_documental"
SLUG_CONFIDENCIALIDADE = "confidencialidade"
SLUG_CATEGORIA = "categoria"
SLUG_FINALIDADE = "finalidade"
SLUG_STATUS_DOCUMENTAL = "status_documental"

# slug -> (nome, descrição, hierárquica, [(código, nome), ...])
TAXONOMIAS_SEMENTE: dict[str, tuple[str, str, bool, list[tuple[str, str]]]] = {
    SLUG_DISCIPLINA: (
        "Disciplina",
        "Área de engenharia responsável pelo documento.",
        True,
        [
            ("CIV", "Civil"),
            ("MEC", "Mecânica"),
            ("TUB", "Tubulação"),
            ("ELE", "Elétrica"),
            ("INS", "Instrumentação"),
            ("AUT", "Automação"),
            ("PRO", "Processo"),
            ("SEG", "Segurança"),
        ],
    ),
    SLUG_TIPO_DOCUMENTAL: (
        "Tipo documental",
        "Natureza do documento. Não confundir com o Tipo de Documento que "
        "define o formulário dinâmico — ver docs/taxonomia.md.",
        False,
        [
            ("DWG", "Desenho"),
            ("MEM", "Memorial"),
            ("ESP", "Especificação"),
            ("LST", "Lista"),
            ("REL", "Relatório"),
            ("DAT", "Datasheet"),
            ("PRC", "Procedimento"),
            ("FLX", "Fluxograma"),
            ("MAN", "Manual"),
            ("CER", "Certificado"),
        ],
    ),
    SLUG_CONFIDENCIALIDADE: (
        "Confidencialidade",
        "Nível de sigilo. Classifica; quem controla o acesso é a ACL (FASE 1).",
        False,
        [
            ("PUB", "Público"),
            ("INT", "Interno"),
            ("RES", "Restrito"),
            ("CON", "Confidencial"),
        ],
    ),
    SLUG_CATEGORIA: (
        "Categoria",
        "Agrupamento livre por fase ou natureza do trabalho.",
        True,
        [
            ("PRJ", "Projeto"),
            ("CST", "Construção"),
            ("COM", "Comissionamento"),
            ("OPE", "Operação"),
            ("MAN", "Manutenção"),
        ],
    ),
    SLUG_FINALIDADE: (
        "Finalidade",
        "Motivo do envio. Usada pela GRD/Transmittal (FASE 23).",
        False,
        [
            ("APR", "Aprovação"),
            ("INF", "Informação"),
            ("COM", "Comentário"),
            ("CON", "Construção"),
            ("PRO", "Proposta"),
            ("ASB", "As-built"),
        ],
    ),
    SLUG_STATUS_DOCUMENTAL: (
        "Status documental",
        "Ciclo de vida do documento. Usado pela FASE 38 (obsolescência).",
        False,
        [
            ("VIG", "Vigente"),
            ("SUB", "Substituído"),
            ("OBS", "Obsoleto"),
            ("CAN", "Cancelado"),
        ],
    ),
}

# Valor inicial de `Documento.status_documental`.
STATUS_VIGENTE = "VIG"
CONFIDENCIALIDADE_PADRAO = "INT"
