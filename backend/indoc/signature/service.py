"""Manifesto, assinatura e verificação (FASE 36)."""
import hashlib
import json
from typing import Optional

from sqlalchemy.orm import Session

from indoc.core.request_context import get_origem
from indoc.core.time import utcnow
from indoc.documents import integridade
from indoc.signature.models import AssinaturaDocumento, StatusAssinatura
from indoc.signature.providers import provedor

PAPEIS = ("elaboracao", "verificacao", "aprovacao", "emissao", "recebimento")


class AssinaturaRecusada(ValueError):
    pass


def manifesto(doc, revisao) -> dict:
    """O que exatamente se assina: documento, revisão e o hash de cada arquivo."""
    return {
        "documento_id": doc.id, "codigo": doc.codigo, "titulo": doc.nome,
        "revisao_id": revisao.id, "revisao": revisao.rotulo,
        "arquivos": sorted(
            ({"id": a.id, "nome": a.arquivo_nome, "sha256": a.checksum_sha256}
             for a in revisao.arquivos),
            key=lambda x: x["id"],
        ),
    }


def canonico(m: dict) -> bytes:
    """Serialização estável: a mesma estrutura gera sempre os mesmos bytes."""
    return json.dumps(m, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def _instante(dt) -> str:
    return dt.replace(microsecond=0).isoformat()


def assinar(db: Session, doc, revisao, user, papel: str, comentario: Optional[str] = None,
            nome_provedor: str = "interna") -> AssinaturaDocumento:
    from indoc.documents.revisao import STATUS_OBSOLETA

    if papel not in PAPEIS:
        raise AssinaturaRecusada(f"Papel inválido. Use um de {list(PAPEIS)}")
    p = provedor(nome_provedor)
    if p is None or not p.disponivel():
        raise AssinaturaRecusada(f"Provedor de assinatura '{nome_provedor}' indisponível")
    if revisao.status == STATUS_OBSOLETA:
        raise AssinaturaRecusada("Revisão obsoleta não pode ser assinada")
    if not revisao.arquivos:
        raise AssinaturaRecusada("Revisão sem arquivo: não há o que assinar")
    if any(not a.checksum_sha256 for a in revisao.arquivos):
        # Sem checksum (arquivo anterior à FASE 8) a assinatura não teria como
        # provar O QUE foi assinado.
        raise AssinaturaRecusada("Há arquivo sem checksum nesta revisão; verifique a integridade antes")

    ja = db.query(AssinaturaDocumento.id).filter(
        AssinaturaDocumento.revisao_id == revisao.id,
        AssinaturaDocumento.signatario_id == user.id,
        AssinaturaDocumento.papel == papel,
        AssinaturaDocumento.status == StatusAssinatura.VALIDA.value,
    ).first()
    if ja:
        raise AssinaturaRecusada("Você já assinou esta revisão neste papel")

    m = manifesto(doc, revisao)
    bruto = canonico(m)
    # Sem microssegundos: o MySQL DATETIME os descarta, e o instante faz parte
    # do selo — guardar um e verificar outro invalidaria toda assinatura.
    agora = utcnow().replace(microsecond=0)
    resultado = p.assinar(bruto, user.id, _instante(agora))
    origem = get_origem()

    assinatura = AssinaturaDocumento(
        documento_id=doc.id, revisao_id=revisao.id,
        signatario_id=user.id, signatario_nome=user.username,
        papel=papel, comentario=comentario, provedor=p.nome,
        referencia_externa=resultado.referencia_externa,
        manifesto_json=m, checksum_manifesto=hashlib.sha256(bruto).hexdigest(),
        selo=resultado.selo, assinado_em=agora,
        ip=origem.ip, user_agent=(origem.user_agent or "")[:300] or None,
        status=StatusAssinatura.VALIDA.value,
    )
    db.add(assinatura)
    db.flush()
    return assinatura


def verificar(db: Session, assinatura: AssinaturaDocumento, conferir_arquivos: bool = True) -> dict:
    """Três perguntas, respondidas separadas:

    1. o registro foi adulterado? (selo e checksum do manifesto)
    2. os arquivos que estão hoje na revisão são os que foram assinados?
    3. a assinatura ainda vale? (revogação)
    """
    from indoc.documents.models import DocumentoArquivo

    p = provedor(assinatura.provedor)
    bruto = canonico(assinatura.manifesto_json)
    manifesto_integro = hashlib.sha256(bruto).hexdigest() == assinatura.checksum_manifesto
    selo_ok = bool(p) and p.verificar_selo(
        bruto, assinatura.signatario_id, _instante(assinatura.assinado_em), assinatura.selo)

    arquivos = []
    if conferir_arquivos:
        assinados = {a["id"]: a for a in assinatura.manifesto_json.get("arquivos", [])}
        atuais = {a.id: a for a in db.query(DocumentoArquivo).filter(
            DocumentoArquivo.revisao_id == assinatura.revisao_id).all()}
        for arq_id, item in assinados.items():
            atual = atuais.get(arq_id)
            if atual is None:
                arquivos.append({**item, "situacao": "removido"})
                continue
            if atual.checksum_sha256 != item["sha256"]:
                arquivos.append({**item, "situacao": "registro_alterado"})
                continue
            disco = integridade.verificar_chave(atual.arquivo_path, item["sha256"])
            arquivos.append({**item, "situacao": disco["situacao"]})
        for arq_id, atual in atuais.items():
            if arq_id not in assinados:
                arquivos.append({"id": arq_id, "nome": atual.arquivo_nome,
                                 "sha256": atual.checksum_sha256, "situacao": "nao_assinado"})

    conteudo_ok = all(a["situacao"] == "integro" for a in arquivos) if conferir_arquivos else None
    revogada = assinatura.status == StatusAssinatura.REVOGADA.value
    return {
        "assinatura_id": assinatura.id,
        "registro_integro": manifesto_integro and selo_ok,
        "conteudo_integro": conteudo_ok,
        "revogada": revogada,
        "valida": manifesto_integro and selo_ok and conteudo_ok is not False and not revogada,
        "arquivos": arquivos,
        "provedor": assinatura.provedor,
        "validade_juridica_externa": bool(p and p.validade_juridica_externa),
    }


def revogar(assinatura: AssinaturaDocumento, user, motivo: str) -> None:
    if assinatura.status == StatusAssinatura.REVOGADA.value:
        raise AssinaturaRecusada("Assinatura já revogada")
    assinatura.status = StatusAssinatura.REVOGADA.value
    assinatura.revogada_em = utcnow()
    assinatura.revogada_por_id = user.id
    assinatura.motivo_revogacao = motivo


__all__ = ["AssinaturaRecusada", "PAPEIS", "assinar", "canonico", "manifesto", "revogar",
           "verificar"]
