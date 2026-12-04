import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

import config
import models
from auth import hash_password
from database import SessionLocal, engine
from indoc.ai.router import router as ia_router
from indoc.antivirus.router import router as antivirus_router
from indoc.audit.router import router as auditoria_router
from indoc.bi.router import router as bi_router
from indoc.coding.router import router as codificacao_router
from indoc.collab.router import router as colaboracao_router
from indoc.configversions.router import router as versoes_config_router
from indoc.copies.router import router as copias_router
from indoc.core.api import configurar as configurar_api
from indoc.core.middleware import RequestIdMiddleware
from indoc.core.observabilidade import iniciar_otel, iniciar_sentry
from indoc.core.saude import router as saude_router
from indoc.distribution.router import router as distribuicao_router
from indoc.documents.lixeira_router import router as lixeira_router
from indoc.documents.router import router as documentos_extra_router
from indoc.engineering.router import router as engenharia_router
from indoc.flags.deps import exige_flag
from indoc.flags.router import router as flags_router
from indoc.forms.router import router as formularios_router
from indoc.inbox.router import router as tarefas_router
from indoc.integrations.router import router as integracoes_router
from indoc.jobs.router import router as filas_router
from indoc.ld.router import router as ld_router
from indoc.mcp.router import router as mcp_router
from indoc.metrics.router import router as dashboards_router
from indoc.permissions.router import router as permissoes_router
from indoc.permissions.seed import atribuir_perfil_padrao, garantir_perfis
from indoc.planning.router import router as planejamento_router
from indoc.portal.router import router as portal_router
from indoc.processes.router import router as processos_router
from indoc.projtemplates.router import router as templates_projeto_router
from indoc.reports.router import router as relatorios_router
from indoc.retention.router import router as retencao_router
from indoc.search.router import router as busca_router
from indoc.signature.router import router as assinatura_router
from indoc.taxonomy.router import router as taxonomias_router
from indoc.taxonomy.service import garantir_taxonomias
from indoc.transfer.router import router as transferencia_router
from indoc.transmittal.router import router as grd_router
from indoc.viewer.router import router as visualizador_router
from routers import auth, documentos, hierarquia, usuarios, workflow

config.setup_logging()
logger = logging.getLogger("indoc")

config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def seed_admin() -> None:
    """Cria o usuário admin inicial a partir de variáveis de ambiente."""
    db = SessionLocal()
    try:
        if db.query(models.User).first():
            return
        if not config.ADMIN_PASSWORD:
            logger.warning(
                "Nenhum usuário existe e ADMIN_PASSWORD não definido. "
                "Defina ADMIN_PASSWORD no .env para criar o admin inicial."
            )
            return
        admin = models.User(
            username=config.ADMIN_USERNAME,
            email=config.ADMIN_EMAIL,
            hashed_password=hash_password(config.ADMIN_PASSWORD),
            role="dev",
        )
        db.add(admin)
        db.commit()
        db.refresh(admin)
        atribuir_perfil_padrao(db, admin)
        logger.info("Usuário admin inicial criado: %s", config.ADMIN_USERNAME)
    finally:
        db.close()


def _semear_perfis() -> None:
    """Garante perfis e taxonomias semente. Idempotente — as migrations 0003 e
    0006 já os criam num banco migrado; isto cobre o banco criado por
    `create_all` e qualquer item novo introduzido depois."""
    db = SessionLocal()
    try:
        garantir_perfis(db)
        garantir_taxonomias(db)
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    if config.AUTO_CREATE_TABLES:
        # Conveniência para dev/testes. Em produção use Alembic
        # (`alembic upgrade head`) e defina AUTO_CREATE_TABLES=false.
        models.Base.metadata.create_all(bind=engine)
    _semear_perfis()
    seed_admin()
    if config.secret_key_is_insecure():
        logger.warning("SECRET_KEY usando valor padrão inseguro. Defina SECRET_KEY no .env.")
    yield


app = FastAPI(title="Indoc API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # Sem expor, o navegador esconde o header em resposta cross-origin e o
    # front não consegue citar o request-id ao reportar um erro.
    expose_headers=["X-Request-ID"],
)

# Registrado por último de propósito: `add_middleware` insere no início da
# pilha, então este fica sendo o mais externo e todo o resto — inclusive o
# CORS — roda com o request-id já definido.
app.add_middleware(RequestIdMiddleware)

# FASE 54: /api/v1, OpenAPI com `servers` e erros padronizados. Depois do
# request-id para ficar ainda mais externo: todo o resto já vê o caminho sem
# o prefixo de versão.
configurar_api(app)

# Atenção: os arquivos NÃO são servidos como estáticos públicos.
# O download passa por GET /documentos/arquivos/{id}/download, que exige token.

app.include_router(auth.router)
app.include_router(hierarquia.router)
# Antes de `documentos.router`: rotas literais como /documentos/campos-sistemicos
# precisam ser avaliadas antes de /documentos/{doc_id}, senão o path paramétrico
# captura a string e devolve 422.
app.include_router(documentos_extra_router)
app.include_router(lixeira_router)
app.include_router(documentos.router)
app.include_router(workflow.router)
app.include_router(usuarios.router)
app.include_router(permissoes_router)
app.include_router(auditoria_router)
app.include_router(taxonomias_router)
app.include_router(codificacao_router)
app.include_router(tarefas_router)
app.include_router(colaboracao_router)
app.include_router(ld_router)
app.include_router(grd_router)
# FASE 96: portal desligável. /portal/me continua respondendo — a interface o
# consulta para todo usuário para saber se ele é externo.
app.include_router(portal_router,
                   dependencies=[Depends(exige_flag("portal", exceto=("/portal/me",)))])
app.include_router(relatorios_router)
app.include_router(dashboards_router)
app.include_router(planejamento_router)
app.include_router(distribuicao_router)
app.include_router(busca_router)
app.include_router(visualizador_router)
app.include_router(assinatura_router, dependencies=[Depends(exige_flag("assinatura"))])  # FASE 96
app.include_router(copias_router)
app.include_router(retencao_router)
app.include_router(bi_router)
app.include_router(formularios_router)
app.include_router(processos_router)
app.include_router(integracoes_router)
app.include_router(antivirus_router)
app.include_router(filas_router)
app.include_router(saude_router)
app.include_router(engenharia_router)   # FASES 50–53
app.include_router(ia_router, dependencies=[Depends(exige_flag("ia"))])  # FASES 71–79 (+ flag, FASE 96)
app.include_router(mcp_router)          # P6: MCP para sistemas externos
app.include_router(transferencia_router)  # FASES 57/58/83: importação, exportação, migração
app.include_router(flags_router)        # FASE 96: feature flags
app.include_router(versoes_config_router)  # FASE 82: versionamento de configuração
app.include_router(templates_projeto_router)  # FASE 81: templates de projeto

# FASE 62: Sentry e OpenTelemetry, se configurados.
iniciar_sentry("api")
iniciar_otel(app)


@app.get("/")
def root():
    return {"status": "Indoc online"}
