"""Rótulos configuráveis por cliente.

O código fala em pessoa, unidade, grupo, encontro; cada segmento chama isso
de um jeito. A interface pede `/plataforma/rotulos` e usa o que vier.
"""
from sqlalchemy.orm import Session

from atmos.plataforma.models import Rotulo

CHAVES = ("pessoa", "unidade", "grupo", "encontro", "categoria", "curso", "turma",
          "contribuicao", "comunicado", "responsavel", "conversa", "equipe")

PADRAO: dict[str, tuple[str, str]] = {
    "pessoa": ("Pessoa", "Pessoas"),
    "unidade": ("Unidade", "Unidades"),
    "grupo": ("Grupo", "Grupos"),
    "encontro": ("Encontro", "Encontros"),
    "categoria": ("Categoria", "Categorias"),
    "curso": ("Curso", "Cursos"),
    "turma": ("Turma", "Turmas"),
    "contribuicao": ("Contribuição", "Contribuições"),
    "comunicado": ("Comunicado", "Comunicados"),
    "responsavel": ("Responsável", "Responsáveis"),
    "conversa": ("Conversa", "Conversas"),
    "equipe": ("Equipe", "Equipes"),
}

PRESETS: dict[str, dict[str, tuple[str, str]]] = {
    "empresa": {
        "pessoa": ("Colaborador", "Colaboradores"),
        "unidade": ("Filial", "Filiais"),
        "grupo": ("Departamento", "Departamentos"),
        "encontro": ("Reunião", "Reuniões"),
        "categoria": ("Vínculo", "Vínculos"),
        "curso": ("Treinamento", "Treinamentos"),
        "responsavel": ("Gestor", "Gestores"),
        "contribuicao": ("Lançamento", "Lançamentos"),
    },
    "igreja": {
        "pessoa": ("Membro", "Membros"),
        "unidade": ("Congregação", "Congregações"),
        "grupo": ("Ministério", "Ministérios"),
        "encontro": ("Culto", "Cultos"),
        "categoria": ("Tipo de membro", "Tipos de membro"),
        "curso": ("Escola", "Escolas"),
        "responsavel": ("Líder", "Líderes"),
        "contribuicao": ("Oferta", "Ofertas"),
    },
    "escola": {
        "pessoa": ("Aluno", "Alunos"),
        "unidade": ("Unidade", "Unidades"),
        "grupo": ("Série", "Séries"),
        "encontro": ("Aula", "Aulas"),
        "categoria": ("Perfil", "Perfis"),
        "curso": ("Curso", "Cursos"),
        "responsavel": ("Professor", "Professores"),
        "contribuicao": ("Mensalidade", "Mensalidades"),
    },
    "associacao": {
        "pessoa": ("Associado", "Associados"),
        "unidade": ("Núcleo", "Núcleos"),
        "grupo": ("Comissão", "Comissões"),
        "encontro": ("Assembleia", "Assembleias"),
        "categoria": ("Categoria", "Categorias"),
        "responsavel": ("Coordenador", "Coordenadores"),
        "contribuicao": ("Mensalidade", "Mensalidades"),
    },
    "outro": {},
}


def efetivos(db: Session, segmento: str) -> dict[str, dict[str, str]]:
    """Padrão < preset do segmento < o que a organização gravou."""
    base = dict(PADRAO)
    base.update(PRESETS.get(segmento, {}))
    for r in db.query(Rotulo).all():
        base[r.chave] = (r.singular, r.plural)
    return {k: {"singular": s, "plural": p} for k, (s, p) in base.items()}


def gravar(db: Session, valores: dict[str, dict[str, str]]) -> None:
    for chave, v in valores.items():
        if chave not in CHAVES:
            raise ValueError(f"rótulo desconhecido: {chave}")
        r = db.get(Rotulo, chave)
        if r is None:
            r = Rotulo(chave=chave, singular=v["singular"], plural=v["plural"])
            db.add(r)
        else:
            r.singular, r.plural = v["singular"], v["plural"]
    db.commit()


def restaurar(db: Session) -> None:
    """Volta ao preset do segmento (apaga o que foi personalizado)."""
    db.query(Rotulo).delete()
    db.commit()
