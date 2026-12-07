"""Configuração central da aplicação.

Único ponto que lê variáveis de ambiente. Importar daqui em vez de chamar
os.getenv() espalhado — evita defaults divergentes entre API e worker
(ex.: UPLOAD_DIR apontando para árvores diferentes).
"""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


# ── Banco ──
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+psycopg2://atmos:atmos@localhost:5432/atmos")

# ── Segurança ──
INSECURE_SECRET_KEYS = {"", "change-me", "troque-em-producao", "troque-em-producao-chave-muito-secreta"}
SECRET_KEY = os.getenv("SECRET_KEY", "change-me")
ALGORITHM = "HS256"

# O access token ficou curto porque agora existe refresh token (FASE 2). Um
# token de 8h era a única credencial e vivia em localStorage; hoje ele dura
# minutos e a sessão longa é o refresh, em cookie HttpOnly.
ACCESS_TOKEN_EXPIRE_MINUTES = _int("ACCESS_TOKEN_EXPIRE_MINUTES", 15)
REFRESH_TOKEN_EXPIRE_DAYS = _int("REFRESH_TOKEN_EXPIRE_DAYS", 14)

CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()]

# ── Cookies de sessão ──
# `Secure` liga por padrão: cookie de sessão não deve trafegar em claro.
# Em dev sobre http://localhost isso impede o navegador de guardar o cookie —
# defina COOKIE_SECURE=false no .env local.
COOKIE_SECURE = _bool("COOKIE_SECURE", True)
COOKIE_SAMESITE = os.getenv("COOKIE_SAMESITE", "lax").strip().lower()
COOKIE_DOMAIN = os.getenv("COOKIE_DOMAIN") or None

# Confiar em X-Forwarded-For para determinar o IP do cliente. Só ligue se a API
# estiver atrás de um proxy que reescreve esse header — caso contrário qualquer
# cliente forja o IP que vai para a auditoria e para o bloqueio de login.
TRUST_PROXY_HEADERS = _bool("TRUST_PROXY_HEADERS", False)

COOKIE_ACCESS = "indoc_access"
COOKIE_REFRESH = "indoc_refresh"
COOKIE_CSRF = "indoc_csrf"
HEADER_CSRF = "X-CSRF-Token"

# ── Proteção contra força bruta no login ──
# Após LOGIN_MAX_FALHAS erros, bloqueia por LOGIN_BLOQUEIO_BASE_SEGUNDOS e
# dobra a cada novo bloqueio, até o teto.
LOGIN_MAX_FALHAS = _int("LOGIN_MAX_FALHAS", 5)
LOGIN_BLOQUEIO_BASE_SEGUNDOS = _int("LOGIN_BLOQUEIO_BASE_SEGUNDOS", 60)
LOGIN_BLOQUEIO_MAX_SEGUNDOS = _int("LOGIN_BLOQUEIO_MAX_SEGUNDOS", 3600)
LOGIN_JANELA_FALHAS_MINUTOS = _int("LOGIN_JANELA_FALHAS_MINUTOS", 15)

# ── FASE 12: varredura de prazos ──
# De quanto em quanto tempo o worker varre os prazos em aberto. 15 minutos é
# um meio-termo: um SLA se mede em horas, então avisar com 15 minutos de folga
# é preciso o bastante, e a varredura não fica batendo no banco à toa.
# Zero desliga o agendamento — a task continua chamável à mão.
SLA_VARREDURA_MINUTOS = _int("SLA_VARREDURA_MINUTOS", 15)
SLA_VARREDURA_LIMITE = _int("SLA_VARREDURA_LIMITE", 500)

# ── Firebase (provider de identidade — FASE 2) ──
# Só prova QUEM é o usuário. Papel, grupos e ACL continuam no MySQL, e a
# criação/bloqueio de usuários é do Indoc (não exige service account).
FIREBASE_ENABLED = _bool("FIREBASE_ENABLED", False)
FIREBASE_PROJECT_ID = os.getenv("FIREBASE_PROJECT_ID", "")
FIREBASE_JWKS_URL = os.getenv(
    "FIREBASE_JWKS_URL",
    "https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com",
)
# Usuário do Firebase sem correspondente no Indoc: criar na hora (com o perfil
# padrão) ou recusar o login. Recusar é o default — numa instalação corporativa
# quem entra é quem foi cadastrado.
FIREBASE_AUTO_PROVISIONAR = _bool("FIREBASE_AUTO_PROVISIONAR", False)

# ── Codificação documental (FASE 6) ──
# Valor do placeholder {empresa} nos templates de código.
CODIGO_EMPRESA = os.getenv("CODIGO_EMPRESA", "A1")

# ── Armazenamento ──
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "./uploads")).resolve()
MAX_UPLOAD_BYTES = _int("MAX_UPLOAD_MB", 100) * 1024 * 1024
# FASE 59: onde o acervo mora. "local" usa UPLOAD_DIR; "s3" fala com qualquer
# armazenamento compatível (AWS, MinIO…) e exige boto3. UPLOAD_DIR continua
# necessário nos dois casos: é a área temporária de upload e de cache.
STORAGE_PROVIDER = os.getenv("STORAGE_PROVIDER", "local").strip().lower()
STORAGE_S3_BUCKET = os.getenv("STORAGE_S3_BUCKET", "")
STORAGE_S3_PREFIXO = os.getenv("STORAGE_S3_PREFIXO", "")
# Vazio = AWS. Para MinIO: http://minio:9000
STORAGE_S3_ENDPOINT = os.getenv("STORAGE_S3_ENDPOINT") or None
STORAGE_S3_REGIAO = os.getenv("STORAGE_S3_REGIAO") or None

# ── FASE 63: cache seletivo (só leitura global, ver indoc/core/cache.py) ──
# "memoria" (por processo), "redis" (compartilhado) ou "nenhum".
CACHE_BACKEND = os.getenv("CACHE_BACKEND", "memoria").strip().lower()
CACHE_TTL_SEGUNDOS = _int("CACHE_TTL_SEGUNDOS", 60)

# ── FASE 60: antivírus ──
# "nenhum" (padrão), "clamav" (clamd por TCP) ou "eicar" (só a assinatura de
# teste — para homologar o pipeline sem instalar o ClamAV).
ANTIVIRUS_PROVIDER = os.getenv("ANTIVIRUS_PROVIDER", "nenhum").strip().lower()
CLAMAV_HOST = os.getenv("CLAMAV_HOST", "localhost")
CLAMAV_PORTA = _int("CLAMAV_PORTA", 3310)
CLAMAV_TIMEOUT = float(os.getenv("CLAMAV_TIMEOUT", "60"))
# Scanner fora do ar: bloquear o arquivo até nova verificação (padrão) ou
# liberar. Liberar transforma uma queda do clamd em porta aberta.
ANTIVIRUS_FALHA_BLOQUEIA = _bool("ANTIVIRUS_FALHA_BLOQUEIA", True)

# ── Fila ──
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
# FASE 61: política das tarefas assíncronas (ver indoc/jobs/filas.py).
TAREFA_LIMITE_SEGUNDOS = _int("TAREFA_LIMITE_SEGUNDOS", 900)
TAREFA_MAX_TENTATIVAS = _int("TAREFA_MAX_TENTATIVAS", 5)
WORKER_MAX_TAREFAS_POR_PROCESSO = _int("WORKER_MAX_TAREFAS_POR_PROCESSO", 200)
# Área temporária de upload que falhou fica guardada para reprocessamento;
# depois disto a limpeza periódica apaga. 0 desliga a limpeza.
TMP_RETENCAO_HORAS = _int("TMP_RETENCAO_HORAS", 72)

# ── FASES 28–31: busca, extração de texto e OCR ──
# Extrair texto na chegada do arquivo. Desligar não apaga o que já foi
# extraído; `POST /busca/reprocessar` refaz quando religar.
EXTRACAO_TEXTO = _bool("EXTRACAO_TEXTO", True)
# "tesseract" ou "nenhum". Sem o binário instalado o provedor se declara
# indisponível e o arquivo fica marcado `ocr_indisponivel`, não perdido.
OCR_PROVIDER = os.getenv("OCR_PROVIDER", "tesseract").strip().lower()
TESSERACT_CMD = os.getenv("TESSERACT_CMD") or None
OCR_IDIOMAS = os.getenv("OCR_IDIOMAS", "por+eng")
# "banco" consulta o texto guardado no próprio MySQL; "opensearch" usa um
# cluster externo como índice (derivado — o MySQL continua a fonte).
SEARCH_BACKEND = os.getenv("SEARCH_BACKEND", "banco").strip().lower()
OPENSEARCH_URL = os.getenv("OPENSEARCH_URL", "http://localhost:9200").rstrip("/")
OPENSEARCH_INDICE = os.getenv("OPENSEARCH_INDICE", "indoc-conteudo")
OPENSEARCH_USUARIO = os.getenv("OPENSEARCH_USUARIO") or None
OPENSEARCH_SENHA = os.getenv("OPENSEARCH_SENHA") or None

# ── FASES 32–34: visualização ──
# Comando externo DWG→DXF com {entrada} e {saida}. Vazio = sem prévia de DWG.
# Ver a nota de licença em indoc/viewer/providers.py.
DWG_CONVERSOR_CMD = os.getenv("DWG_CONVERSOR_CMD", "").strip()

# ── FASE 36: assinatura ──
# Reconfirmar a senha para assinar. Desligar só faz sentido com SSO que já
# reautentica na borda.
ASSINATURA_EXIGE_SENHA = _bool("ASSINATURA_EXIGE_SENHA", True)

# ── FASE 37: controle de cópia ──
# Liga: todo download de PDF/imagem sai carimbado "CÓPIA NÃO CONTROLADA".
# Desligado (padrão), a marca é opcional, pedida por quem baixa.
MARCA_DAGUA_PADRAO = _bool("MARCA_DAGUA_PADRAO", False)

# ── FASE 39: retenção ──
# Intervalo da varredura que cria pendências (nunca elimina). 0 desliga.
RETENCAO_VARREDURA_HORAS = _int("RETENCAO_VARREDURA_HORAS", 24)

# ── Atmos Live: senhas por link (convite, esqueci, redefinição) ──
# Validade do convite de primeiro acesso e do link de redefinição.
CONVITE_VALIDADE_DIAS = _int("CONVITE_VALIDADE_DIAS", 7)
SENHA_REDEFINICAO_MINUTOS = _int("SENHA_REDEFINICAO_MINUTOS", 60)
# "Esqueci minha senha": no máximo N pedidos por conta por hora.
SENHA_PEDIDOS_POR_HORA = _int("SENHA_PEDIDOS_POR_HORA", 3)

# ── FASES 55/56: webhooks e integrações ──
# Endereço público do Indoc, para links em e-mail e integrações.
APP_URL = os.getenv("APP_URL", "").rstrip("/")
# Por padrão webhook só vai para endereço público (proteção contra SSRF).
WEBHOOK_PERMITIR_REDE_INTERNA = _bool("WEBHOOK_PERMITIR_REDE_INTERNA", False)
WEBHOOK_REENVIO_SEGUNDOS = _int("WEBHOOK_REENVIO_SEGUNDOS", 60)
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORTA = _int("SMTP_PORTA", 587)
SMTP_TLS = _bool("SMTP_TLS", True)
SMTP_USUARIO = os.getenv("SMTP_USUARIO") or None
SMTP_SENHA = os.getenv("SMTP_SENHA") or None
SMTP_REMETENTE = os.getenv("SMTP_REMETENTE", "")
TEAMS_WEBHOOK_URL = os.getenv("TEAMS_WEBHOOK_URL", "")

# ── Admin inicial ──
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@indoc.local")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD")

# ── Comportamento ──
# Executa create_all no startup. O default é `false`: o schema pertence ao
# Alembic (`alembic upgrade head`). Ligar isso faz o banco divergir das
# migrations silenciosamente. Os testes ligam explicitamente no conftest.
AUTO_CREATE_TABLES = _bool("AUTO_CREATE_TABLES", False)
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
# "text" (legível) ou "json" (uma linha por evento, para agregadores).
LOG_FORMAT = os.getenv("LOG_FORMAT", "text").strip().lower()

# ── FASE 62: observabilidade ──
# Token que o Prometheus envia em `Authorization: Bearer`. Vazio = /metrics
# aberto (rede interna). As métricas não têm dado de negócio sensível, mas
# revelam volume e rotas.
METRICAS_TOKEN = os.getenv("METRICAS_TOKEN", "")
# /ready falha (503) sem broker quando a fila é obrigatória — uploads não
# andam sem ela. Desligue só em instalação que não usa worker.
READY_EXIGE_FILA = _bool("READY_EXIGE_FILA", True)
# Integrações opcionais: só ativam com a variável preenchida E o pacote
# instalado (sentry-sdk / opentelemetry-instrumentation-fastapi).
SENTRY_DSN = os.getenv("SENTRY_DSN", "")
SENTRY_AMBIENTE = os.getenv("SENTRY_AMBIENTE", "producao")
OTEL_EXPORTER_OTLP_ENDPOINT = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "")

# ── FASES 71–79: IA ──
# Ver docs/ia.md. Sem provedor configurado a IA se declara indisponível (503)
# e nada mais muda. `local` é determinístico e offline (extrativo).
IA_PROVIDER = os.getenv("IA_PROVIDER", "nenhum").strip().lower()   # nenhum|anthropic|openai|local
IA_MODELO = os.getenv("IA_MODELO", "").strip()     # vazio: claude-sonnet-5-5 no anthropic
IA_ANTHROPIC_API_KEY = os.getenv("IA_ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_API_KEY", "")
IA_ANTHROPIC_URL = os.getenv("IA_ANTHROPIC_URL", "https://api.anthropic.com")
# output_config.effort (low|medium|high|xhigh|max). `low` basta para perguntas
# e classificação; vazio deixa o padrão do modelo. O raciocínio consome
# IA_MAX_TOKENS_RESPOSTA — esforço alto pede teto maior.
IA_ANTHROPIC_ESFORCO = os.getenv("IA_ANTHROPIC_ESFORCO", "low").strip().lower()
IA_ANTHROPIC_FALLBACK = _bool("IA_ANTHROPIC_FALLBACK", True)
IA_OPENAI_API_KEY = os.getenv("IA_OPENAI_API_KEY", "")
IA_OPENAI_URL = os.getenv("IA_OPENAI_URL", "https://api.openai.com/v1")
IA_EMBEDDING_PROVIDER = os.getenv("IA_EMBEDDING_PROVIDER", "nenhum").strip().lower()
IA_EMBEDDING_MODELO = os.getenv("IA_EMBEDDING_MODELO", "").strip()
IA_EMBEDDING_URL = os.getenv("IA_EMBEDDING_URL", "").strip()
IA_TIMEOUT_SEGUNDOS = _int("IA_TIMEOUT_SEGUNDOS", 60)
IA_MAX_TOKENS_RESPOSTA = _int("IA_MAX_TOKENS_RESPOSTA", 4000)
IA_MAX_PERGUNTA_CARACTERES = _int("IA_MAX_PERGUNTA_CARACTERES", 2000)
# Operações de IA (pergunta, resumo, comparação, indicadores, sugestão) por
# usuário e por hora, contadas na auditoria. 0 = sem limite.
IA_LIMITE_POR_HORA = _int("IA_LIMITE_POR_HORA", 60)
IA_RAG_INDEXAR = _bool("IA_RAG_INDEXAR", True)
IA_RAG_TAMANHO_TRECHO = _int("IA_RAG_TAMANHO_TRECHO", 1200)
IA_RAG_SOBREPOSICAO = _int("IA_RAG_SOBREPOSICAO", 150)
IA_RAG_TRECHOS = _int("IA_RAG_TRECHOS", 8)
IA_RAG_MAX_CANDIDATOS = _int("IA_RAG_MAX_CANDIDATOS", 3000)
IA_MAX_CONTEXTO_CARACTERES = _int("IA_MAX_CONTEXTO_CARACTERES", 24000)
# Documentação do sistema como fonte do assistente ("como faço X?"): pasta
# com os .md do site (docs-site). Vazio = a do repositório. No Docker, monte
# a pasta e aponte aqui. Inexistente = o assistente só usa o acervo.
IA_DOCS_DIR = os.getenv("IA_DOCS_DIR", "").strip()
IA_DOCS_TRECHOS = _int("IA_DOCS_TRECHOS", 3)
# Guardar o texto integral da pergunta na auditoria. Desligado, fica o hash
# SHA-256 e o tamanho — dá para provar o que foi perguntado sem guardá-lo.
IA_AUDITAR_TEXTO = _bool("IA_AUDITAR_TEXTO", False)
# Gerar sugestões de metadados/classificação logo após a indexação.
IA_SUGERIR_NO_UPLOAD = _bool("IA_SUGERIR_NO_UPLOAD", False)
# Campos que a regra pode gravar sozinha (só se vazios): disciplina,tipo_documental.
IA_AUTOAPLICAR_CAMPOS = [c.strip() for c in os.getenv("IA_AUTOAPLICAR_CAMPOS", "").split(",")
                         if c.strip()]
try:
    IA_AUTOAPLICAR_CONFIANCA = float(os.getenv("IA_AUTOAPLICAR_CONFIANCA", "0.9"))
except ValueError:
    IA_AUTOAPLICAR_CONFIANCA = 0.9
# Servidor MCP (/mcp) para sistemas externos, com token próprio.
MCP_HABILITADO = _bool("MCP_HABILITADO", True)
# Chamadas de ferramenta (tools/call) por usuário e por hora. 0 = sem limite.
MCP_LIMITE_POR_HORA = _int("MCP_LIMITE_POR_HORA", 600)

# ── FASES 50–53: engenharia avançada (ver docs/engenharia.md) ──
# Teto do ZIP de um pacote documental/databook. Acima disto a geração falha
# com a mensagem para dividir o pacote — um ZIP de dezenas de GB não é baixável
# por navegador e prenderia o worker da fila `report`.
PACOTE_LIMITE_MB = _int("PACOTE_LIMITE_MB", 4096)
# FASE 34 / ADR 0010: STEP→malha por conversor externo, como o DWG. Comando com
# {entrada} e {saida}; STEP_CONVERSOR_SAIDA diz o formato que ele grava
# (stl | obj | glb). Vazio = sem prévia de STEP.
STEP_CONVERSOR_CMD = os.getenv("STEP_CONVERSOR_CMD", "").strip()
STEP_CONVERSOR_SAIDA = os.getenv("STEP_CONVERSOR_SAIDA", "stl").strip().lower()

# ── FASES 57/58/83: importação, exportação e migração (docs/importacao-exportacao.md) ──
# Tamanho do arquivo enviado e do conteúdo descompactado do ZIP (zip bomb).
IMPORTACAO_MAX_MB = _int("IMPORTACAO_MAX_MB", 2048)
IMPORTACAO_MAX_LINHAS = _int("IMPORTACAO_MAX_LINHAS", 20000)
# Documentos criados por passagem do worker; o resto é reenfileirado — um lote
# grande não prende um processo da fila `upload` por horas.
IMPORTACAO_UNIDADES_POR_TAREFA = _int("IMPORTACAO_UNIDADES_POR_TAREFA", 200)
EXPORTACAO_LIMITE_MB = _int("EXPORTACAO_LIMITE_MB", 4096)
EXPORTACAO_MAX_DOCUMENTOS = _int("EXPORTACAO_MAX_DOCUMENTOS", 5000)
# ZIP pronto fica disponível por N dias; depois a varredura o apaga. 0 = nunca.
EXPORTACAO_RETENCAO_DIAS = _int("EXPORTACAO_RETENCAO_DIAS", 7)

# ── FASE 19: resumo diário de notificações por e-mail (indoc/collab/digest.py) ──
# A tarefa roda de hora em hora e envia a partir desta hora local (0–23).
# Negativo desliga o agendamento; a task continua chamável à mão.
DIGEST_HORA = _int("DIGEST_HORA", 7)
DIGEST_FUSO = os.getenv("DIGEST_FUSO", "America/Sao_Paulo").strip()
DIGEST_MAX_ITENS = _int("DIGEST_MAX_ITENS", 50)

# Paginação
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100


def secret_key_is_insecure() -> bool:
    return SECRET_KEY.strip() in INSECURE_SECRET_KEYS


def setup_logging() -> None:
    """Configura o logging raiz. Idempotente.

    Import tardio: `indoc.core.logging` não depende de `config`, mas manter a
    importação dentro da função deixa `config` livre de qualquer acoplamento
    com o pacote da aplicação.
    """
    from indoc.core.logging import setup_logging as _setup

    _setup(level=LOG_LEVEL, formato=LOG_FORMAT)


# ── Atmos: plataforma ──
# Chave pública (PEM, Ed25519) que valida o token de licença. Vazio = modo
# livre: o administrador escolhe o plano. Aceita "\n" literal para
# caber numa linha de .env.
ATMOS_LICENCA_CHAVE_PUBLICA = os.getenv("ATMOS_LICENCA_CHAVE_PUBLICA", "").replace("\\n", "\n").strip()
# Plano na primeira subida em modo livre: essencial | profissional | completo | premium.
ATMOS_PLANO_INICIAL = os.getenv("ATMOS_PLANO_INICIAL", "premium").strip().lower()
ATMOS_ORGANIZACAO_NOME = os.getenv("ATMOS_ORGANIZACAO_NOME", "Minha organização")
ATMOS_SEGMENTO = os.getenv("ATMOS_SEGMENTO", "empresa").strip().lower()

# ── Atmos: Pessoas ──
# Com quantos dias de antecedência um documento da pessoa (ASO, NR, CNH…)
# entra nos alertas de vencimento.
PESSOAS_ALERTA_VENCIMENTO_DIAS = _int("PESSOAS_ALERTA_VENCIMENTO_DIAS", 30)

# ── Atmos: Atendimento ──
# Canal de produção: WhatsApp Cloud API / Instagram (Meta).
META_ACCESS_TOKEN = os.getenv("META_ACCESS_TOKEN", "")
META_PHONE_NUMBER_ID = os.getenv("META_PHONE_NUMBER_ID", "")
META_VERIFY_TOKEN = os.getenv("META_VERIFY_TOKEN", "")
META_APP_SECRET = os.getenv("META_APP_SECRET", "")
META_GRAPH_URL = os.getenv("META_GRAPH_URL", "https://graph.facebook.com/v19.0").rstrip("/")
# Canal de testes: Evolution API (WhatsApp não oficial). Usado quando não há Meta.
EVOLUTION_API_URL = os.getenv("EVOLUTION_API_URL", "").rstrip("/")
EVOLUTION_API_KEY = os.getenv("EVOLUTION_API_KEY", "")
EVOLUTION_INSTANCE = os.getenv("EVOLUTION_INSTANCE", "atmos")
# Segredo compartilhado do webhook da Evolution (header `apikey`). Vazio = aceita.
EVOLUTION_WEBHOOK_TOKEN = os.getenv("EVOLUTION_WEBHOOK_TOKEN", "")
# Chave do chat do site (header X-Api-Key). Vazio = chat público desligado.
ATENDIMENTO_CHAVE_PUBLICA = os.getenv("ATENDIMENTO_CHAVE_PUBLICA", "")
# Minutos sem resposta da IA/atendente até escalar para humano; e até a
# janela de avaliação fechar.
ATENDIMENTO_INATIVIDADE_MINUTOS = _int("ATENDIMENTO_INATIVIDADE_MINUTOS", 10)
ATENDIMENTO_AVALIACAO_MINUTOS = _int("ATENDIMENTO_AVALIACAO_MINUTOS", 30)
ATENDIMENTO_HISTORICO_MENSAGENS = _int("ATENDIMENTO_HISTORICO_MENSAGENS", 10)

# ── Atmos: Comercial ──
# Dados abertos do CNPJ: compartilhamento público da Receita (WebDAV). O token
# é o do link público (não é segredo); muda quando a Receita troca o link.
RECEITA_WEBDAV_URL = os.getenv("RECEITA_WEBDAV_URL", "https://arquivos.receitafederal.gov.br/public.php/webdav").rstrip("/")
RECEITA_WEBDAV_TOKEN = os.getenv("RECEITA_WEBDAV_TOKEN", "YggdBLfdninEJX9")
# Pasta onde ficam os ZIPs baixados/enviados para importar.
RECEITA_PASTA = Path(os.getenv("RECEITA_PASTA", str(UPLOAD_DIR / "receita"))).resolve()
# Geocodificação (endereço → mapa): "nominatim" (OpenStreetMap) ou "nenhum".
# O Nominatim público pede no máximo 1 requisição por segundo e um User-Agent
# identificável; para volume, aponte para um servidor próprio.
GEOCODIFICADOR = os.getenv("GEOCODIFICADOR", "nominatim").strip().lower()
NOMINATIM_URL = os.getenv("NOMINATIM_URL", "https://nominatim.openstreetmap.org").rstrip("/")
GEO_USER_AGENT = os.getenv("GEO_USER_AGENT", "AtmosLive/1.0 (instalacao local)")
GEO_INTERVALO_SEGUNDOS = float(os.getenv("GEO_INTERVALO_SEGUNDOS", "1.1"))
# Distância por rua (OSRM) para a rota. Vazio = linha reta (haversine × fator).
OSRM_URL = os.getenv("OSRM_URL", "").rstrip("/")
# Linha reta subestima a rua; o fator aproxima a distância real na cidade.
FATOR_DISTANCIA_URBANA = float(os.getenv("FATOR_DISTANCIA_URBANA", "1.3"))
