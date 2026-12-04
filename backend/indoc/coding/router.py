"""API da codificação documental (FASE 6).

Templates e contadores são configuração global da instalação: `exige_admin`.
Gerar ou fixar o código de UM documento exige `manage_metadata` nele.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

import schemas as schemas_legado
from database import get_db
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.coding import schemas as sch
from indoc.coding import service
from indoc.coding.models import ContadorCodigo, TemplateCodigo
from indoc.documents.models import Documento
from indoc.permissions.constants import Permission
from indoc.permissions.deps import exige_admin, get_permissions
from indoc.permissions.service import PermissionService
from indoc.permissions.service import documento as rec_documento

router = APIRouter(prefix="/codificacao", tags=["codificacao"])


def _doc_ou_404(db: Session, doc_id: int) -> Documento:
    doc = db.query(Documento).filter(Documento.id == doc_id).first()
    if not doc:
        raise HTTPException(404, "Documento não encontrado")
    return doc


# ────────────────────────── ajuda ──────────────────────────

@router.get("/placeholders", response_model=sch.PlaceholdersOut)
def placeholders(_: PermissionService = Depends(get_permissions)):
    return sch.PlaceholdersOut()


# ────────────────────────── templates ──────────────────────────

@router.get("/templates", response_model=list[sch.TemplateOut])
def listar(db: Session = Depends(get_db), _: PermissionService = Depends(exige_admin)):
    return db.query(TemplateCodigo).order_by(
        TemplateCodigo.escopo, TemplateCodigo.nome
    ).all()


@router.post("/templates", response_model=sch.TemplateOut, status_code=201)
def criar(data: sch.TemplateCreate, db: Session = Depends(get_db),
          perms: PermissionService = Depends(exige_admin)):
    ja = db.query(TemplateCodigo).filter(
        TemplateCodigo.escopo == data.escopo,
        TemplateCodigo.escopo_id.is_(None) if data.escopo_id is None
        else TemplateCodigo.escopo_id == data.escopo_id,
    ).first()
    if ja:
        raise HTTPException(400, "Já existe um template para este escopo")

    obj = TemplateCodigo(
        nome=data.nome, template=data.template,
        escopo=data.escopo, escopo_id=data.escopo_id,
        tamanho_sequencial=data.tamanho_sequencial,
        created_by_id=perms.user.id,
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)
    registrar(db, Action.CRIACAO, user=perms.user, entity_type="template_codigo",
              entity_id=obj.id,
              after={"nome": obj.nome, "template": obj.template, "escopo": obj.escopo})
    return obj


@router.put("/templates/{template_id}", response_model=sch.TemplateOut)
def atualizar(template_id: int, data: sch.TemplateUpdate, db: Session = Depends(get_db),
              perms: PermissionService = Depends(exige_admin)):
    obj = db.query(TemplateCodigo).filter(TemplateCodigo.id == template_id).first()
    if not obj:
        raise HTTPException(404, "Template não encontrado")

    antes = {"nome": obj.nome, "template": obj.template,
             "tamanho_sequencial": obj.tamanho_sequencial, "ativo": obj.ativo}
    for campo in ("nome", "template", "tamanho_sequencial", "ativo"):
        valor = getattr(data, campo)
        if valor is not None:
            setattr(obj, campo, valor)
    db.commit()
    db.refresh(obj)

    # Mudar o template NÃO recodifica documentos já emitidos: o código deles já
    # foi publicado em GRDs e referenciado fora do sistema.
    registrar(db, Action.EDICAO, user=perms.user, entity_type="template_codigo",
              entity_id=obj.id, before=antes,
              after={"nome": obj.nome, "template": obj.template,
                     "tamanho_sequencial": obj.tamanho_sequencial, "ativo": obj.ativo},
              metadata={"nota": "documentos já codificados não são alterados"})
    return obj


@router.delete("/templates/{template_id}", response_model=schemas_legado.OkOut)
def deletar(template_id: int, db: Session = Depends(get_db),
            perms: PermissionService = Depends(exige_admin)):
    obj = db.query(TemplateCodigo).filter(TemplateCodigo.id == template_id).first()
    if not obj:
        raise HTTPException(404, "Template não encontrado")
    antes = {"nome": obj.nome, "template": obj.template, "escopo": obj.escopo}
    db.delete(obj)
    db.commit()
    registrar(db, Action.EXCLUSAO, user=perms.user, entity_type="template_codigo",
              entity_id=template_id, before=antes)
    return {"ok": True}


@router.post("/templates/previa", response_model=sch.PreviaOut)
def previa(data: sch.PreviaIn, db: Session = Depends(get_db),
           _: PermissionService = Depends(exige_admin)):
    """Mostra como o código ficaria, sem consumir o contador.

    Com `documento_id`, usa os dados reais dele; sem, devolve o template com os
    placeholders à mostra.
    """
    provisorio = TemplateCodigo(
        nome="prévia", template=data.template, escopo="global",
        tamanho_sequencial=data.tamanho_sequencial,
    )
    if data.documento_id is None:
        return {"prefixo": data.template, "exemplo": data.template, "faltando": []}

    doc = _doc_ou_404(db, data.documento_id)
    try:
        prefixo = service.montar_prefixo(db, doc, provisorio)
    except service.MetadadoAusente as e:
        return {"prefixo": "", "exemplo": "", "faltando": e.faltando}

    exemplo = prefixo.replace("{seq}", "1".zfill(data.tamanho_sequencial))
    return {"prefixo": prefixo.replace("{seq}", ""), "exemplo": exemplo, "faltando": []}


# ────────────────────────── código do documento ──────────────────────────

@router.post("/documentos/{doc_id}/gerar", response_model=sch.CodigoOut)
def gerar_codigo(doc_id: int, db: Session = Depends(get_db),
                 perms: PermissionService = Depends(get_permissions)):
    """(Re)gera o código a partir do template aplicável.

    Só recodifica documento com código PROVISÓRIO. Um código definitivo já pode
    ter saído em GRD e sido referenciado fora do sistema — trocá-lo quebraria a
    rastreabilidade. Para esse caso existe o código manual, que é explícito e
    fica na auditoria.
    """
    perms.exigir(Permission.MANAGE_METADATA, rec_documento(doc_id))
    doc = _doc_ou_404(db, doc_id)

    if not service.e_provisorio(doc.codigo):
        raise HTTPException(
            400,
            f"O documento já tem código definitivo ('{doc.codigo}'). "
            "Use o código manual se precisar alterá-lo.",
        )

    try:
        novo = service.gerar(db, doc)
    except service.MetadadoAusente as e:
        raise HTTPException(
            400, f"Preencha antes: {', '.join(e.faltando)}"
        ) from None

    if novo is None:
        raise HTTPException(400, "Nenhum template de codificação se aplica a este documento")

    anterior = doc.codigo
    doc.codigo = novo
    db.commit()

    registrar(db, Action.EDICAO, user=perms.user, entity_type="documento",
              entity_id=doc.id, project_id=doc.projeto_id, document_id=doc.id,
              before={"codigo": anterior}, after={"codigo": novo},
              metadata={"origem": "template"})
    return {"documento_id": doc.id, "codigo": novo, "anterior": anterior,
            "provisorio": False, "origem": "template"}


@router.put("/documentos/{doc_id}/manual", response_model=sch.CodigoOut)
def codigo_manual(doc_id: int, data: sch.CodigoManualIn, db: Session = Depends(get_db),
                  perms: PermissionService = Depends(get_permissions)):
    """Código externo informado à mão.

    Existe porque documento migrado de outro sistema, ou recebido de terceiro,
    já chega com código próprio e ele precisa ser preservado. Exige
    `manage_metadata` e fica registrado na auditoria com o valor anterior.
    """
    perms.exigir(Permission.MANAGE_METADATA, rec_documento(doc_id))
    doc = _doc_ou_404(db, doc_id)

    em_uso = db.query(Documento.id).filter(
        Documento.codigo == data.codigo, Documento.id != doc_id
    ).first()
    if em_uso:
        raise HTTPException(400, f"O código '{data.codigo}' já está em uso")

    anterior = doc.codigo
    doc.codigo = data.codigo
    db.commit()

    registrar(db, Action.EDICAO, user=perms.user, entity_type="documento",
              entity_id=doc.id, project_id=doc.projeto_id, document_id=doc.id,
              before={"codigo": anterior}, after={"codigo": data.codigo},
              metadata={"origem": "manual"})
    return {"documento_id": doc.id, "codigo": data.codigo, "anterior": anterior,
            "provisorio": False, "origem": "manual"}


# ────────────────────────── contadores ──────────────────────────

@router.get("/contadores", response_model=list[sch.ContadorOut])
def listar_contadores(db: Session = Depends(get_db),
                      _: PermissionService = Depends(exige_admin)):
    return db.query(ContadorCodigo).order_by(ContadorCodigo.chave).all()


@router.put("/contadores/{contador_id}", response_model=sch.ContadorOut)
def ajustar_contador(contador_id: int, data: sch.ContadorAjuste,
                     db: Session = Depends(get_db),
                     perms: PermissionService = Depends(exige_admin)):
    """Reposiciona o contador.

    Necessário ao migrar de um sistema antigo: se lá o último documento era o
    847, o contador precisa começar dali para não reemitir códigos já usados.
    Diminuir é permitido, mas a UNIQUE de `documentos.codigo` continua
    impedindo duplicata — o gerador pula os números já ocupados.
    """
    contador = db.query(ContadorCodigo).filter(ContadorCodigo.id == contador_id).first()
    if not contador:
        raise HTTPException(404, "Contador não encontrado")

    antes = contador.valor
    contador.valor = data.valor
    contador.observacao = data.observacao
    db.commit()
    db.refresh(contador)

    registrar(db, Action.EDICAO, user=perms.user, entity_type="contador_codigo",
              entity_id=contador.id, before={"valor": antes},
              after={"valor": contador.valor},
              metadata={"chave": contador.chave, "observacao": data.observacao})
    return contador
