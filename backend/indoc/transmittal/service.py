"""Emissão de GRD (FASES 23, 24 e 25)."""
import logging
import re
from typing import Optional

from sqlalchemy.orm import Session

import config
from indoc.coding.service import proximo_sequencial
from indoc.core.time import utcnow
from indoc.documents.models import Documento, DocumentoArquivo
from indoc.documents.revisao import Revisao
from indoc.transmittal.models import (
    StatusGRD,
    TemplateNumeroGRD,
    Transmittal,
    TransmittalDocument,
)

logger = logging.getLogger("indoc.transmittal")

# `[a-z0-9_]` depois da primeira letra: sem o dígito, `{ano2}` não
# casaria e cairia na checagem de "chave solta".
PLACEHOLDER = re.compile(r"\{([a-z_][a-z0-9_]*)\}")

PLACEHOLDERS_ACEITOS = frozenset({"empresa", "projeto", "ano", "ano2", "mes", "seq"})

# Usado quando nenhum template está configurado. Mantém a GRD emissível numa
# instalação nova sem obrigar a configurar numeração antes.
TEMPLATE_PADRAO = "GRD-{projeto}-{ano}-{seq}"


class TemplateGRDInvalido(ValueError):
    pass


def validar_template(template: str) -> list[str]:
    if not template or not template.strip():
        raise TemplateGRDInvalido("template vazio")
    usados = PLACEHOLDER.findall(template)
    desconhecidos = sorted(set(usados) - PLACEHOLDERS_ACEITOS)
    if desconhecidos:
        raise TemplateGRDInvalido(
            f"placeholder(s) desconhecido(s): {', '.join(desconhecidos)}. "
            f"Aceitos: {', '.join(sorted(PLACEHOLDERS_ACEITOS))}"
        )
    if "seq" not in usados:
        raise TemplateGRDInvalido("o template precisa conter {seq}")
    restante = PLACEHOLDER.sub("", template)
    if "{" in restante or "}" in restante:
        raise TemplateGRDInvalido("chave '{' ou '}' sem placeholder válido")
    return usados


def template_do_projeto(db: Session, projeto_id: int) -> Optional[TemplateNumeroGRD]:
    """Template do projeto, caindo no global. None se não houver nenhum."""
    especifico = db.query(TemplateNumeroGRD).filter(
        TemplateNumeroGRD.projeto_id == projeto_id,
        TemplateNumeroGRD.ativo.is_(True),
    ).first()
    if especifico:
        return especifico
    return db.query(TemplateNumeroGRD).filter(
        TemplateNumeroGRD.projeto_id.is_(None),
        TemplateNumeroGRD.ativo.is_(True),
    ).first()


def gerar_numero(db: Session, projeto_id: int, tentativas: int = 5) -> str:
    """Número da GRD, único e seguro sob concorrência.

    Usa o mesmo contador da codificação documental (`indoc/coding`): não fazia
    sentido ter dois mecanismos de sequencial no sistema, e ali a reserva já é
    feita com `SELECT ... FOR UPDATE`.
    """
    from indoc.coding.service import sigla
    from indoc.hierarchy.models import Projeto

    template = template_do_projeto(db, projeto_id)
    texto = template.template if template else TEMPLATE_PADRAO
    digitos = template.tamanho_sequencial if template else 4
    validar_template(texto)

    projeto = db.query(Projeto).filter(Projeto.id == projeto_id).first()
    agora = utcnow()
    valores = {
        "empresa": config.CODIGO_EMPRESA,
        "projeto": (projeto.codigo or sigla(projeto.nome)) if projeto else "",
        "ano": f"{agora.year:04d}",
        "ano2": f"{agora.year % 100:02d}",
        "mes": f"{agora.month:02d}",
    }
    prefixo = PLACEHOLDER.sub(
        lambda m: "{seq}" if m.group(1) == "seq" else valores.get(m.group(1), ""),
        texto,
    )
    chave = f"GRD::{prefixo.replace('{seq}', '#')}"

    for _ in range(tentativas):
        numero = prefixo.replace("{seq}", str(proximo_sequencial(db, chave)).zfill(digitos))
        # A UNIQUE de `transmittals.numero` é a garantia final; aqui só
        # pulamos números já ocupados por importação manual.
        if not db.query(Transmittal.id).filter(Transmittal.numero == numero).first():
            return numero
        logger.warning("Número de GRD '%s' já em uso; avançando", numero)

    raise RuntimeError(f"não foi possível gerar número único para '{chave}'")


def adicionar_item(
    db: Session,
    grd: Transmittal,
    documento_id: int,
    revisao_id: Optional[int] = None,
    arquivo_id: Optional[int] = None,
    observacao: Optional[str] = None,
) -> TransmittalDocument:
    """Inclui um documento na GRD, congelando qual revisão está saindo.

    Sem `revisao_id`, usa a revisão ATUAL do documento — que é o que se quer na
    maioria dos envios. O valor é resolvido e gravado agora, não na leitura.
    """
    doc = db.query(Documento).filter(Documento.id == documento_id).first()
    if doc is None:
        raise ValueError("documento não encontrado")
    # FASE 38: não se distribui o que saiu de uso. MudancaRecusada é ValueError,
    # então o router já a converte em 400.
    from indoc.documents import ciclo
    ciclo.exigir_vigente(doc, "ser incluído em GRD")

    revisao = None
    if revisao_id is not None:
        revisao = db.query(Revisao).filter(
            Revisao.id == revisao_id, Revisao.documento_id == documento_id
        ).first()
        if revisao is None:
            raise ValueError("revisão não pertence a este documento")
    elif doc.revisao_atual_id:
        revisao = db.query(Revisao).filter(Revisao.id == doc.revisao_atual_id).first()

    if revisao is None:
        raise ValueError(
            f"o documento '{doc.codigo}' não tem revisão para enviar"
        )

    arquivo = None
    if arquivo_id is not None:
        arquivo = db.query(DocumentoArquivo).filter(
            DocumentoArquivo.id == arquivo_id,
            DocumentoArquivo.documento_id == documento_id,
        ).first()
        if arquivo is None:
            raise ValueError("arquivo não pertence a este documento")
    else:
        # Primeiro arquivo da revisão, se houver.
        arquivo = db.query(DocumentoArquivo).filter(
            DocumentoArquivo.revisao_id == revisao.id
        ).order_by(DocumentoArquivo.created_at).first()

    existente = db.query(TransmittalDocument).filter(
        TransmittalDocument.transmittal_id == grd.id,
        TransmittalDocument.documento_id == documento_id,
        TransmittalDocument.revisao_id == revisao.id,
    ).first()
    if existente:
        raise ValueError(
            f"'{doc.codigo}' rev {revisao.rotulo} já está nesta GRD"
        )

    ordem = db.query(TransmittalDocument).filter(
        TransmittalDocument.transmittal_id == grd.id
    ).count()

    item = TransmittalDocument(
        transmittal_id=grd.id, ordem=ordem,
        documento_id=doc.id, revisao_id=revisao.id,
        arquivo_id=arquivo.id if arquivo else None,
        codigo=doc.codigo, titulo=doc.nome,
        revisao_rotulo=revisao.rotulo,
        checksum_sha256=arquivo.checksum_sha256 if arquivo else None,
        observacao=observacao,
    )
    db.add(item)
    db.flush()
    return item


def emitir(db: Session, grd: Transmittal, user) -> None:
    """Emite a GRD: a partir daqui a lista de itens está congelada."""
    from datetime import date

    if not grd.itens:
        raise ValueError("uma GRD não pode ser emitida sem documentos")
    if grd.status != StatusGRD.RASCUNHO.value:
        raise ValueError("só uma GRD em rascunho pode ser emitida")

    grd.status = StatusGRD.EMITIDA.value
    grd.emitida_em = utcnow()
    grd.emitida_por_id = user.id
    if grd.data_emissao is None:
        grd.data_emissao = date.today()


def comprovante(db: Session, grd: Transmittal) -> dict:
    """Dados do comprovante de recebimento (FASE 25).

    Registra quem confirmou, quando e de onde — é a evidência de entrega.
    """
    return {
        "numero": grd.numero,
        "projeto": grd.projeto.nome if grd.projeto else None,
        "destino": grd.destino,
        "finalidade": grd.finalidade.nome if grd.finalidade else None,
        "emitida_em": grd.emitida_em,
        "emitida_por": grd.emitida_por.username if grd.emitida_por else None,
        "documentos": [
            {
                "codigo": i.codigo, "titulo": i.titulo,
                "revisao": i.revisao_rotulo, "checksum": i.checksum_sha256,
            }
            for i in grd.itens
        ],
        "confirmacoes": [
            {
                "usuario": d.usuario.username if d.usuario else None,
                "confirmado_em": d.confirmado_em,
                "ip": d.confirmado_ip,
                "visualizado_em": d.visualizado_em,
            }
            for d in grd.destinatarios if d.confirmado
        ],
    }


__all__ = [
    "gerar_numero", "adicionar_item", "emitir", "comprovante",
    "validar_template", "template_do_projeto",
    "PLACEHOLDERS_ACEITOS", "TEMPLATE_PADRAO", "TemplateGRDInvalido",
]
