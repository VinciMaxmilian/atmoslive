import logging
import shutil
from pathlib import Path, PurePosixPath

import config
import models
from celery_app import celery_app
from database import SessionLocal
from indoc import antivirus, storage
from indoc.coding import service as coding
from indoc.documents import integridade, revisao_service
from indoc.jobs import filas
from indoc.taxonomy.constants import CONFIDENCIALIDADE_PADRAO, STATUS_VIGENTE
from indoc.workflow import prazo as prazo_service

logger = logging.getLogger("indoc.tasks")

# Ação usada quando um documento existente recebe novo upload.
# O reenvio equivale a submeter de novo para aprovação.
ACAO_REENVIO = "aprovado"


def _registrar_ameacas(db, doc, arquivos, user_id) -> None:
    """Auditoria de cada arquivo que o antivírus não liberou (FASE 60)."""
    from indoc.audit.actions import Action
    from indoc.audit.service import registrar

    for a in arquivos:
        if a.antivirus_status in (None, antivirus.StatusAntivirus.LIMPO):
            continue
        registrar(db, Action.ANTIVIRUS, user_id=user_id, entity_type="documento_arquivo",
                  entity_id=a.id, document_id=doc.id, project_id=doc.projeto_id,
                  metadata={"arquivo": a.arquivo_nome, "status": a.antivirus_status,
                            "assinatura": a.antivirus_assinatura,
                            "detalhe": a.antivirus_detalhe})


def _atividade_inicial(db) -> int | None:
    """Primeira atividade do Fluxo 0 — o estado inicial de todo documento novo."""
    fluxo_zero = db.query(models.Fluxo).filter(models.Fluxo.numero == 0).first()
    if not fluxo_zero or not fluxo_zero.atividades:
        raise RuntimeError(
            "Fluxo inicial ausente: crie o Fluxo 0 com ao menos uma atividade "
            "antes de enviar documentos."
        )
    return fluxo_zero.atividades[0].id


def _codificar(db, doc) -> None:
    """Aplica o template de codificação, se houver um que sirva (FASE 6).

    Falha aqui NUNCA derruba o upload: o documento já nasceu com código
    provisório e continua utilizável. Quem configura codificação pode gerar o
    definitivo depois, por `POST /codificacao/documentos/{id}/gerar`.

    Os motivos de não codificar agora são normais, não erros:
    - nenhum template configurado na instalação;
    - o template pede disciplina/tipo, que o upload ainda não informa.
    """
    try:
        codigo = coding.gerar(db, doc)
    except coding.MetadadoAusente as faltando:
        logger.info(
            "Documento %s fica com código provisório: %s",
            doc.id, ", ".join(faltando.faltando),
        )
        return
    except Exception:
        logger.exception("Falha ao gerar código do documento %s", doc.id)
        return

    if codigo:
        doc.codigo = codigo


def _destino_reenvio(db, origem_id: int) -> tuple[int, bool]:
    """Para onde vai um documento reenviado, a partir da atividade `origem_id`.

    Usa exclusivamente a transição configurada para ACAO_REENVIO. Se não
    houver, o documento permanece onde está — antes havia um fallback de
    "próxima atividade por ID" que dependia da ordem de criação no banco e
    quebrava se as atividades fossem recriadas.

    Retorna (atividade_destino_id, gera_nova_revisao).
    """
    trans = db.query(models.ConfigTransicao).filter(
        models.ConfigTransicao.atividade_origem_id == origem_id,
        models.ConfigTransicao.acao == ACAO_REENVIO,
    ).first()
    if not trans:
        logger.warning(
            "Sem transição '%s' configurada a partir da atividade %s; "
            "documento permanece na atividade atual.", ACAO_REENVIO, origem_id
        )
        return origem_id, False
    return trans.atividade_destino_id, bool(trans.gera_nova_revisao)


@celery_app.task(bind=True, name="processar_upload", autoretry_for=())
def processar_upload(self, job_id: str, metadata: dict, arquivos_tmp: list):
    """Cria o documento (ou a revisão) a partir dos arquivos temporários.

    Idempotente (FASE 61): o job concluído não é refeito — com `acks_late` a
    mesma mensagem pode chegar duas vezes, e refazer um upload por nome
    criaria uma revisão fantasma. Os temporários só são apagados no sucesso:
    falha transitória tenta de novo com eles, falha definitiva os deixa para
    o reprocessamento pelo dead-letter (a limpeza periódica recolhe depois).
    """
    db = SessionLocal()
    gravadas: list[str] = []
    concluido = False
    try:
        job = db.query(models.UploadJob).filter(models.UploadJob.id == job_id).first()
        if not job:
            logger.error("Job %s não encontrado", job_id)
            return
        if job.status == "concluido":
            logger.info("Job %s já concluído; mensagem repetida ignorada", job_id)
            concluido = True
            return job.documento_id
        job.status = "processando"
        db.commit()

        # ── Upsert: mesmo nome + projeto = mesmo documento ──
        doc = db.query(models.Documento).filter(
            models.Documento.nome == metadata["nome"],
            models.Documento.projeto_id == metadata["projeto_id"],
        ).first()

        if doc is None:
            ativ_id = _atividade_inicial(db)
            old_ativ_id = None
            doc = models.Documento(
                # Provisório aqui; a codificação definitiva vem logo abaixo,
                # quando já houver id e hierarquia resolvidos.
                codigo=coding.codigo_provisorio(),
                nome=metadata["nome"],
                ambiente_id=metadata["ambiente_id"],
                area_id=metadata["area_id"],
                projeto_id=metadata["projeto_id"],
                tipo_documento_id=metadata["tipo_documento_id"],
                responsavel_id=metadata["responsavel_id"],
                atividade_atual_id=ativ_id,
                revisao_indice=0,
            )
            # FASE 4: todo documento nasce vigente e interno; o usuário
            # refina depois. Deixar nulo obrigaria toda consulta a tratar o
            # caso "sem status", que não existe no domínio.
            doc.status_documental = STATUS_VIGENTE
            doc.confidencialidade = CONFIDENCIALIDADE_PADRAO
            doc.originador_id = metadata["responsavel_id"]
            db.add(doc)
            db.flush()
            _codificar(db, doc)
            acao_historico = "upload_inicial"
        else:
            old_ativ_id = doc.atividade_atual_id
            ativ_id = old_ativ_id
            if old_ativ_id:
                ativ_id, nova_revisao = _destino_reenvio(db, old_ativ_id)
                if nova_revisao:
                    revisao_service.avancar(
                        db, doc, criada_por_id=metadata["responsavel_id"],
                        motivo="Reenvio do documento",
                    )
                doc.atividade_atual_id = ativ_id
            acao_historico = "reenvio"

        # ── Nomes para montar o caminho hierárquico ──
        amb = db.query(models.Ambiente).filter(models.Ambiente.id == doc.ambiente_id).first()
        area = db.query(models.Area).filter(models.Area.id == doc.area_id).first()
        proj = db.query(models.Projeto).filter(models.Projeto.id == doc.projeto_id).first()
        if not (amb and area and proj):
            raise RuntimeError("Hierarquia do documento incompleta (ambiente/área/projeto)")

        pasta = storage.pasta_revisao(
            amb.nome, area.nome, proj.nome, doc.nome, str(doc.revisao_indice + 1),
        )
        acervo = storage.obter()

        # FASE 7: a revisão corrente vira entidade antes de qualquer arquivo
        # ser gravado — é ela que os arquivos passam a referenciar.
        revisao = revisao_service.sincronizar_atual(
            db, doc, criada_por_id=metadata["responsavel_id"]
        )

        novos_arquivos = []
        for arq_info in arquivos_tmp:
            tmp_path = Path(arq_info["tmp_path"])
            if not tmp_path.is_file():
                logger.error("Arquivo temporário ausente: %s", tmp_path)
                continue
            # FASE 8: checksum calculado na chegada. Depois só dá para
            # conferir se bate — não dá para saber o que o arquivo era.
            info = integridade.metadados(tmp_path, arq_info["filename"])

            # FASE 60: varredura antes de entrar no acervo. Infectado vai para
            # a quarentena e nunca é servido; o registro fica para auditoria.
            varredura = antivirus.verificar(tmp_path)
            infectado = (varredura is not None
                         and varredura.status == antivirus.StatusAntivirus.INFECTADO)
            destino = storage.juntar(antivirus.PASTA_QUARENTENA, pasta) if infectado else pasta

            # FASE 59: daqui em diante o arquivo é uma chave no storage.
            rel_path = acervo.reservar(destino, arq_info["filename"])
            # Cópia, não move: se algo falhar adiante, a nova tentativa ainda
            # encontra o temporário.
            gravadas.append(rel_path)
            acervo.gravar(rel_path, tmp_path, mover=False)

            novo = models.DocumentoArquivo(
                documento_id=doc.id,
                revisao_id=revisao.id,
                arquivo_nome=PurePosixPath(rel_path).name,
                arquivo_path=rel_path,
                revisao_indice=doc.revisao_indice,
                uploaded_by_id=metadata["responsavel_id"],
                atividade_id=ativ_id,
                observacao=metadata.get("observacao"),
                **info,
            )
            antivirus.aplicar(novo, varredura)
            db.add(novo)
            novos_arquivos.append(novo)

        # ── Histórico ──
        if ativ_id:
            db.add(models.HistoricoWorkflow(
                documento_id=doc.id,
                atividade_origem_id=old_ativ_id,
                atividade_destino_id=ativ_id,
                acao=acao_historico,
                user_id=metadata["responsavel_id"],
                observacao=metadata.get("observacao"),
            ))

        # FASE 12: a atividade em que o documento parou passa a contar prazo.
        if ativ_id:
            ativ = db.query(models.Atividade).filter(
                models.Atividade.id == ativ_id
            ).first()
            if ativ and old_ativ_id and old_ativ_id != ativ_id:
                prazo_service.concluir(db, doc, old_ativ_id)
            if ativ:
                from indoc.workflow import motor
                prazo_service.abrir(db, doc, ativ, motor.calcular_prazo(db, ativ))

        job.status = "concluido"
        job.documento_id = doc.id
        db.commit()
        # Daqui em diante o documento existe: nada abaixo pode desfazê-lo.
        concluido = True
        logger.info("Job %s concluído (documento %s)", job_id, doc.id)

        # FASE 30: extração de texto em tarefa própria, DEPOIS do commit — um
        # PDF que o extrator não consiga ler não pode desfazer o upload.
        from indoc.search import service as busca
        liberados = [a for a in novos_arquivos if not antivirus.bloqueado(a.antivirus_status)]
        busca.agendar([a.id for a in liberados])
        _registrar_ameacas(db, doc, novos_arquivos, metadata["responsavel_id"])

        # FASE 55: documento novo ou revisão nova, para webhooks e integrações.
        from indoc.integrations import eventos
        dados = {"documento_id": doc.id, "codigo": doc.codigo, "titulo": doc.nome,
                 "projeto_id": doc.projeto_id, "revisao_indice": doc.revisao_indice}
        eventos.publicar(db, "documento_criado" if acao_historico == "upload_inicial"
                         else "revisao_criada", dados)

    except Exception as exc:
        db.rollback()
        if not concluido:
            # O banco voltou atrás; o que foi copiado ao storage nesta
            # tentativa viraria órfão.
            for chave in gravadas:
                try:
                    storage.obter().remover(chave)
                except Exception:
                    logger.warning("Não foi possível remover %s do storage", chave)
        transitorio = isinstance(exc, filas.TRANSITORIOS) and not concluido
        if transitorio and self.request.retries < self.max_retries:
            logger.warning("Upload job %s: falha transitória (%s), nova tentativa", job_id, exc)
            _marcar_job(db, job_id, "pendente", None)
            raise self.retry(exc=exc, countdown=min(600, 2 ** (self.request.retries + 1))) from exc
        logger.exception("Erro ao processar upload job %s", job_id)
        if not concluido:
            _marcar_job(db, job_id, "erro", str(exc)[:500])
        raise
    finally:
        if concluido:
            shutil.rmtree(str(config.UPLOAD_DIR / "tmp" / job_id), ignore_errors=True)
        db.close()


def _marcar_job(db, job_id: str, status: str, erro: str | None) -> None:
    try:
        j = db.query(models.UploadJob).filter(models.UploadJob.id == job_id).first()
        if j:
            j.status, j.erro_msg = status, erro
            db.commit()
    except Exception:
        logger.exception("Falha ao registrar estado do job %s", job_id)


@celery_app.task(name="tasks.limpar_temporarios")
def limpar_temporarios() -> int:
    """Apaga áreas temporárias de upload mais velhas que TMP_RETENCAO_HORAS
    (FASE 61). Job ainda pendente/processando nunca é tocado."""
    import time

    raiz = config.UPLOAD_DIR / "tmp"
    if config.TMP_RETENCAO_HORAS <= 0 or not raiz.is_dir():
        return 0
    limite = time.time() - config.TMP_RETENCAO_HORAS * 3600
    db = SessionLocal()
    apagadas = 0
    try:
        for pasta in raiz.iterdir():
            if not pasta.is_dir() or pasta.stat().st_mtime > limite:
                continue
            job = db.query(models.UploadJob).filter(models.UploadJob.id == pasta.name).first()
            if job is not None and job.status in ("pendente", "processando"):
                continue
            shutil.rmtree(str(pasta), ignore_errors=True)
            apagadas += 1
    finally:
        db.close()
    if apagadas:
        logger.info("Limpeza: %s área(s) temporária(s) removida(s)", apagadas)
    return apagadas


@celery_app.task(
    name="tasks.extrair_conteudo", bind=True,
    autoretry_for=(OSError,), retry_backoff=True, retry_kwargs={"max_retries": 3},
    soft_time_limit=600, time_limit=660,
)
def extrair_conteudo(self, arquivo_id: int) -> str | None:
    """Extrai e indexa o texto de um arquivo (FASES 30 e 31).

    Idempotente: rodar de novo sobrescreve a linha de conteúdo do arquivo, não
    cria outra. Só erro de E/S (storage momentaneamente fora) é repetido; um
    PDF corrompido falharia igual na próxima tentativa, então vira
    `status=erro` na primeira.
    """
    from indoc.search import service as busca

    db = SessionLocal()
    try:
        conteudo = busca.processar_arquivo(db, arquivo_id)
        return conteudo.status if conteudo else None
    finally:
        db.close()


@celery_app.task(name="tasks.reindexar_conteudo")
def reindexar_conteudo(limite: int = 10_000) -> int:
    """Reenvia ao índice o texto já extraído (FASE 29). Não reextrai nada."""
    from indoc.core.time import utcnow
    from indoc.documents.models import Documento, DocumentoArquivo
    from indoc.search import backends
    from indoc.search.models import ConteudoArquivo

    db = SessionLocal()
    try:
        motor = backends.backend()
        linhas = (
            db.query(ConteudoArquivo, DocumentoArquivo.arquivo_nome, Documento.projeto_id)
            .join(DocumentoArquivo, DocumentoArquivo.id == ConteudoArquivo.arquivo_id)
            .join(Documento, Documento.id == ConteudoArquivo.documento_id)
            .filter(ConteudoArquivo.status.in_(backends.STATUS_COM_TEXTO))
            .order_by(ConteudoArquivo.id).limit(limite).all()
        )
        feitos = 0
        for conteudo, nome, projeto_id in linhas:
            if motor.indexar(conteudo, projeto_id, nome):
                conteudo.indexado_em = utcnow()
                feitos += 1
        db.commit()
        return feitos
    finally:
        db.close()


@celery_app.task(name="tasks.varrer_retencao")
def varrer_retencao() -> int:
    """Cria pendências de retenção vencidas (FASE 39). Nunca elimina nada."""
    from indoc.retention import service as retencao

    db = SessionLocal()
    try:
        return retencao.varrer(db)
    except Exception:
        logger.exception("Falha na varredura de retenção")
        return 0
    finally:
        db.close()


@celery_app.task(name="tasks.entregar_webhook")
def entregar_webhook(entrega_id: int) -> bool:
    """Primeira tentativa de uma entrega (FASE 55). As seguintes vêm do beat."""
    from indoc.integrations import entrega
    from indoc.integrations.models import WebhookEntrega

    db = SessionLocal()
    try:
        e = db.query(WebhookEntrega).filter(WebhookEntrega.id == entrega_id).first()
        return entrega.entregar(db, e) if e else False
    except Exception:
        logger.exception("Falha ao entregar webhook %s", entrega_id)
        return False
    finally:
        db.close()


@celery_app.task(name="tasks.reenviar_webhooks")
def reenviar_webhooks() -> int:
    from indoc.integrations import entrega

    db = SessionLocal()
    try:
        return sum(1 for e in entrega.pendentes_vencidas(db) if entrega.entregar(db, e))
    except Exception:
        logger.exception("Falha na varredura de webhooks")
        return 0
    finally:
        db.close()


@celery_app.task(name="tasks.notificar_integracoes")
def notificar_integracoes(evento: str, payload: dict) -> None:
    """Repassa o evento aos provedores configurados (Teams...) — FASE 56."""
    from indoc.integrations import providers

    providers.distribuir(evento, payload)


@celery_app.task(name="tasks.enviar_email", autoretry_for=(OSError,), retry_backoff=True,
                 retry_kwargs={"max_retries": 3})
def enviar_email(para: str, assunto: str, texto: str) -> bool:
    """Canal de e-mail das notificações (FASE 18) pelo provedor SMTP (FASE 56)."""
    from indoc.integrations.providers import EmailProvider

    return EmailProvider().enviar(para, assunto, texto)


@celery_app.task(name="tasks.varrer_prazos")
def varrer_prazos() -> dict:
    """Varre os prazos em aberto e dispara avisos e escalonamentos (FASE 12).

    Roda periodicamente pelo Celery beat. Até esta fase o sistema sabia dizer
    que um documento estava atrasado quando alguém perguntava; ninguém avisava.

    Nunca levanta: uma varredura que estoura derrubaria o worker e, com ele,
    todos os avisos seguintes. O erro vai para o log e a próxima passagem
    tenta de novo — os contadores em `WorkflowDeadline` garantem que nada é
    avisado duas vezes.
    """
    from indoc.workflow import sla

    db = SessionLocal()
    try:
        return sla.varrer(db, limite=config.SLA_VARREDURA_LIMITE)
    except Exception:
        logger.exception("Falha na varredura de prazos")
        return {"avisos": 0, "escalonamentos": 0, "erro": True}
    finally:
        db.close()


@celery_app.task(name="tasks.gerar_pacote_documental", autoretry_for=())
def gerar_pacote_documental(geracao_id: int) -> None:
    """Monta o ZIP de um pacote documental / databook (FASES 52 e 53).

    Idempotente: geração concluída não é refeita; uma que ficou em
    "processando" (worker morto no meio) é refeita do zero na reentrega. Sem
    retry automático: `gerar` nunca levanta — a falha vira `status=erro` com o
    motivo, que a tela mostra.
    """
    from indoc.engineering import pacotes

    pacotes.gerar_em_sessao_propria(geracao_id)


# ── FASES 71–79: IA (fila `ai`) ──

@celery_app.task(name="tasks.indexar_ia", bind=True, soft_time_limit=600, time_limit=660)
def indexar_ia(self, arquivo_id: int) -> int:
    """Texto extraído → trechos (+ embedding) do RAG (FASE 72). Idempotente.

    Disparada pela extração de texto (`indoc/search/service.py`). Com
    IA_SUGERIR_NO_UPLOAD, gera também as sugestões de metadados (FASE 77).
    """
    from indoc.ai import indexacao
    from indoc.ai import service as ia

    db = SessionLocal()
    try:
        n = indexacao.indexar_arquivo(db, arquivo_id)
        from atmos.plataforma import service as plataforma
        from indoc.flags import service as flags  # FASE 96: IA desligada não chama o modelo
        if n and config.IA_SUGERIR_NO_UPLOAD and flags.ativa(db, "ia") and plataforma.ia_ativa(db):
            doc = db.query(models.DocumentoArquivo.documento_id).filter(
                models.DocumentoArquivo.id == arquivo_id).first()
            if doc:
                ia.sugerir_automatico(db, doc[0])
        return n
    finally:
        db.close()


@celery_app.task(name="tasks.reindexar_ia", soft_time_limit=3600, time_limit=3660)
def reindexar_ia(apenas_pendentes: bool = True, limite: int = 10_000) -> int:
    """Reprocessamento em lote do índice de IA (admin)."""
    from indoc.ai import indexacao

    db = SessionLocal()
    try:
        return indexacao.reindexar(db, apenas_pendentes, limite)
    finally:
        db.close()


# ── FASES 57/58/83: importação, exportação e migração ──

@celery_app.task(name="tasks.executar_importacao", bind=True, autoretry_for=())
def executar_importacao(self, lote_id: int) -> bool:
    """Uma passagem do lote de importação/migração; reenfileira o resto.

    Idempotente: linha concluída não é refeita, e lote que não está na fila
    nem processando é ignorado. Erro transitório (banco, storage) tenta de
    novo com backoff — o lote retoma da próxima linha pendente.
    """
    from indoc.transfer import importacao

    db = SessionLocal()
    try:
        continua = importacao.processar(db, lote_id)
    except filas.TRANSITORIOS as exc:
        if self.request.retries < self.max_retries:
            raise self.retry(exc=exc, countdown=min(600, 2 ** (self.request.retries + 1))) from exc
        raise
    finally:
        db.close()
    if continua:
        executar_importacao.delay(lote_id)
    return continua


@celery_app.task(name="tasks.gerar_exportacao", autoretry_for=())
def gerar_exportacao(lote_id: int) -> None:
    """Monta o ZIP de uma exportação em massa (FASE 58). Idempotente: lote
    concluído não é refeito; a falha vira `status=erro` com o motivo."""
    from indoc.transfer import exportacao

    exportacao.gerar_em_sessao_propria(lote_id)


@celery_app.task(name="tasks.expirar_exportacoes")
def expirar_exportacoes() -> int:
    """Apaga do storage os ZIPs de exportação vencidos (EXPORTACAO_RETENCAO_DIAS)."""
    from indoc.transfer import exportacao

    db = SessionLocal()
    try:
        return exportacao.expirar(db)
    except Exception:
        logger.exception("Falha ao expirar exportações")
        return 0
    finally:
        db.close()


# ── FASE 19: resumo diário de notificações (fila `notification`) ──

@celery_app.task(name="tasks.enviar_resumos_diarios", autoretry_for=())
def enviar_resumos_diarios() -> dict:
    """Uma passada do resumo diário. O beat chama de hora em hora; antes de
    DIGEST_HORA não faz nada, e cada usuário recebe no máximo um por dia
    (`digests_notificacao`, unique por usuário e dia). Nunca levanta."""
    from indoc.collab import digest

    db = SessionLocal()
    try:
        return digest.enviar_resumos(db)
    except Exception:
        logger.exception("Falha no resumo diário de notificações")
        return {}
    finally:
        db.close()
