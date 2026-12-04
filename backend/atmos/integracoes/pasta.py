"""Integração pasta_pessoa: cada pessoa tem uma pasta no Documentos.

A pasta é um **Projeto** do Thoth, dentro do ambiente "Pessoas" / área
"Cadastro". Os arquivos entram pelo upload normal do Documentos (com
versionamento, OCR, antivírus, busca); a ficha da pessoa lista o que está na
pasta e o `PessoaDocumento` guarda tipo e validade apontando para o documento.

Privacidade (ASO, contrato, documentos pessoais): o ambiente nasce com uma
NEGAÇÃO de leitura para os perfis genéricos do Documentos (`usuario_padrao`,
`consulta`), e cada pasta concede acesso aos perfis do RH (`gestor_pessoas`,
`secretaria_pessoas`). Como a regra mais específica vence na ACL do Thoth, o
RH enxerga as pastas mesmo tendo também o perfil padrão; o resto da empresa
não. Administradores continuam vendo tudo.
"""
from fastapi import HTTPException
from sqlalchemy.orm import Session

from atmos.pessoas.models import Pessoa
from atmos.plataforma import service as plataforma
from indoc.documents.models import Documento, TipoDocumento
from indoc.hierarchy.models import Ambiente, Area, Projeto
from indoc.permissions.constants import (
    PERFIL_CONSULTA,
    PERFIL_USUARIO_PADRAO,
    Permission,
    ResourceType,
    SubjectType,
)
from indoc.permissions.models import ACLEntry, Perfil

AMBIENTE = "Pessoas"
AREA = "Cadastro"
TIPO_DOCUMENTO = "Documento pessoal"
PERFIS_NEGADOS = (PERFIL_USUARIO_PADRAO, PERFIL_CONSULTA)
PERFIS_RH = ("gestor_pessoas", "secretaria_pessoas")
PERMISSOES_RH = (Permission.READ, Permission.CREATE, Permission.UPLOAD, Permission.DOWNLOAD,
                 Permission.REVISE, Permission.UPDATE, Permission.COMMENT)


def exigir_ativa(db: Session) -> None:
    if not plataforma.integracao_ativa(db, "pasta_pessoa"):
        raise HTTPException(402, "Integração indisponível nesta instalação: pasta_pessoa")


def _perfis(db: Session, nomes) -> list[int]:
    return [i for (i,) in db.query(Perfil.id).filter(Perfil.nome.in_(nomes)).all()]


def _acl(db: Session, tipo: ResourceType, rid: int, perfil_id: int, perm: str, allow: bool) -> None:
    existe = db.query(ACLEntry).filter_by(subject_type=SubjectType.PERFIL.value, subject_id=perfil_id,
                                          resource_type=tipo.value, resource_id=rid,
                                          permission=perm).first()
    if existe is None:
        db.add(ACLEntry(subject_type=SubjectType.PERFIL.value, subject_id=perfil_id,
                        resource_type=tipo.value, resource_id=rid, permission=perm, allow=allow))


def estrutura(db: Session) -> tuple[Ambiente, Area, TipoDocumento]:
    amb = db.query(Ambiente).filter_by(nome=AMBIENTE).first()
    if amb is None:
        amb = Ambiente(nome=AMBIENTE, codigo="PES")
        db.add(amb)
        db.flush()
        for pid in _perfis(db, PERFIS_NEGADOS):
            _acl(db, ResourceType.AMBIENTE, amb.id, pid, Permission.READ.value, False)
    area = db.query(Area).filter_by(nome=AREA, ambiente_id=amb.id).first()
    if area is None:
        area = Area(nome=AREA, codigo="CAD", ambiente_id=amb.id)
        db.add(area)
        db.flush()
    tipo = db.query(TipoDocumento).filter_by(nome=TIPO_DOCUMENTO).first()
    if tipo is None:
        tipo = TipoDocumento(nome=TIPO_DOCUMENTO)
        db.add(tipo)
        db.flush()
    return amb, area, tipo


def garantir_pasta(db: Session, pessoa: Pessoa) -> dict:
    exigir_ativa(db)
    amb, area, tipo = estrutura(db)
    proj = db.get(Projeto, pessoa.pasta_projeto_id) if pessoa.pasta_projeto_id else None
    if proj is None:
        proj = Projeto(nome=f"{pessoa.nome} (#{pessoa.id})"[:200], codigo=f"P{pessoa.id}", area_id=area.id)
        db.add(proj)
        db.flush()
        for pid in _perfis(db, PERFIS_RH):
            for perm in PERMISSOES_RH:
                _acl(db, ResourceType.PROJETO, proj.id, pid, perm.value, True)
        pessoa.pasta_projeto_id = proj.id
    db.commit()
    return {"ambiente_id": amb.id, "area_id": area.id, "projeto_id": proj.id,
            "tipo_documento_id": tipo.id, "nome": proj.nome}


def documentos_da_pasta(db: Session, pessoa: Pessoa) -> list[dict]:
    if not pessoa.pasta_projeto_id:
        return []
    docs = db.query(Documento).filter(Documento.projeto_id == pessoa.pasta_projeto_id).order_by(
        Documento.created_at.desc()).all()
    return [{"id": d.id, "codigo": d.codigo, "nome": d.nome, "revisao_indice": d.revisao_indice,
             "status_documental": d.status_documental, "criado_em": d.created_at} for d in docs]


def validar_documento_da_pessoa(db: Session, pessoa: Pessoa, documento_id: int) -> None:
    """Um PessoaDocumento só aponta para documento que está na pasta da pessoa."""
    exigir_ativa(db)
    doc = db.get(Documento, documento_id)
    if doc is None:
        raise HTTPException(400, "Documento não existe no módulo Documentos")
    if not pessoa.pasta_projeto_id or doc.projeto_id != pessoa.pasta_projeto_id:
        raise HTTPException(400, "O documento não está na pasta desta pessoa")
