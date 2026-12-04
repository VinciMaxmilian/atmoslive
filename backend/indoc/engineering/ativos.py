"""Tags de equipamento / ativos (FASE 51).

O ativo pertence a um PROJETO e herda dele a ACL: lê quem lê o projeto,
cadastra e edita quem tem `manage_metadata` nele. O vínculo com o documento
pertence ao DOCUMENTO: criá-lo exige `manage_metadata` no documento e `read`
no projeto do ativo — vincular um documento a um ativo que não se enxerga
seria escrever às cegas.

A lista de documentos de um ativo passa pelo filtro de leitura em lote: o
ativo P-101 mostra a quem só lê parte do acervo apenas a parte que ele lê.

## Preparação para asset lifecycle

`status` (projetado → em fabricação → instalado → em operação → desativado),
hierarquia (`pai_id`), fabricante/modelo/série e `atributos` livres são o
mínimo para o ativo continuar existindo depois do projeto. Ordens de serviço,
inspeções e manutenção ficam para quando houver o módulo — e entram como
novos papéis de documento e novos eventos, sem migrar o que já existe.
"""
import re
from typing import Optional

from sqlalchemy.orm import Session

from indoc.engineering.models import AssetTag, DocumentoAtivo, PapelDocumento, StatusAtivo

ROTULOS_PAPEL = {
    PapelDocumento.DATASHEET: "Folha de dados",
    PapelDocumento.DESENHO: "Desenho",
    PapelDocumento.MANUAL: "Manual",
    PapelDocumento.RELATORIO: "Relatório",
    PapelDocumento.CERTIFICADO: "Certificado",
    PapelDocumento.PROCEDIMENTO: "Procedimento",
    PapelDocumento.LISTA: "Lista",
    PapelDocumento.OUTRO: "Outro",
}
ROTULOS_STATUS = {
    StatusAtivo.PROJETADO: "Projetado",
    StatusAtivo.EM_FABRICACAO: "Em fabricação",
    StatusAtivo.INSTALADO: "Instalado",
    StatusAtivo.EM_OPERACAO: "Em operação",
    StatusAtivo.DESATIVADO: "Desativado",
}

# Letras, dígitos e os separadores usuais de tag de instrumentação e
# equipamento (P-101A, FV-2010.01, 10-TK-001/A).
_TAG = re.compile(r"^[A-Z0-9][A-Z0-9 ._/\-]{0,59}$")


class AtivoInvalido(ValueError):
    pass


def normalizar_tag(tag: str) -> str:
    """Caixa-alta e espaços colapsados: "p-101 a" e "P-101  A" são a mesma tag."""
    t = " ".join((tag or "").upper().split())
    if not _TAG.match(t):
        raise AtivoInvalido("Tag inválida: use letras, dígitos e - . _ / (até 60 caracteres)")
    return t


def validar_status(status: str) -> str:
    try:
        return StatusAtivo(status).value
    except ValueError:
        raise AtivoInvalido(f"Status inválido. Use um de {[s.value for s in StatusAtivo]}") \
            from None


def validar_papel(papel: str) -> str:
    try:
        return PapelDocumento(papel).value
    except ValueError:
        raise AtivoInvalido(f"Papel inválido. Use um de {[p.value for p in PapelDocumento]}") \
            from None


def validar_pai(db: Session, ativo: Optional[AssetTag], projeto_id: int,
                pai_id: Optional[int]) -> None:
    if pai_id is None:
        return
    pai = db.query(AssetTag).filter(AssetTag.id == pai_id).first()
    if pai is None or pai.projeto_id != projeto_id:
        raise AtivoInvalido("O ativo pai precisa existir e ser do mesmo projeto")
    if ativo is not None:
        # Subir a partir do pai: se passar pelo próprio ativo, seria ciclo.
        cursor, passos = pai, 0
        while cursor is not None and passos < 100:
            if cursor.id == ativo.id:
                raise AtivoInvalido("Hierarquia circular: o pai é descendente deste ativo")
            cursor = cursor.pai
            passos += 1


def caminho(ativo: AssetTag) -> list[str]:
    """Tags do topo até o ativo: ["U-100", "SIS-01", "P-101"]."""
    tags, cursor, passos = [], ativo, 0
    while cursor is not None and passos < 100:
        tags.append(cursor.tag)
        cursor = cursor.pai
        passos += 1
    return list(reversed(tags))


def documentos_do_ativo(db: Session, ativo_id: int, perms) -> list[DocumentoAtivo]:
    """Vínculos do ativo cujo documento o usuário lê (filtro em lote)."""
    vinculos = db.query(DocumentoAtivo).filter(DocumentoAtivo.ativo_id == ativo_id).all()
    legiveis = perms.legiveis({v.documento_id for v in vinculos})
    return [v for v in vinculos if v.documento_id in legiveis and v.documento is not None]


def ativos_do_documento(db: Session, doc_id: int, perms) -> list[DocumentoAtivo]:
    """Vínculos do documento com ativos de projetos que o usuário lê."""
    from indoc.permissions.constants import Permission
    from indoc.permissions.service import projeto as rec_projeto

    vinculos = db.query(DocumentoAtivo).filter(DocumentoAtivo.documento_id == doc_id).all()
    return [v for v in vinculos
            if perms.pode(Permission.READ, rec_projeto(v.ativo.projeto_id))]


__all__ = ["AtivoInvalido", "ROTULOS_PAPEL", "ROTULOS_STATUS", "ativos_do_documento", "caminho",
           "documentos_do_ativo", "normalizar_tag", "validar_pai", "validar_papel",
           "validar_status"]
