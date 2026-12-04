"""Revisões, integridade e metadados documentais (FASES 4, 7 e 8)."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload

import schemas as schemas_legado
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.core.time import utcnow
from indoc.documents import integridade
from indoc.documents import schemas as sch
from indoc.documents.models import Documento, DocumentoArquivo
from indoc.documents.revisao import STATUS_OBSOLETA, STATUS_REVISAO, Revisao
from indoc.documents.revisao_service import esquema_do_projeto, renumerar_rotulos
from indoc.permissions.constants import Permission
from indoc.permissions.deps import get_permissions
from indoc.permissions.service import PermissionService
from indoc.permissions.service import documento as rec_documento
from indoc.taxonomy.service import validar_item

router = APIRouter(tags=["documentos"])


def _doc_ou_404(db: Session, doc_id: int) -> Documento:
    doc = db.query(Documento).filter(Documento.id == doc_id).first()
    if not doc:
        raise HTTPException(404, "Documento não encontrado")
    return doc


# ────────────────────────── campos sistêmicos ──────────────────────────

@router.get("/documentos/campos-sistemicos", response_model=sch.CamposSistemicosOut)
def campos_sistemicos(perms: PermissionService = Depends(get_permissions)):
    """Fronteira entre o que é coluna e o que é campo dinâmico (FASE 4).

    A UI e o form builder (FASE 47) leem daqui em vez de repetir a lista.
    """
    return {
        "campos": [
            {"nome": nome, "rotulo": rotulo}
            for nome, rotulo in Documento.CAMPOS_SISTEMICOS.items()
        ]
    }


# ────────────────────────── metadados do documento ──────────────────────────

@router.put("/documentos/{doc_id}/metadados", response_model=sch.DocumentoMetadadosOut)
def atualizar_metadados(
    doc_id: int,
    data: sch.DocumentoMetadadosUpdate,
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    """Atualiza os campos documentais sistêmicos (FASE 4)."""
    perms.exigir(Permission.MANAGE_METADATA, rec_documento(doc_id))
    doc = _doc_ou_404(db, doc_id)

    informados = data.model_dump(exclude_unset=True)
    # FASE 38: status tem regra própria (substituto, motivo) — ver ciclo.py.
    if "status_documental" in informados:
        if informados["status_documental"] != doc.status_documental:
            raise HTTPException(
                400, "Status documental muda por POST /documentos/{id}/ciclo, "
                     "que exige o substituto ou o motivo")
        informados.pop("status_documental")
    antes = {campo: getattr(doc, campo) for campo in informados}

    # Um item de taxonomia precisa pertencer à taxonomia certa: todos moram na
    # mesma tabela, então a FK sozinha deixaria gravar uma "Finalidade" no
    # campo disciplina.
    for campo, slug in (("disciplina_id", "disciplina"),
                        ("tipo_documental_id", "tipo_documental"),
                        ("categoria_id", "categoria")):
        if campo in informados and informados[campo] is not None:
            try:
                validar_item(db, informados[campo], slug)
            except ValueError as e:
                raise HTTPException(400, str(e)) from None

    for campo, valor in informados.items():
        setattr(doc, campo, valor)

    # FASES 46/48: obrigatórios do layout do tipo e regras de negócio, sobre o
    # estado FINAL do documento — antes do commit.
    from indoc.forms import service as formularios
    resultado, _ = formularios.validar(db, doc, user=perms.user, dinamicos=False)
    if not resultado.ok:
        db.rollback()
        raise HTTPException(422, {"mensagem": "Metadados com erros", "erros": resultado.erros,
                                  "avisos": resultado.avisos})
    db.commit()
    db.refresh(doc)

    registrar(
        db, Action.ALTERACAO_METADATA, user=perms.user,
        entity_type="documento", entity_id=doc.id,
        project_id=doc.projeto_id, document_id=doc.id,
        before=antes, after=informados,
    )
    return doc


# ────────────────────────── ciclo de vida (FASE 38) ──────────────────────────

class CicloIn(BaseModel):
    status: str
    motivo: Optional[str] = Field(default=None, max_length=2000)
    substituido_por_id: Optional[int] = None


def _ciclo_out(db: Session, doc, perms: PermissionService) -> dict:
    from indoc.documents import ciclo
    from indoc.documents.models import Documento

    def ref(d):
        return {"id": d.id, "codigo": d.codigo, "titulo": d.nome,
                "status_documental": d.status_documental}

    substituto = doc.substituido_por
    substitui = db.query(Documento).filter(Documento.substituido_por_id == doc.id).all()
    return {
        "documento_id": doc.id,
        "status_documental": doc.status_documental or ciclo.VIGENTE,
        "rotulo": ciclo.ROTULOS.get(doc.status_documental or ciclo.VIGENTE),
        "vigente": ciclo.vigente(doc),
        "motivo": doc.motivo_status,
        "alterado_em": doc.status_alterado_em,
        # O substituto só aparece se o usuário puder lê-lo.
        "substituido_por": ref(substituto) if substituto and perms.pode(
            Permission.READ, rec_documento(substituto.id)) else None,
        "substitui": [ref(d) for d in substitui
                      if perms.pode(Permission.READ, rec_documento(d.id))],
    }


@router.get("/documentos/{doc_id}/ciclo")
def ciclo_do_documento(doc_id: int, db: Session = Depends(get_db),
                       perms: PermissionService = Depends(get_permissions)):
    perms.exigir(Permission.READ, rec_documento(doc_id))
    return _ciclo_out(db, _doc_ou_404(db, doc_id), perms)


@router.post("/documentos/{doc_id}/ciclo")
def alterar_ciclo(doc_id: int, data: CicloIn, db: Session = Depends(get_db),
                  perms: PermissionService = Depends(get_permissions)):
    """Muda o status documental pelas regras de `indoc/documents/ciclo.py`."""
    from indoc.documents import ciclo

    perms.exigir(Permission.MANAGE_METADATA, rec_documento(doc_id))
    doc = _doc_ou_404(db, doc_id)
    try:
        mudanca = ciclo.alterar(
            db, doc, data.status, perms.user, data.motivo, data.substituido_por_id,
            pode_ler=lambda i: perms.pode(Permission.READ, rec_documento(i)),
        )
    except ciclo.MudancaRecusada as e:
        raise HTTPException(400, str(e)) from None
    db.commit()
    db.refresh(doc)
    registrar(db, Action.ALTERACAO_METADATA, user=perms.user, entity_type="documento",
              entity_id=doc.id, project_id=doc.projeto_id, document_id=doc.id,
              before=mudanca["antes"], after=mudanca["depois"],
              metadata={"operacao": "ciclo_de_vida"})
    return _ciclo_out(db, doc, perms)


# ────────────────────────── revisões ──────────────────────────

@router.get("/documentos/{doc_id}/revisoes", response_model=list[sch.RevisaoOut])
def listar_revisoes(doc_id: int, db: Session = Depends(get_db),
                    perms: PermissionService = Depends(get_permissions)):
    """Histórico completo. Revisão obsoleta continua aqui, identificada."""
    perms.exigir(Permission.READ, rec_documento(doc_id))
    _doc_ou_404(db, doc_id)
    return (
        db.query(Revisao)
        .options(joinedload(Revisao.criada_por), joinedload(Revisao.arquivos))
        .filter(Revisao.documento_id == doc_id)
        .order_by(Revisao.indice.desc())
        .all()
    )


@router.put("/revisoes/{revisao_id}", response_model=sch.RevisaoOut)
def atualizar_revisao(revisao_id: int, data: sch.RevisaoUpdate,
                      db: Session = Depends(get_db),
                      perms: PermissionService = Depends(get_permissions)):
    """Descrição, motivo, status e data de emissão da revisão.

    `indice` e `rotulo` não são editáveis: são a identidade da revisão e o que
    liga arquivos, histórico e caminho no disco.
    """
    revisao = db.query(Revisao).filter(Revisao.id == revisao_id).first()
    if not revisao:
        raise HTTPException(404, "Revisão não encontrada")
    perms.exigir(Permission.REVISE, rec_documento(revisao.documento_id))

    if data.status is not None and data.status not in STATUS_REVISAO:
        raise HTTPException(400, f"Status inválido. Use um de {list(STATUS_REVISAO)}")

    antes = {"descricao": revisao.descricao, "motivo": revisao.motivo,
             "status": revisao.status, "emitida_em": revisao.emitida_em}

    for campo in ("descricao", "motivo", "emitida_em"):
        valor = getattr(data, campo)
        if valor is not None:
            setattr(revisao, campo, valor)

    if data.status is not None:
        revisao.status = data.status
        # Marcar como obsoleta carimba a data; nada é apagado.
        revisao.obsoleta_em = utcnow() if data.status == STATUS_OBSOLETA else None

    db.commit()
    db.refresh(revisao)

    registrar(db, Action.REVISAO, user=perms.user, entity_type="revisao",
              entity_id=revisao.id, document_id=revisao.documento_id,
              before=antes,
              after={"descricao": revisao.descricao, "motivo": revisao.motivo,
                     "status": revisao.status, "emitida_em": revisao.emitida_em})
    return revisao


@router.get("/documentos/{doc_id}/revisoes/comparar", response_model=sch.ComparacaoOut)
def comparar_revisoes(doc_id: int, a: int, b: int, db: Session = Depends(get_db),
                      perms: PermissionService = Depends(get_permissions)):
    """Compara os METADADOS de duas revisões (FASE 35, primeira etapa).

    Só metadados por enquanto — comparar o conteúdo de PDF e CAD depende do
    pipeline de extração (FASE 30) e do provider de CAD (FASE 33).
    """
    perms.exigir(Permission.READ, rec_documento(doc_id))
    _doc_ou_404(db, doc_id)

    revisoes = {
        r.indice: r for r in db.query(Revisao)
        .options(joinedload(Revisao.arquivos))
        .filter(Revisao.documento_id == doc_id, Revisao.indice.in_([a, b])).all()
    }
    if a not in revisoes or b not in revisoes:
        raise HTTPException(404, "Revisão não encontrada neste documento")

    ra, rb = revisoes[a], revisoes[b]
    campos = ("rotulo", "status", "descricao", "motivo", "emitida_em")
    diferencas = [
        {"campo": campo, "de": str(getattr(ra, campo) or ""), "para": str(getattr(rb, campo) or "")}
        for campo in campos
        if getattr(ra, campo) != getattr(rb, campo)
    ]

    nomes_a = {arq.arquivo_nome for arq in ra.arquivos}
    nomes_b = {arq.arquivo_nome for arq in rb.arquivos}
    # Mesmo nome e mesmo checksum: o arquivo não mudou de uma revisão para a
    # outra. É a informação mais útil da comparação.
    checksums_a = {arq.arquivo_nome: arq.checksum_sha256 for arq in ra.arquivos}
    checksums_b = {arq.arquivo_nome: arq.checksum_sha256 for arq in rb.arquivos}

    return {
        "revisao_a": ra, "revisao_b": rb,
        "diferencas": diferencas,
        "arquivos_adicionados": sorted(nomes_b - nomes_a),
        "arquivos_removidos": sorted(nomes_a - nomes_b),
        "arquivos_alterados": sorted(
            nome for nome in nomes_a & nomes_b
            if checksums_a.get(nome) and checksums_b.get(nome)
            and checksums_a[nome] != checksums_b[nome]
        ),
        "arquivos_inalterados": sorted(
            nome for nome in nomes_a & nomes_b
            if checksums_a.get(nome) and checksums_a.get(nome) == checksums_b.get(nome)
        ),
    }


@router.get("/documentos/{doc_id}/revisoes/comparar/conteudo")
def comparar_conteudo(doc_id: int, a: int, b: int, request: Request,
                      db: Session = Depends(get_db),
                      perms: PermissionService = Depends(get_permissions)):
    """Compara o TEXTO dos arquivos de duas revisões (FASE 35).

    Ver `indoc/documents/comparacao.py`. Mostra conteúdo do documento, então é
    auditado como visualização.
    """
    from indoc.auth.deps import get_session_id
    from indoc.documents import comparacao

    perms.exigir(Permission.READ, rec_documento(doc_id))
    _doc_ou_404(db, doc_id)
    revisoes = {
        r.indice: r for r in db.query(Revisao)
        .options(joinedload(Revisao.arquivos))
        .filter(Revisao.documento_id == doc_id, Revisao.indice.in_([a, b])).all()
    }
    if a not in revisoes or b not in revisoes:
        raise HTTPException(404, "Revisão não encontrada neste documento")

    resultado = comparacao.comparar(db, revisoes[a], revisoes[b])
    registrar(db, Action.VISUALIZACAO, user=perms.user, session_id=get_session_id(request),
              entity_type="documento", entity_id=doc_id, document_id=doc_id,
              metadata={"via": "comparacao_de_revisoes", "a": a, "b": b})
    return {"revisao_a": revisoes[a].rotulo, "revisao_b": revisoes[b].rotulo, **resultado}


# ────────────────────────── esquema de revisão ──────────────────────────

@router.put("/projetos/{projeto_id}/esquema-revisao", response_model=sch.EsquemaOut)
def definir_esquema(projeto_id: int, data: sch.EsquemaUpdate,
                    db: Session = Depends(get_db),
                    perms: PermissionService = Depends(get_permissions)):
    """Troca o esquema de rótulo e recalcula os rótulos existentes.

    Só a exibição muda: o `indice` permanece, então arquivos, histórico e
    caminho no disco continuam válidos.
    """
    from indoc.hierarchy.models import Projeto
    from indoc.permissions.service import projeto as rec_projeto

    perms.exigir(Permission.MANAGE_METADATA, rec_projeto(projeto_id))
    projeto = db.query(Projeto).filter(Projeto.id == projeto_id).first()
    if not projeto:
        raise HTTPException(404, "Projeto não encontrado")

    anterior = projeto.esquema_revisao
    projeto.esquema_revisao = data.esquema
    db.commit()

    try:
        total = renumerar_rotulos(db, projeto_id, data.esquema)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None

    registrar(db, Action.EDICAO, user=perms.user, entity_type="projeto",
              entity_id=projeto_id, before={"esquema_revisao": anterior},
              after={"esquema_revisao": data.esquema},
              metadata={"revisoes_renumeradas": total})
    return {"projeto_id": projeto_id, "esquema": data.esquema,
            "revisoes_renumeradas": total}


# ────────────────────────── integridade ──────────────────────────

@router.get("/documentos/arquivos/{arquivo_id}/integridade",
            response_model=sch.IntegridadeOut)
def verificar_integridade(arquivo_id: int, db: Session = Depends(get_db),
                          perms: PermissionService = Depends(get_permissions)):
    """Confere o arquivo em disco contra o checksum gravado (FASE 8).

    Arquivo anterior à FASE 8 não tem checksum; nesse caso a verificação grava
    o atual como linha de base, em vez de responder um "não sei" permanente.
    """
    arq = db.query(DocumentoArquivo).filter(DocumentoArquivo.id == arquivo_id).first()
    if not arq:
        raise HTTPException(404, "Arquivo não encontrado")
    perms.exigir(Permission.READ, rec_documento(arq.documento_id))

    resultado = integridade.verificar_chave(arq.arquivo_path, arq.checksum_sha256)

    if resultado["situacao"] == "sem_registro" and resultado["checksum_atual"]:
        arq.checksum_sha256 = resultado["checksum_atual"]
        arq.tamanho_bytes = resultado.get("tamanho_bytes")
        if not arq.mime_type:
            arq.mime_type = integridade.detectar_mime(arq.arquivo_nome)
        db.commit()
        resultado["observacao"] = (
            "Arquivo anterior à FASE 8: checksum calculado agora e gravado como "
            "linha de base. Não prova que o arquivo não mudou antes disto."
        )

    return {"arquivo_id": arq.id, "arquivo_nome": arq.arquivo_nome, **resultado}


@router.get("/documentos/arquivos/{arquivo_id}/duplicados",
            response_model=list[sch.DuplicadoOut])
def listar_duplicados(arquivo_id: int, db: Session = Depends(get_db),
                      perms: PermissionService = Depends(get_permissions)):
    """Outros arquivos com conteúdo idêntico.

    Informativo: o plano é explícito em avisar, não bloquear. Reenviar o mesmo
    arquivo é legítimo — um desenho que não mudou entre revisões, por exemplo.
    Só aparecem os documentos que o usuário pode ler.
    """
    arq = db.query(DocumentoArquivo).filter(DocumentoArquivo.id == arquivo_id).first()
    if not arq:
        raise HTTPException(404, "Arquivo não encontrado")
    perms.exigir(Permission.READ, rec_documento(arq.documento_id))

    achados = integridade.duplicados(db, arq.checksum_sha256, ignorar_id=arq.id)
    saida = []
    for outro in achados:
        if not perms.pode(Permission.READ, rec_documento(outro.documento_id)):
            continue
        saida.append({
            "arquivo_id": outro.id,
            "arquivo_nome": outro.arquivo_nome,
            "documento_id": outro.documento_id,
            "documento_nome": outro.documento.nome if outro.documento else None,
            "revisao_indice": outro.revisao_indice,
            "created_at": outro.created_at,
        })
    return saida


@router.get("/projetos/{projeto_id}/esquema-revisao", response_model=sch.EsquemaOut)
def obter_esquema(projeto_id: int, db: Session = Depends(get_db),
                  perms: PermissionService = Depends(get_permissions)):
    from indoc.permissions.service import projeto as rec_projeto

    perms.exigir(Permission.READ, rec_projeto(projeto_id))
    return {"projeto_id": projeto_id, "esquema": esquema_do_projeto(db, projeto_id),
            "revisoes_renumeradas": 0}


__all__ = ["router", "schemas_legado"]
