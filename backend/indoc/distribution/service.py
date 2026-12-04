"""Resolução da matriz de distribuição (FASE 11).

## O projeto com matriz própria não herda a global

Mesma queda dos pesos de avanço, da baseline e dos templates de código: o
específico manda, o global é a rede. Um projeto que tem ao menos uma regra
ativa usa **só** as suas.

Somar as duas seria mais cômodo no primeiro dia e impossível no segundo: tirar
um destinatário global de um único projeto exigiria regra de exclusão, e a
matriz viraria uma segunda ACL com deny. Quem quer as linhas globais num
projeto com matriz própria as repete — e a tela mostra o que está valendo.

## Hierarquia da taxonomia

Uma regra para "Elétrica" casa com um documento de "Elétrica / Alta Tensão":
quem recebe a disciplina recebe as subdisciplinas. O contrário não vale — a
regra de "Alta Tensão" não pega um documento classificado só como "Elétrica".

## Quem não tem acesso não é adicionado

A matriz pode apontar para alguém que não lê o documento — um grupo que ganhou
um membro de fora do projeto, uma organização cujo acesso ao portal expirou.
Adicioná-lo produziria uma GRD que o destinatário não consegue abrir. A
sugestão mostra essas pessoas com o motivo, e a aplicação as deixa de fora: a
correção é dar o acesso, não mandar mesmo assim.
"""
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy.orm import Session, joinedload

from indoc.distribution.models import RegraDistribuicao, TipoDestinatario
from indoc.documents.models import Documento
from indoc.permissions.constants import Permission
from indoc.taxonomy.models import TaxonomyItem
from indoc.users.models import User

# Mesmo teto do `TaxonomyItem.caminho`: um parent_id circular gravado à mão
# não pode travar a resolução.
_PROFUNDIDADE_MAXIMA = 10


def regras_aplicaveis(db: Session, projeto_id: Optional[int]) -> list[RegraDistribuicao]:
    """As regras ativas que valem para o projeto: as dele ou, sem elas, as globais."""
    base = db.query(RegraDistribuicao).options(
        joinedload(RegraDistribuicao.finalidade),
    ).filter(RegraDistribuicao.ativo.is_(True))

    if projeto_id is not None:
        proprias = base.filter(RegraDistribuicao.projeto_id == projeto_id).order_by(
            RegraDistribuicao.id
        ).all()
        if proprias:
            return proprias
    return base.filter(RegraDistribuicao.projeto_id.is_(None)).order_by(
        RegraDistribuicao.id
    ).all()


def usa_matriz_propria(db: Session, projeto_id: int) -> bool:
    return db.query(RegraDistribuicao.id).filter(
        RegraDistribuicao.projeto_id == projeto_id,
        RegraDistribuicao.ativo.is_(True),
    ).first() is not None


def cadeia(item: Optional[TaxonomyItem]) -> set[int]:
    """O item e todos os seus ancestrais."""
    ids: set[int] = set()
    atual = item
    for _ in range(_PROFUNDIDADE_MAXIMA):
        if atual is None:
            break
        ids.add(atual.id)
        atual = atual.pai
    return ids


def casa(regra: RegraDistribuicao, disciplinas: set[int], tipos: set[int]) -> bool:
    """A regra vale para um documento com estas cadeias de disciplina e tipo?"""
    if regra.disciplina_id is not None and regra.disciplina_id not in disciplinas:
        return False
    if regra.tipo_documental_id is not None and regra.tipo_documental_id not in tipos:
        return False
    return True


def usuarios_da_regra(db: Session, regra: RegraDistribuicao) -> list[User]:
    """Resolve o destinatário para usuários ativos, no momento da chamada.

    Grupo inativo e organização inativa não resolvem para ninguém: desativar
    é a forma de suspender a distribuição sem apagar a configuração.
    """
    from indoc.permissions.models import Grupo, UsuarioGrupo
    from indoc.portal.models import OrganizacaoExterna

    q = db.query(User).filter(User.is_active.is_(True))
    tipo, alvo = regra.destinatario_tipo, regra.destinatario_id

    if tipo == TipoDestinatario.USUARIO:
        return q.filter(User.id == alvo).all()
    if tipo == TipoDestinatario.GRUPO:
        return (
            q.join(UsuarioGrupo, UsuarioGrupo.usuario_id == User.id)
            .join(Grupo, Grupo.id == UsuarioGrupo.grupo_id)
            .filter(Grupo.id == alvo, Grupo.ativo.is_(True))
            .order_by(User.username).all()
        )
    if tipo == TipoDestinatario.ORGANIZACAO:
        return (
            q.join(OrganizacaoExterna, OrganizacaoExterna.id == User.organizacao_externa_id)
            .filter(OrganizacaoExterna.id == alvo, OrganizacaoExterna.ativo.is_(True))
            .order_by(User.username).all()
        )
    return []


def nome_do_destinatario(db: Session, tipo: str, alvo: int) -> Optional[str]:
    """Rótulo legível do destinatário, ou `None` se ele não existe mais."""
    from indoc.permissions.models import Grupo
    from indoc.portal.models import OrganizacaoExterna

    modelo, coluna = {
        TipoDestinatario.USUARIO: (User, User.username),
        TipoDestinatario.GRUPO: (Grupo, Grupo.nome),
        TipoDestinatario.ORGANIZACAO: (OrganizacaoExterna, OrganizacaoExterna.nome),
    }.get(tipo, (None, None))
    if modelo is None:
        return None
    linha = db.query(coluna).filter(modelo.id == alvo).first()
    return linha[0] if linha else None


@dataclass
class Sugestao:
    """Um usuário que a matriz manda incluir, e por quê."""

    usuario: User
    regras: list[RegraDistribuicao] = field(default_factory=list)
    documentos: list[int] = field(default_factory=list)
    sem_acesso: list[int] = field(default_factory=list)

    @property
    def tem_acesso(self) -> bool:
        return not self.sem_acesso


def sugerir(
    db: Session, projeto_id: int, documentos: list[Documento]
) -> list[Sugestao]:
    """Quem deve receber estes documentos, segundo a matriz do projeto.

    Um usuário que casa por mais de uma regra (está no grupo Mecânica E no
    Controle Documental) aparece uma vez, com as duas regras listadas.
    """
    from indoc.permissions.service import PermissionService
    from indoc.permissions.service import documento as rec_documento

    regras = regras_aplicaveis(db, projeto_id)
    if not regras or not documentos:
        return []

    usuarios_por_regra = {r.id: usuarios_da_regra(db, r) for r in regras}
    sugestoes: dict[int, Sugestao] = {}

    for doc in documentos:
        disciplinas = cadeia(doc.disciplina)
        tipos = cadeia(doc.tipo_documental)
        for regra in regras:
            if not casa(regra, disciplinas, tipos):
                continue
            for usuario in usuarios_por_regra[regra.id]:
                s = sugestoes.setdefault(usuario.id, Sugestao(usuario=usuario))
                if regra not in s.regras:
                    s.regras.append(regra)
                if doc.id not in s.documentos:
                    s.documentos.append(doc.id)

    # Acesso conferido com a ACL do DESTINATÁRIO, documento a documento — um
    # deny no nível do documento vale aqui como em qualquer outro lugar.
    for s in sugestoes.values():
        perms = PermissionService(db, s.usuario)
        s.sem_acesso = [
            doc_id for doc_id in s.documentos
            if not perms.pode(Permission.READ, rec_documento(doc_id))
        ]

    return sorted(sugestoes.values(), key=lambda s: s.usuario.username)


def documentos_da_grd(db: Session, grd) -> list[Documento]:
    ids = [item.documento_id for item in grd.itens]
    if not ids:
        return []
    return db.query(Documento).options(
        joinedload(Documento.disciplina), joinedload(Documento.tipo_documental)
    ).filter(Documento.id.in_(ids)).all()


def aplicar_em_grd(db: Session, grd, sugestoes: list[Sugestao]) -> tuple[list[User], list[Sugestao]]:
    """Inclui na GRD os sugeridos com acesso. Devolve (adicionados, ignorados).

    Quem já é destinatário não é duplicado nem conta como adicionado. Quem não
    tem acesso a algum documento fica de fora — ver a nota no topo.
    """
    from indoc.transmittal.models import TransmittalDestinatario

    atuais = {d.usuario_id for d in grd.destinatarios}
    adicionados, ignorados = [], []
    for s in sugestoes:
        if s.usuario.id in atuais:
            continue
        if not s.tem_acesso:
            ignorados.append(s)
            continue
        db.add(TransmittalDestinatario(transmittal_id=grd.id, usuario_id=s.usuario.id))
        atuais.add(s.usuario.id)
        adicionados.append(s.usuario)
    db.flush()
    return adicionados, ignorados


__all__ = [
    "Sugestao", "aplicar_em_grd", "cadeia", "casa", "documentos_da_grd",
    "nome_do_destinatario", "regras_aplicaveis", "sugerir", "usa_matriz_propria",
    "usuarios_da_regra",
]
