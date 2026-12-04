"""PermissionService — o único lugar que decide se alguém pode algo.

A FASE 1 exige que nenhum endpoint replique lógica de autorização. Tudo passa
por aqui.

## Ordem de resolução

Um recurso é resolvido para a sua cadeia de ancestrais, do mais amplo ao mais
específico:

    global -> ambiente -> area -> projeto -> documento

A avaliação percorre a cadeia ao CONTRÁRIO (do mais específico para o mais
amplo) e para no primeiro nível que tenha alguma regra aplicável ao usuário.
Dentro de um nível:

1. há negação explícita (`ACLEntry.allow=False`)  -> NEGADO
2. há concessão explícita (`ACLEntry.allow=True`) -> PERMITIDO
3. há perfil atribuído nesse escopo que concede   -> PERMITIDO
4. nada                                           -> sobe um nível

Esgotada a cadeia sem regra alguma: NEGADO (default deny).

Consequências desejadas:

- o mais específico sobrescreve o herdado (um `deny` no documento derruba um
  `allow` no projeto);
- dentro de um mesmo nível, negar vence conceder;
- uma negação explícita vence o perfil no mesmo nível.

## Duas formas de conceder

`Perfil`/`PerfilPermissao` é o caminho normal: um pacote nomeado de permissões
atribuído por `UsuarioPerfil`, opcionalmente restrito a um recurso.

`ACLEntry` é a exceção pontual — conceder ou negar UMA permissão a UM sujeito
sobre UM recurso. É o que permite "este fornecedor não vê este documento"
sem inventar um perfil novo.

## Confinamento do usuário externo (FASES 26 e 27)

Antes de qualquer regra acima, um usuário ligado a uma organização externa é
limitado aos projetos liberados a ela. Isso NÃO é uma permissão: não há linha
de ACL, perfil global nem `role='admin'` que tire um externo de fora do escopo
da organização dele. A FASE 26 exige "nunca deve conseguir navegar para
recursos fora do seu escopo", e "nunca" só se sustenta se a regra não for
configurável.

A ACL continua decidindo o QUE ele pode fazer; o confinamento decide ONDE.

## Por que não existe coluna `inherited`

O roadmap sugere um campo `inherited` na ACL. Materializar linhas herdadas
exigiria reescrever descendentes a cada mudança e conviver com o risco de
dessincronizarem. Aqui a herança é calculada na resolução: existe linha só onde
alguém de fato concedeu ou negou algo. O efeito observável é o mesmo e não há
estado derivado para corromper.
"""
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from indoc.documents.models import Documento
from indoc.hierarchy.models import Area, Projeto
from indoc.permissions.constants import (
    QUALQUER_PERMISSAO,
    Permission,
    ResourceType,
    SubjectType,
)
from indoc.permissions.models import ACLEntry, PerfilPermissao, UsuarioGrupo, UsuarioPerfil
from indoc.portal.service import eh_externo, perfis_do_portal, projetos_do_portal
from indoc.users.models import User

# Papéis legados com acesso irrestrito. Mantidos por compatibilidade e como
# válvula de segurança: um erro de configuração da ACL não pode deixar a
# instalação sem ninguém capaz de consertá-la.
ADMIN_ROLES = ("admin", "dev")


@dataclass(frozen=True)
class Recurso:
    """Um nó da hierarquia. `GLOBAL` é a raiz e não tem id."""

    tipo: ResourceType
    id: Optional[int] = None

    def __post_init__(self) -> None:
        if self.tipo == ResourceType.GLOBAL and self.id is not None:
            raise ValueError("recurso global não tem id")
        if self.tipo != ResourceType.GLOBAL and self.id is None:
            raise ValueError(f"recurso '{self.tipo}' exige id")

    @property
    def chave(self) -> tuple[str, Optional[int]]:
        return (self.tipo.value, self.id)


GLOBAL = Recurso(ResourceType.GLOBAL)


def ambiente(id_: int) -> Recurso:
    return Recurso(ResourceType.AMBIENTE, id_)


def area(id_: int) -> Recurso:
    return Recurso(ResourceType.AREA, id_)


def projeto(id_: int) -> Recurso:
    return Recurso(ResourceType.PROJETO, id_)


def documento(id_: int) -> Recurso:
    return Recurso(ResourceType.DOCUMENTO, id_)


def expandir(permissoes: Iterable[str]) -> set[str]:
    """Resolve o curinga '*' para o conjunto completo de permissões."""
    perms = set(permissoes)
    if QUALQUER_PERMISSAO in perms:
        return {p.value for p in Permission}
    return perms


class PermissionService:
    """Resolve permissões para UM usuário. Instância viva por requisição.

    Sujeitos, perfis e linhas de ACL são carregados de uma vez e reaproveitados:
    verificar 200 documentos não dispara 200 queries.
    """

    def __init__(self, db: Session, user: User):
        self.db = db
        self.user = user
        self._grupos: Optional[set[int]] = None
        self._perfis: Optional[list[UsuarioPerfil]] = None
        self._perms_perfil: Optional[dict[int, set[str]]] = None
        self._entries: Optional[list[ACLEntry]] = None
        self._cadeias: dict[tuple[str, Optional[int]], list[Recurso]] = {}
        self._na_lixeira: set[int] = set()
        # FASE 63: projeto de cada documento já resolvido (confinamento externo)
        # e listas de projetos legíveis por permissão.
        self._projeto_do_doc: dict[int, Optional[int]] = {}
        self._legiveis: dict[str, Optional[set[int]]] = {}
        self._projetos_carregados = False
        self.eh_externo = eh_externo(user)
        self._escopo_externo: Optional[set[int]] = None
        self._ancestrais_externos: Optional[set[tuple[str, int]]] = None

    # ── carga ────────────────────────────────────────────────────────────

    @property
    def is_admin(self) -> bool:
        # Um usuário externo nunca é admin, mesmo que a coluna `role` diga que
        # sim. O bypass de ADMIN_ROLES existe para que um erro de configuração
        # da ACL não deixe a instalação sem quem a conserte — não pode virar a
        # porta de saída do confinamento externo.
        return self.user.role in ADMIN_ROLES and not self.eh_externo

    def _grupos_do_usuario(self) -> set[int]:
        if self._grupos is None:
            linhas = self.db.query(UsuarioGrupo.grupo_id).filter(
                UsuarioGrupo.usuario_id == self.user.id
            ).all()
            self._grupos = {gid for (gid,) in linhas}
        return self._grupos

    def _perfis_do_usuario(self) -> list:
        """Perfis atribuídos ao usuário, somados aos vindos do portal.

        Os do portal (`PerfilDoPortal`) têm a mesma forma de `UsuarioPerfil` e
        são tratados sem distinção daqui para baixo — ver
        `indoc/portal/service.py` para o motivo de não serem linhas reais.
        """
        if self._perfis is None:
            atribuidos = self.db.query(UsuarioPerfil).filter(
                UsuarioPerfil.usuario_id == self.user.id
            ).all()
            if self.eh_externo:
                atribuidos = list(atribuidos) + perfis_do_portal(self.db, self.user)
            self._perfis = atribuidos
        return self._perfis

    def _permissoes_por_perfil(self) -> dict[int, set[str]]:
        if self._perms_perfil is None:
            ids = {up.perfil_id for up in self._perfis_do_usuario()}
            mapa: dict[int, set[str]] = {pid: set() for pid in ids}
            if ids:
                linhas = self.db.query(
                    PerfilPermissao.perfil_id, PerfilPermissao.permission
                ).filter(PerfilPermissao.perfil_id.in_(ids)).all()
                for pid, perm in linhas:
                    mapa[pid].add(perm)
            self._perms_perfil = {pid: expandir(perms) for pid, perms in mapa.items()}
        return self._perms_perfil

    def _sujeitos_base(self) -> set[tuple[str, int]]:
        """Sujeitos que valem em qualquer recurso: o usuário e seus grupos."""
        base = {(SubjectType.USUARIO.value, self.user.id)}
        base |= {(SubjectType.GRUPO.value, gid) for gid in self._grupos_do_usuario()}
        return base

    def _entries_do_usuario(self) -> list[ACLEntry]:
        """Toda linha de ACL que pode se aplicar a este usuário.

        Inclui as dos perfis atribuídos; o escopo do perfil é conferido depois,
        nível a nível, em `_sujeitos_em`.
        """
        if self._entries is None:
            condicoes = [
                (ACLEntry.subject_type == tipo) & (ACLEntry.subject_id == sid)
                for tipo, sid in self._sujeitos_base()
            ]
            perfil_ids = {up.perfil_id for up in self._perfis_do_usuario()}
            if perfil_ids:
                condicoes.append(
                    (ACLEntry.subject_type == SubjectType.PERFIL.value)
                    & (ACLEntry.subject_id.in_(perfil_ids))
                )
            self._entries = self.db.query(ACLEntry).filter(or_(*condicoes)).all()
        return self._entries

    # ── cadeia de herança ────────────────────────────────────────────────

    def precarregar_documentos(self, ids) -> None:
        """Monta a cadeia de vários documentos numa consulta só (FASE 63).

        `pode()` em seguida não toca mais o banco para esses documentos —
        listagens e busca deixam de fazer duas consultas por linha.
        """
        faltando = {i for i in ids if (ResourceType.DOCUMENTO.value, i) not in self._cadeias}
        if not faltando:
            return
        linhas = self.db.query(
            Documento.id, Documento.ambiente_id, Documento.area_id, Documento.projeto_id,
            Documento.excluido_em,
        ).execution_options(incluir_excluidos=True).filter(Documento.id.in_(faltando)).all()
        for doc_id, amb_id, area_id, proj_id, excluido_em in linhas:
            if excluido_em is not None:
                self._na_lixeira.add(doc_id)
            self._projeto_do_doc[doc_id] = proj_id
            alvo = documento(doc_id)
            self._cadeias[alvo.chave] = [GLOBAL, ambiente(amb_id), area(area_id),
                                         projeto(proj_id), alvo]

    def _precarregar_projetos(self) -> None:
        """Cadeia de TODOS os projetos numa consulta (era duas por projeto)."""
        if self._projetos_carregados:
            return
        linhas = self.db.query(Projeto.id, Projeto.area_id, Area.ambiente_id).outerjoin(
            Area, Area.id == Projeto.area_id).all()
        for proj_id, area_id, amb_id in linhas:
            cadeia = [GLOBAL]
            if amb_id is not None:
                cadeia.append(ambiente(amb_id))
            if area_id is not None:
                cadeia.append(area(area_id))
            cadeia.append(projeto(proj_id))
            self._cadeias.setdefault(projeto(proj_id).chave, cadeia)
        self._projetos_carregados = True

    def legiveis(self, ids, permission: str = Permission.READ) -> set[int]:
        """Dos documentos informados, os que o usuário pode — em lote."""
        ids = list(ids)
        self.precarregar_documentos(ids)
        return {i for i in ids if self.pode(permission, documento(i))}

    def cadeia(self, recurso: Recurso) -> list[Recurso]:
        """Ancestrais do recurso, do mais amplo ao mais específico.

        Memorizada por recurso. Um recurso cujo pai não exista mais degrada
        para a cadeia que der para montar, em vez de estourar — resolução de
        permissão não é lugar de 500.
        """
        if recurso.chave in self._cadeias:
            return self._cadeias[recurso.chave]

        cadeia: list[Recurso] = [GLOBAL]

        if recurso.tipo == ResourceType.DOCUMENTO:
            # Com os excluídos (FASE 40): a hierarquia real do documento, mesmo
            # na lixeira. Quem barra o documento excluído é `pode()`.
            doc = self.db.query(
                Documento.ambiente_id, Documento.area_id, Documento.projeto_id,
                Documento.excluido_em,
            ).execution_options(incluir_excluidos=True).filter(
                Documento.id == recurso.id).first()
            if doc and doc.excluido_em is not None:
                self._na_lixeira.add(recurso.id)
            if doc:
                cadeia += [ambiente(doc.ambiente_id), area(doc.area_id), projeto(doc.projeto_id)]
            cadeia.append(recurso)

        elif recurso.tipo == ResourceType.PROJETO:
            proj = self.db.query(Projeto.area_id).filter(Projeto.id == recurso.id).first()
            if proj:
                ar = self.db.query(Area.ambiente_id).filter(Area.id == proj.area_id).first()
                if ar:
                    cadeia.append(ambiente(ar.ambiente_id))
                cadeia.append(area(proj.area_id))
            cadeia.append(recurso)

        elif recurso.tipo == ResourceType.AREA:
            ar = self.db.query(Area.ambiente_id).filter(Area.id == recurso.id).first()
            if ar:
                cadeia.append(ambiente(ar.ambiente_id))
            cadeia.append(recurso)

        elif recurso.tipo == ResourceType.AMBIENTE:
            cadeia.append(recurso)

        self._cadeias[recurso.chave] = cadeia
        return cadeia

    def _sujeitos_em(self, cadeia: list[Recurso]) -> set[tuple[str, int]]:
        """Sujeitos válidos nesta cadeia, incluindo perfis cujo escopo a cobre."""
        sujeitos = self._sujeitos_base()
        chaves = {r.chave for r in cadeia}
        for up in self._perfis_do_usuario():
            escopo = (up.resource_type, up.resource_id)
            if up.resource_type is None or escopo in chaves:
                sujeitos.add((SubjectType.PERFIL.value, up.perfil_id))
        return sujeitos

    # ── confinamento externo (FASES 26 e 27) ─────────────────────────────

    def escopo_externo(self) -> set[int]:
        """Projetos que a organização externa deste usuário alcança."""
        if self._escopo_externo is None:
            self._escopo_externo = (
                projetos_do_portal(self.db, self.user) if self.eh_externo else set()
            )
        return self._escopo_externo

    def _ancestrais_do_escopo(self) -> set[tuple[str, int]]:
        """Áreas e ambientes que contêm algum projeto do escopo.

        Um externo precisa ler o nome da área e do ambiente do projeto dele
        para que a navegação faça sentido; o que ele não pode é enxergar os
        irmãos. Por isso o ancestral entra no confinamento, e o que decide se
        ele de fato lê alguma coisa ali continua sendo a ACL.
        """
        if self._ancestrais_externos is None:
            escopo = self.escopo_externo()
            chaves: set[tuple[str, int]] = set()
            if escopo:
                linhas = self.db.query(Projeto.area_id, Area.ambiente_id).join(
                    Area, Area.id == Projeto.area_id
                ).filter(Projeto.id.in_(escopo)).all()
                for area_id, ambiente_id in linhas:
                    if area_id is not None:
                        chaves.add((ResourceType.AREA.value, area_id))
                    if ambiente_id is not None:
                        chaves.add((ResourceType.AMBIENTE.value, ambiente_id))
            self._ancestrais_externos = chaves
        return self._ancestrais_externos

    def _fora_do_confinamento(self, recurso: Recurso) -> bool:
        """True quando o recurso está fora do alcance de um usuário externo.

        Para quem não é externo é sempre False — nenhum custo no caminho
        normal.
        """
        if not self.eh_externo:
            return False

        escopo = self.escopo_externo()

        if recurso.tipo == ResourceType.GLOBAL:
            # Nada é global para um externo. Isso é o que fecha, de uma vez,
            # todo endpoint administrativo que exige permissão na raiz.
            return True

        if recurso.tipo == ResourceType.PROJETO:
            return recurso.id not in escopo

        if recurso.tipo == ResourceType.DOCUMENTO:
            if not escopo:
                return True
            if recurso.id not in self._projeto_do_doc:
                linha = self.db.query(Documento.projeto_id).filter(
                    Documento.id == recurso.id
                ).first()
                self._projeto_do_doc[recurso.id] = linha[0] if linha else None
            # Documento inexistente: fora. Não é papel daqui devolver 404, e
            # responder "pode" sobre o que não existe vaza a não-existência.
            proj_id = self._projeto_do_doc[recurso.id]
            return proj_id is None or proj_id not in escopo

        return recurso.chave not in self._ancestrais_do_escopo()

    # ── decisão ──────────────────────────────────────────────────────────

    def _decisao_no_nivel(
        self,
        nivel: Recurso,
        permission: str,
        sujeitos: set[tuple[str, int]],
    ) -> Optional[bool]:
        """True/False se este nível decide; None se não há regra aqui."""
        explicitas = [
            e for e in self._entries_do_usuario()
            if e.resource_type == nivel.tipo.value
            and e.resource_id == nivel.id
            and e.permission in (permission, QUALQUER_PERMISSAO)
            and (e.subject_type, e.subject_id) in sujeitos
        ]
        if explicitas:
            # Negar vence conceder dentro do mesmo nível.
            return all(e.allow for e in explicitas)

        # Nenhuma regra explícita: um perfil atribuído NESTE escopo concede?
        perms = self._permissoes_por_perfil()
        for up in self._perfis_do_usuario():
            no_escopo = (
                (up.resource_type is None and nivel.tipo == ResourceType.GLOBAL)
                or (up.resource_type, up.resource_id) == nivel.chave
            )
            if no_escopo and permission in perms.get(up.perfil_id, ()):
                return True

        return None

    def pode(self, permission: str, recurso: Recurso = GLOBAL) -> bool:
        # Antes do bypass de admin, de propósito: o confinamento externo não é
        # configurável e não admite exceção.
        if self._fora_do_confinamento(recurso):
            return False

        # FASE 40: documento na lixeira não concede nada a ninguém — nem ao
        # admin. Arquivo, prévia, texto e download dele ficam fechados; a
        # lixeira confere permissão no PROJETO, não no documento.
        cadeia = self.cadeia(recurso)
        if recurso.tipo == ResourceType.DOCUMENTO and recurso.id in self._na_lixeira:
            return False

        if self.is_admin:
            return True

        sujeitos = self._sujeitos_em(cadeia)

        # Do mais específico para o mais amplo: o primeiro nível com regra decide.
        for nivel in reversed(cadeia):
            decisao = self._decisao_no_nivel(nivel, permission, sujeitos)
            if decisao is not None:
                return decisao

        return False

    def exigir(self, permission: str, recurso: Recurso = GLOBAL) -> None:
        """Versão que interrompe a requisição. Levanta 403."""
        if not self.pode(permission, recurso):
            from fastapi import HTTPException

            raise HTTPException(403, f"Sem permissão '{permission}' neste recurso")

    def permissoes_em(self, recurso: Recurso = GLOBAL) -> set[str]:
        """Permissões efetivas do usuário no recurso. Serve a UI."""
        return {p.value for p in Permission if self.pode(p.value, recurso)}

    # ── filtros de listagem ──────────────────────────────────────────────
    #
    # Sem isto a ACL protegeria o acesso direto a um documento enquanto a
    # listagem continuaria mostrando tudo — que é a falha D1 do roadmap.

    def projetos_legiveis(self, permission: str = Permission.READ) -> Optional[set[int]]:
        """Ids de projeto onde o usuário tem a permissão.

        Devolve None quando não há restrição (admin): o chamador então não
        filtra, em vez de montar um IN com a base inteira.
        """
        if self.is_admin:
            return None
        if permission in self._legiveis:
            return set(self._legiveis[permission])
        if self.eh_externo:
            # Varrer a base inteira para depois descartar tudo fora do escopo
            # seria trabalho jogado fora — e num portal com um projeto só, a
            # diferença é a base inteira.
            ids = sorted(self.escopo_externo())
        else:
            ids = [pid for (pid,) in self.db.query(Projeto.id).all()]
        self._precarregar_projetos()
        legiveis = {pid for pid in ids if self.pode(permission, projeto(pid))}
        self._legiveis[permission] = legiveis
        return set(legiveis)

    def documentos_com_regra_propria(
        self, permission: str = Permission.READ
    ) -> tuple[set[int], set[int]]:
        """Documentos com regra no PRÓPRIO documento: (concedidos, negados).

        Uma regra nesse nível sobrescreve a herdada do projeto nos dois
        sentidos, então a listagem precisa somar os concedidos e subtrair os
        negados.
        """
        if self.is_admin:
            return set(), set()

        candidatos = {
            e.resource_id for e in self._entries_do_usuario()
            if e.resource_type == ResourceType.DOCUMENTO.value and e.resource_id is not None
        }
        candidatos |= {
            up.resource_id for up in self._perfis_do_usuario()
            if up.resource_type == ResourceType.DOCUMENTO.value and up.resource_id is not None
        }

        concedidos: set[int] = set()
        negados: set[int] = set()
        for doc_id in candidatos:
            alvo = documento(doc_id)
            if self._fora_do_confinamento(alvo):
                # Um `allow` explícito num documento fora do escopo não entra
                # na listagem: seria a exceção furando o confinamento.
                continue
            sujeitos = self._sujeitos_em(self.cadeia(alvo))
            decisao = self._decisao_no_nivel(alvo, permission, sujeitos)
            if decisao is True:
                concedidos.add(doc_id)
            elif decisao is False:
                negados.add(doc_id)
        return concedidos, negados


def filtrar_por_projetos(q, coluna_projeto, perms: "PermissionService"):
    """Restringe uma query aos projetos que o usuário pode ler.

    Mora aqui, e não em cada módulo que lista coisas, porque a regra é uma só:
    `None` de `projetos_legiveis` significa admin (sem filtro), conjunto vazio
    significa NENHUM projeto — e não "sem filtro". Escrever isso em cada
    listagem é convidar alguém a trocar um pelo outro, e a troca não falha:
    devolve a base inteira em silêncio.
    """
    from sqlalchemy import false

    projetos = perms.projetos_legiveis(Permission.READ)
    if projetos is None:
        return q
    return q.filter(coluna_projeto.in_(projetos)) if projetos else q.filter(false())


def permissoes_do_perfil(db: Session, perfil_id: int) -> set[str]:
    linhas = db.query(PerfilPermissao.permission).filter(
        PerfilPermissao.perfil_id == perfil_id
    ).all()
    return expandir(p for (p,) in linhas)


__all__ = [
    "PermissionService",
    "filtrar_por_projetos",
    "Recurso",
    "GLOBAL",
    "ambiente",
    "area",
    "projeto",
    "documento",
    "permissoes_do_perfil",
    "expandir",
    "ADMIN_ROLES",
]
