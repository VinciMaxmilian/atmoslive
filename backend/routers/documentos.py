import logging
import shutil
import uuid
from pathlib import Path, PurePosixPath
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from sqlalchemy import and_, desc, false, or_
from sqlalchemy.orm import Session, joinedload

import config
import models
import schemas
from auth import get_current_user
from database import get_db
from indoc import antivirus, storage
from indoc.audit.actions import Action
from indoc.audit.service import registrar
from indoc.auth.deps import get_session_id
from indoc.collab import notificacoes
from indoc.core import api
from indoc.documents import integridade, revisao_service
from indoc.permissions.constants import Permission
from indoc.permissions.deps import get_permissions
from indoc.permissions.service import PermissionService
from indoc.permissions.service import documento as rec_documento
from indoc.permissions.service import projeto as rec_projeto
from indoc.workflow import motor
from indoc.workflow import prazo as prazo_service
from utils import extension_allowed, safe_filename, unique_path

logger = logging.getLogger("indoc.documentos")

router = APIRouter(prefix="/documentos", tags=["documentos"])


# ────────────────────────── autorização ──────────────────────────
#
# A decisão de acesso é da ACL (PermissionService). O que sobra aqui é a
# restrição de WORKFLOW — `Atividade.role_requerido`, que diz qual papel detém
# a atividade em que o documento está parado. São coisas diferentes: a ACL
# responde "pode aprovar documentos deste projeto?", o role_requerido responde
# "a bola está com você agora?".
#
# A FASE 11 (responsáveis e matriz de distribuição) substitui o role_requerido
# por regras de responsável de verdade; até lá as duas checagens convivem e
# AMBAS precisam passar.


def _detem_atividade(db: Session, user: models.User, doc: models.Documento) -> bool:
    """Delegado ao motor (FASE 11): ele conhece os modos de responsável —
    usuário, grupo, perfil, responsável do documento — além do
    `role_requerido` legado, que continua valendo."""
    return motor.detem_atividade(db, user, doc, doc.atividade_atual)


def _exigir(condicao: bool, msg: str) -> None:
    if not condicao:
        raise HTTPException(403, msg)


# ────────────────────────── serialização ──────────────────────────

def _detalhe(doc: models.Documento, db: Session) -> schemas.DocumentoDetalheOut:
    """Monta o detalhe do documento. `valores_campos` combina a definição do
    formulário (todos os campos do tipo) com os valores já preenchidos."""
    campos = db.query(models.CampoFormulario).filter(
        models.CampoFormulario.tipo_documento_id == doc.tipo_documento_id
    ).order_by(models.CampoFormulario.ordem).all()
    valores_map = {v.campo_id: v.valor for v in doc.valores_campos}

    out = schemas.DocumentoDetalheOut.model_validate(doc)
    out.valores_campos = [
        schemas.ValorCampoOut(
            campo_id=c.id, campo_nome=c.nome, campo_tipo=c.tipo,
            opcoes=c.opcoes, valor=valores_map.get(c.id),
            obrigatorio=bool(c.obrigatorio), ajuda=c.ajuda, secao=c.secao,
            taxonomia_slug=c.taxonomia_slug,
        )
        for c in campos
        # Campo desativado some do formulário, salvo se o documento tem valor nele.
        if c.ativo is not False or c.id in valores_map
    ]
    return out


def _load(doc_id: int, db: Session) -> Optional[models.Documento]:
    return db.query(models.Documento).options(
        joinedload(models.Documento.responsavel),
        joinedload(models.Documento.atividade_atual).joinedload(models.Atividade.fluxo),
        joinedload(models.Documento.arquivos).joinedload(models.DocumentoArquivo.uploaded_by),
        joinedload(models.Documento.arquivos).joinedload(models.DocumentoArquivo.atividade),
        joinedload(models.Documento.historico).joinedload(models.HistoricoWorkflow.user),
        joinedload(models.Documento.historico).joinedload(models.HistoricoWorkflow.atividade_origem),
        joinedload(models.Documento.historico).joinedload(models.HistoricoWorkflow.atividade_destino),
        joinedload(models.Documento.valores_campos).joinedload(models.ValorCampo.campo),
    ).filter(models.Documento.id == doc_id).first()


def _load_ou_404(doc_id: int, db: Session) -> models.Documento:
    doc = _load(doc_id, db)
    if not doc:
        raise HTTPException(404, "Documento não encontrado")
    return doc


# ────────────────────────── endpoints ──────────────────────────

@router.get("", response_model=schemas.PaginaDocumentosOut)
def listar(
    nome: str = None,
    id: int = None,
    ambiente_id: int = None,
    area_id: int = None,
    projeto_id: int = None,
    tipo_documento_id: int = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(config.DEFAULT_PAGE_SIZE, ge=1, le=config.MAX_PAGE_SIZE),
    ordenar: Optional[str] = Query(
        None, description="Campo de ordenação; prefixo '-' para decrescente. "
                          "Ex.: -criado_em, codigo, nome"),
    db: Session = Depends(get_db),
    perms: PermissionService = Depends(get_permissions),
):
    q = db.query(models.Documento).options(
        joinedload(models.Documento.responsavel),
        joinedload(models.Documento.atividade_atual).joinedload(models.Atividade.fluxo),
    )
    q = _somente_legiveis(q, perms)
    if id:                 q = q.filter(models.Documento.id == id)
    if nome:               q = q.filter(models.Documento.nome.ilike(f"%{nome}%"))
    if ambiente_id:        q = q.filter(models.Documento.ambiente_id == ambiente_id)
    if area_id:            q = q.filter(models.Documento.area_id == area_id)
    if projeto_id:         q = q.filter(models.Documento.projeto_id == projeto_id)
    if tipo_documento_id:  q = q.filter(models.Documento.tipo_documento_id == tipo_documento_id)

    total = q.count()
    # FASE 54: ordenação só pelas colunas declaradas aqui; `id` desempata para
    # a paginação não repetir nem pular linha entre páginas.
    q = api.ordenar(q, ordenar, {
        "codigo": models.Documento.codigo, "nome": models.Documento.nome,
        "criado_em": models.Documento.created_at,
        "revisao": models.Documento.revisao_indice,
    }, padrao=[desc(models.Documento.created_at)]).order_by(models.Documento.id.desc())
    docs = q.offset(skip).limit(limit).all()
    return {"total": total, "skip": skip, "limit": limit, "itens": docs}


def _somente_legiveis(q, perms: PermissionService):
    """Restringe a query ao que o usuário pode ler.

    Sem isto a ACL protegeria `GET /documentos/{id}` enquanto a listagem
    continuaria devolvendo a base inteira — a falha D1 do roadmap.

    Regra: vale o projeto, salvo regra no próprio documento, que sobrescreve
    nos dois sentidos (um allow no documento entra mesmo com o projeto
    fechado; um deny sai mesmo com o projeto aberto).
    """
    projetos = perms.projetos_legiveis()
    if projetos is None:  # admin: sem restrição
        return q

    concedidos, negados = perms.documentos_com_regra_propria()

    condicao = models.Documento.projeto_id.in_(projetos) if projetos else false()
    if negados:
        condicao = and_(condicao, ~models.Documento.id.in_(negados))
    if concedidos:
        condicao = or_(condicao, models.Documento.id.in_(concedidos))
    return q.filter(condicao)


def _validar_hierarquia(db: Session, ambiente_id: int, area_id: int,
                        projeto_id: int, tipo_documento_id: int) -> None:
    """Garante que projeto→área→ambiente são consistentes entre si."""
    projeto = db.query(models.Projeto).filter(models.Projeto.id == projeto_id).first()
    if not projeto:
        raise HTTPException(400, "Projeto não encontrado")
    area = db.query(models.Area).filter(models.Area.id == area_id).first()
    if not area or projeto.area_id != area.id:
        raise HTTPException(400, "Projeto não pertence à área informada")
    if area.ambiente_id != ambiente_id:
        raise HTTPException(400, "Área não pertence ao ambiente informado")
    if not db.query(models.TipoDocumento).filter(
        models.TipoDocumento.id == tipo_documento_id
    ).first():
        raise HTTPException(400, "Tipo de documento não encontrado")


@router.post("/upload", response_model=schemas.UploadAceitoOut, status_code=202)
async def upload(
    nome: str = Form(..., min_length=1, max_length=500),
    ambiente_id: int = Form(...),
    area_id: int = Form(...),
    projeto_id: int = Form(...),
    tipo_documento_id: int = Form(...),
    arquivos: list[UploadFile] = File(...),
    observacao: str = Form(None),
    request: Request = None,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
    perms: PermissionService = Depends(get_permissions),
):
    _validar_hierarquia(db, ambiente_id, area_id, projeto_id, tipo_documento_id)
    # Checado no PROJETO de destino: quem pode criar num projeto não pode,
    # por isso, criar em qualquer outro.
    perms.exigir(Permission.CREATE, rec_projeto(projeto_id))

    job_id = str(uuid.uuid4())
    tmp_dir = config.UPLOAD_DIR / "tmp" / job_id
    tmp_dir.mkdir(parents=True, exist_ok=True)

    arquivos_info = []
    try:
        for arquivo in arquivos:
            filename = safe_filename(arquivo.filename or "")
            if not extension_allowed(filename):
                raise HTTPException(400, f"Extensão não permitida: '{filename}'")
            # unique_path evita que dois arquivos de mesmo nome no mesmo envio
            # se sobrescrevam na área temporária.
            tmp_path = unique_path(tmp_dir, filename)
            await _gravar_em_disco(arquivo, tmp_path)
            arquivos_info.append({"filename": tmp_path.name, "tmp_path": str(tmp_path)})
    except Exception:
        shutil.rmtree(str(tmp_dir), ignore_errors=True)
        raise

    db.add(models.UploadJob(id=job_id, status="pendente"))
    db.commit()

    registrar(
        db, Action.UPLOAD, user=user, session_id=get_session_id(request),
        entity_type="upload_job", project_id=projeto_id,
        metadata={"job_id": job_id, "nome": nome.strip(),
                  "arquivos": [a["filename"] for a in arquivos_info]},
    )

    from tasks import processar_upload
    processar_upload.delay(
        job_id=job_id,
        metadata={
            "nome": nome.strip(),
            "ambiente_id": ambiente_id,
            "area_id": area_id,
            "projeto_id": projeto_id,
            "tipo_documento_id": tipo_documento_id,
            "responsavel_id": user.id,
            "observacao": observacao or None,
        },
        arquivos_tmp=arquivos_info,
    )

    return {"job_id": job_id, "status": "pendente", "total_arquivos": len(arquivos_info)}


async def _gravar_em_disco(arquivo: UploadFile, destino: Path) -> int:
    """Escreve o upload em chunks, respeitando MAX_UPLOAD_BYTES.

    Em caso de erro remove o arquivo parcial antes de propagar.
    """
    size = 0
    try:
        with open(destino, "wb") as f:
            while True:
                chunk = await arquivo.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > config.MAX_UPLOAD_BYTES:
                    raise HTTPException(
                        413,
                        f"'{destino.name}' excede o limite de "
                        f"{config.MAX_UPLOAD_BYTES // (1024 * 1024)}MB",
                    )
                f.write(chunk)
    except Exception:
        destino.unlink(missing_ok=True)
        raise
    return size


@router.get("/jobs/{job_id}", response_model=schemas.JobOut)
def status_job(job_id: str, db: Session = Depends(get_db), _=Depends(get_current_user)):
    job = db.query(models.UploadJob).filter(models.UploadJob.id == job_id).first()
    if not job:
        raise HTTPException(404, "Job não encontrado")
    return job


@router.get("/arquivos/{arquivo_id}/download")
def baixar_arquivo(arquivo_id: int, request: Request, db: Session = Depends(get_db),
                   perms: PermissionService = Depends(get_permissions)):
    """Download autorizado. Os arquivos não são servidos como estáticos
    públicos — o caminho no disco nunca é exposto ao cliente."""
    arq = db.query(models.DocumentoArquivo).filter(
        models.DocumentoArquivo.id == arquivo_id
    ).first()
    if not arq:
        raise HTTPException(404, "Arquivo não encontrado")

    # A permissão é do DOCUMENTO: o arquivo é só a representação física dele.
    perms.exigir(Permission.DOWNLOAD, rec_documento(arq.documento_id))
    antivirus.exigir_disponivel(arq)

    # arquivo_path vem do banco, mas o storage valida a chave mesmo assim:
    # registro antigo/corrompido não pode virar leitura arbitrária.
    acervo = storage.obter()
    try:
        presente = acervo.existe(arq.arquivo_path)
    except storage.ChaveInvalida:
        logger.error("arquivo_path inválido (id=%s): %r", arq.id, arq.arquivo_path)
        raise HTTPException(404, "Arquivo não encontrado") from None
    if not presente:
        raise HTTPException(404, "Arquivo não encontrado no armazenamento")

    registrar(
        db, Action.DOWNLOAD, user=perms.user, session_id=get_session_id(request),
        entity_type="documento_arquivo", entity_id=arq.id,
        document_id=arq.documento_id,
        metadata={"arquivo": arq.arquivo_nome, "revisao_indice": arq.revisao_indice},
    )
    # FASE 37: com a marca obrigatória ligada, o download comum também sai
    # carimbado — quem baixa por aqui nunca leva um PDF "limpo".
    from indoc.copies import marca
    if config.MARCA_DAGUA_PADRAO and marca.suporta(arq.arquivo_nome):
        from indoc.copies.router import _resposta, carimbo_nao_controlada

        rotulo = arq.revisao.rotulo if arq.revisao else None
        titulo, rodape = carimbo_nao_controlada(perms.user, rotulo, arq.documento)
        with acervo.caminho_local(arq.arquivo_path) as caminho:
            conteudo = marca.carimbar(caminho, arq.arquivo_nome, titulo, rodape)
        return _resposta(conteudo, arq.arquivo_nome)
    return acervo.resposta(arq.arquivo_path, arq.arquivo_nome, "application/octet-stream")


@router.post("/{doc_id}/upload-revisao", response_model=schemas.DocumentoDetalheOut)
async def upload_revisao(
    doc_id: int,
    arquivo: UploadFile = File(...),
    observacao: str = Form(None),
    request: Request = None,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
    perms: PermissionService = Depends(get_permissions),
):
    doc = _load_ou_404(doc_id, db)
    perms.exigir(Permission.REVISE, rec_documento(doc_id))
    # Além da ACL, a restrição de workflow: o responsável sempre pode revisar
    # o próprio documento; os demais só se detiverem a atividade atual.
    _exigir(doc.responsavel_id == user.id or _detem_atividade(db, user, doc),
            "Sem permissão para enviar revisão deste documento")

    # FASE 38: documento fora de uso não ganha revisão; reativa-se antes.
    from indoc.documents import ciclo
    try:
        ciclo.exigir_vigente(doc, "receber revisão nova")
    except ciclo.MudancaRecusada as e:
        raise HTTPException(409, str(e)) from None

    filename = safe_filename(arquivo.filename or "")
    if not extension_allowed(filename):
        raise HTTPException(400, f"Extensão não permitida: '{filename}'")

    # Grava primeiro na área temporária: o checksum sai do arquivo local e só
    # depois o conteúdo segue para o storage (FASE 59).
    tmp_dir = config.UPLOAD_DIR / "tmp" / str(uuid.uuid4())
    tmp_dir.mkdir(parents=True, exist_ok=True)
    try:
        tmp_path = tmp_dir / filename
        await _gravar_em_disco(arquivo, tmp_path)
        info = integridade.metadados(tmp_path, filename)
        # FASE 60: aqui a resposta é síncrona, então arquivo infectado é
        # recusado na hora em vez de ir para a quarentena.
        varredura = antivirus.verificar(tmp_path)
        if varredura and varredura.status == antivirus.StatusAntivirus.INFECTADO:
            registrar(db, Action.ANTIVIRUS, user=user, session_id=get_session_id(request),
                      entity_type="documento", entity_id=doc.id, document_id=doc.id,
                      project_id=doc.projeto_id,
                      metadata={"arquivo": filename, "status": varredura.status.value,
                                "assinatura": varredura.assinatura, "recusado": True})
            raise HTTPException(422, "Arquivo recusado: o antivírus encontrou ameaça "
                                     f"({varredura.assinatura})")
        acervo = storage.obter()
        rel_path = acervo.reservar(storage.pasta_revisao(
            doc.ambiente.nome, doc.area.nome, doc.projeto.nome,
            doc.nome, str(doc.revisao_indice + 1),
        ), filename)
        acervo.gravar(rel_path, tmp_path)
    finally:
        shutil.rmtree(str(tmp_dir), ignore_errors=True)

    revisao = revisao_service.sincronizar_atual(db, doc, criada_por_id=user.id)

    novo = models.DocumentoArquivo(
        documento_id=doc.id, revisao_id=revisao.id,
        arquivo_nome=PurePosixPath(rel_path).name,
        arquivo_path=rel_path,
        revisao_indice=doc.revisao_indice, uploaded_by_id=user.id,
        atividade_id=doc.atividade_atual_id,
        observacao=observacao or None,
        **info,
    )
    antivirus.aplicar(novo, varredura)
    db.add(novo)
    db.commit()
    # FASE 30: texto extraído fora da requisição.
    from indoc.search import service as busca
    if not antivirus.bloqueado(novo.antivirus_status):
        busca.agendar([novo.id])

    registrar(
        db, Action.REVISAO, user=user, session_id=get_session_id(request),
        entity_type="documento", entity_id=doc.id,
        project_id=doc.projeto_id, document_id=doc.id,
        metadata={"arquivo": novo.arquivo_nome, "revisao_indice": doc.revisao_indice,
                  "observacao": observacao or None},
    )
    return _detalhe(_load_ou_404(doc_id, db), db)


@router.get("/{doc_id}", response_model=schemas.DocumentoDetalheOut)
def detalhe(doc_id: int, request: Request, db: Session = Depends(get_db),
            perms: PermissionService = Depends(get_permissions)):
    perms.exigir(Permission.READ, rec_documento(doc_id))
    doc = _load_ou_404(doc_id, db)
    registrar(
        db, Action.VISUALIZACAO, user=perms.user, session_id=get_session_id(request),
        entity_type="documento", entity_id=doc.id,
        project_id=doc.projeto_id, document_id=doc.id,
    )
    return _detalhe(doc, db)


@router.put("/{doc_id}/campos", response_model=schemas.CamposSalvosOut)
def atualizar_campos(doc_id: int, data: schemas.CamposUpdate, request: Request,
                     db: Session = Depends(get_db),
                     perms: PermissionService = Depends(get_permissions)):
    perms.exigir(Permission.MANAGE_METADATA, rec_documento(doc_id))
    doc = db.query(models.Documento).filter(models.Documento.id == doc_id).first()
    if not doc:
        raise HTTPException(404, "Documento não encontrado")

    # Só aceita campos que pertencem ao tipo de documento — impede gravar
    # valores órfãos, ligados a formulário de outro tipo.
    validos = {
        c.id for c in db.query(models.CampoFormulario.id).filter(
            models.CampoFormulario.tipo_documento_id == doc.tipo_documento_id
        ).all()
    }
    invalidos = {i.campo_id for i in data.valores} - validos
    if invalidos:
        raise HTTPException(
            400, f"Campos não pertencem ao tipo do documento: {sorted(invalidos)}"
        )

    # FASES 47/48: tipo, regex, limites, obrigatoriedade dos visíveis e regras
    # de negócio — tudo no servidor, antes de gravar.
    from indoc.forms import service as formularios
    resultado, normalizados = formularios.validar(
        db, doc, user=perms.user, novos={i.campo_id: i.valor for i in data.valores},
        sistemicos=False)
    if not resultado.ok:
        raise HTTPException(422, {"mensagem": "Formulário com erros", "erros": resultado.erros,
                                  "avisos": resultado.avisos})

    existentes = {
        v.campo_id: v for v in db.query(models.ValorCampo).filter(
            models.ValorCampo.documento_id == doc_id
        ).all()
    }
    antes = {cid: v.valor for cid, v in existentes.items()}
    for cid, valor in normalizados.items():
        if cid in existentes:
            existentes[cid].valor = valor
        else:
            db.add(models.ValorCampo(documento_id=doc_id, campo_id=cid, valor=valor))
    db.commit()

    registrar(
        db, Action.ALTERACAO_METADATA, user=perms.user, session_id=get_session_id(request),
        entity_type="documento", entity_id=doc.id,
        project_id=doc.projeto_id, document_id=doc.id,
        before=antes,
        after=normalizados,
    )
    return {"ok": True, "avisos": resultado.avisos}


ROTULOS_ACAO = {"aprovado": "Aprovar", "reprovado": "Reprovar"}


@router.get("/{doc_id}/acoes")
def acoes_disponiveis(doc_id: int, db: Session = Depends(get_db),
                      user: models.User = Depends(get_current_user),
                      perms: PermissionService = Depends(get_permissions)):
    """O que ESTE usuário pode fazer agora no workflow do documento.

    Mesmas regras do `transitar`: deter a atividade atual e ter `approve`
    (ou `reject`, para reprovar). A tela mostra só estes botões — antes não
    havia botão nenhum, e o workflow só andava pela API.
    """
    perms.exigir(Permission.READ, rec_documento(doc_id))
    doc = _load_ou_404(doc_id, db)
    if not doc.atividade_atual_id:
        return {"pode_agir": False, "motivo": "Documento fora de workflow", "acoes": []}
    if not _detem_atividade(db, user, doc):
        return {"pode_agir": False, "acoes": [],
                "motivo": f"A etapa \"{doc.atividade_atual.nome}\" não está com você"}
    nomes = sorted({acao for (acao,) in db.query(models.ConfigTransicao.acao).filter(
        models.ConfigTransicao.atividade_origem_id == doc.atividade_atual_id).all()})
    acoes = [
        {"acao": a, "rotulo": ROTULOS_ACAO.get(a, a.replace("_", " ").capitalize())}
        for a in nomes
        if perms.pode(Permission.REJECT if a == "reprovado" else Permission.APPROVE,
                      rec_documento(doc_id))
    ]
    return {"pode_agir": bool(acoes), "acoes": acoes,
            "motivo": None if acoes else "Sem ação permitida para o seu perfil nesta etapa"}


@router.post("/{doc_id}/transitar", response_model=schemas.DocumentoDetalheOut)
def transitar(doc_id: int, req: schemas.TransicaoRequest, request: Request,
              db: Session = Depends(get_db), user: models.User = Depends(get_current_user),
              perms: PermissionService = Depends(get_permissions)):
    doc = _load_ou_404(doc_id, db)
    if not doc.atividade_atual_id:
        raise HTTPException(400, "Documento sem atividade atual")
    # Aprovar e reprovar são permissões distintas: dá para deixar alguém
    # devolver um documento sem poder liberá-lo. Ações configuráveis criadas
    # na FASE 9 caem em `approve` por padrão.
    exigida = Permission.REJECT if req.acao == "reprovado" else Permission.APPROVE
    perms.exigir(exigida, rec_documento(doc_id))
    _exigir(_detem_atividade(db, user, doc), "Sem permissão para transitar este documento")

    origem_id = doc.atividade_atual_id

    # FASE 9: o motor escolhe o destino entre as transições da ação, pela
    # condição de cada uma, e atravessa os nós automáticos que vierem no
    # caminho. Com uma única transição incondicional — o caso de antes desta
    # fase — o resultado é idêntico ao anterior.
    revisao_service.sincronizar_atual(db, doc, criada_por_id=user.id)
    movimento = motor.mover(db, doc, req.acao, user)
    if movimento is None:
        raise HTTPException(400, f"Sem transição configurada para '{req.acao}'")

    db.add(models.HistoricoWorkflow(
        documento_id=doc.id, atividade_origem_id=origem_id,
        atividade_destino_id=movimento.destino.id,
        acao=req.acao, user_id=user.id, observacao=req.observacao,
    ))

    # FASE 12: fecha o prazo da atividade que ficou para trás e abre o da nova.
    prazo_service.concluir(db, doc, origem_id)
    prazo_service.abrir(db, doc, movimento.destino, movimento.prazo)

    db.commit()

    # FASE 18: avisa quem passa a deter o documento. Falha aqui não desfaz a
    # transição, que já foi persistida.
    notificacoes.notificar_movimentacao(db, doc, movimento.destino, req.acao, user)

    registrar(
        db,
        Action.APROVACAO if req.acao == "aprovado" else Action.REPROVACAO,
        user=user, session_id=get_session_id(request),
        entity_type="documento", entity_id=doc.id,
        project_id=doc.projeto_id, document_id=doc.id,
        before={"atividade_atual_id": origem_id},
        after={"atividade_atual_id": movimento.destino.id,
               "revisao_indice": doc.revisao_indice},
        metadata={
            "acao": req.acao,
            "observacao": req.observacao,
            "saltos": len(movimento.transicoes),
            "gerou_revisao": movimento.gerou_revisao,
            "ciclo_interrompido": movimento.parou_por_ciclo or None,
        },
    )

    # FASE 55: eventos para webhooks e integrações — depois do commit.
    from indoc.integrations import eventos
    from indoc.workflow.tipos import NOS_FINAIS
    dados = {"documento_id": doc.id, "codigo": doc.codigo, "titulo": doc.nome,
             "projeto_id": doc.projeto_id, "acao": req.acao,
             "atividade": movimento.destino.nome}
    if req.acao in ("aprovado", "reprovado"):
        eventos.publicar(db, req.acao, dados)
    if movimento.gerou_revisao:
        eventos.publicar(db, "revisao_criada", {**dados, "revisao_indice": doc.revisao_indice})
    if movimento.destino.tipo not in NOS_FINAIS:
        eventos.publicar(db, "tarefa_criada", dados)
    return _detalhe(_load_ou_404(doc_id, db), db)
