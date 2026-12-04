# Atmos

Uma plataforma, três módulos, um login e um painel. O cliente liga os módulos
que precisa:

| Módulo | Origem | O que faz | Cobra por |
|---|---|---|---|
| **Documentos** | [Thoth](https://github.com/VinciMaxmilian/thoth) | Gestão e versionamento de documentos (GED/EDMS completo) | usuários ativos |
| **Pessoas** | [Irenio](https://github.com/VinciMaxmilian/igr) | Cadastro, documentação e dados de pessoas (funcionários, membros, alunos, associados) | pessoas cadastradas |
| **Atendimento** | [Automa](https://github.com/VinciMaxmilian/automa) | Atendimento automatizado (WhatsApp, Instagram, chat do site) com IA e transferência para humano | conversas no mês |

Planos: **Essencial** (1 módulo), **Combo** (2) e **Completo** (3, com as
integrações entre módulos liberadas). O plano é consequência dos módulos
ligados. Preços e descontos são configuráveis (proposta, a definir).

Estado: **backend pronto**; a interface (Vite) vem depois.

## Arquitetura

```
backend/                 Python 3.12 · FastAPI · SQLAlchemy 2 · Alembic · Celery/Redis
  main.py                a API única (núcleo + 3 módulos)
  indoc/                 núcleo herdado do Thoth: login (access + refresh em cookie HttpOnly,
                         CSRF, bloqueio de força bruta), usuários, perfis/ACL, auditoria,
                         notificações, storage (disco/S3), IA, observabilidade…
                         e o módulo Documentos (hierarquia, revisões, workflow, OCR, busca…)
  atmos/plataforma/      organização, módulos, planos, licença, uso medido, fatura, rótulos
  atmos/pessoas/         módulo Pessoas (Irenio generalizado)
  atmos/atendimento/     módulo Atendimento (Automa)
  atmos/integracoes/     painel único, busca única, pasta da pessoa, alertas de vencimento
  migrations/            Alembic (PostgreSQL)
  scripts/licenca.py     emissão de licenças (lado do fornecedor)
docker-compose.yml       Postgres, Redis, API, worker, beat (+ Evolution no profile dev)
```

**Banco local do cliente.** Cada instalação é de um cliente e roda com o
PostgreSQL dele (no `docker-compose`, volume `db_data`). Não há multi-tenant.

**Um login, um painel.** Todos os módulos usam os usuários, sessões e perfis do
núcleo. O Documentos mantém a ACL hierárquica do Thoth (ambiente → área →
projeto → documento). Pessoas e Atendimento usam códigos `modulo:acao`
(`pessoas:editar`, `atendimento:responder`…) concedidos pelos **mesmos perfis**
— `GET /plataforma/permissoes` lista os códigos. Perfis prontos:
`gestor_pessoas`, `secretaria_pessoas`, `consulta_pessoas`, `atendente`,
`gestor_atendimento`.

**Módulo desligado** responde `402` (`codigo: modulo_nao_contratado`) em todas
as suas rotas, inclusive webhooks. O núcleo continua respondendo.

## Pessoas: do Irenio para termos neutros

| Irenio | Atmos | Rótulo padrão (empresa / igreja / escola) |
|---|---|---|
| membro, visitante | Pessoa + Categoria | Colaborador / Membro / Aluno |
| congregação, Casa de Paz | Unidade (hierárquica, com responsável) | Filial / Congregação / Unidade |
| ministério | Grupo | Departamento / Ministério / Série |
| reunião + presença | Encontro + Presença (+ visitantes) | Reunião / Culto / Aula |
| discipulador | Responsável da pessoa | Gestor / Líder / Professor |
| ofertas, financeiro | Lançamentos | Lançamento / Oferta / Mensalidade |
| escolas | Cursos, turmas, matrículas | Treinamento / Escola / Curso |
| materiais | Materiais e entregas (serve para EPI) | |

Os rótulos vêm do segmento da organização e podem ser sobrescritos por
cliente (`PUT /plataforma/rotulos`). Campos que só fazem sentido num segmento
(data de batismo…) vão em `campos_extras` (JSON).

O **escopo de líder** do Irenio continua: quem não tem `pessoas:ler` mas é
responsável por uma unidade (e as de baixo) ou grupo vê só esse recorte e faz
a chamada dos encontros dele.

Também: documentos da pessoa com validade (ASO, NR, CNH…), tipos obrigatórios
por categoria e pendências, renovação, foto e anexos, vínculos familiares com
reverso automático, conclusão de curso gerando certificado com vencimento,
importação CSV/XLSX com prévia, exportação CSV, e "dar acesso" (cria o login
da pessoa no núcleo).

## Atendimento: do Automa para o núcleo

Mesmo fluxo do Automa (nota de avaliação → reembolso → silêncio quando há
humano → figurinha → pedido de humano/palavrão → IA), agora:

- **IA do núcleo** (`IA_PROVIDER`: Anthropic, OpenAI-compatível — inclusive LM
  Studio/Ollama —, ou nenhuma). As ações da IA (`[[TRANSFERIR:id]]`,
  `[[ENCERRAR]]`, `[[PEDIDO:tipo]] descrição`) são marcadores no texto, então
  funcionam em qualquer modelo, sem *tool calling*.
- **Base de conhecimento** própria (texto, TXT, PDF) com BM25 + embedding opcional.
- Canais: WhatsApp Cloud API e Instagram (Meta, com verificação de assinatura),
  Evolution API para testes, chat do site (`X-Api-Key`), e "testar" pelo painel.
- Notificações na central do núcleo; equipes com membros (usuários do núcleo);
  varredura de inatividade e de janela de avaliação no beat.

## Integrações entre módulos

Ligadas no plano Completo (ou por licença/override):

- **Pasta da pessoa no Documentos** — `POST /pessoas/{id}/pasta` cria um
  projeto no ambiente "Pessoas"; os arquivos entram pelo upload normal do
  Documentos (versionamento, OCR, antivírus, busca) e o documento da ficha
  aponta para eles. O ambiente nasce negado aos perfis genéricos e cada pasta
  é liberada aos perfis de RH: o resto da empresa não vê ASO e contrato.
- **Alerta de documento vencendo** ligado à pessoa — uma notificação agrupada
  por destinatário (gestores de documentos, responsável direto, a própria
  pessoa), sem repetir antes de 7 dias.
- **Busca única** — `GET /busca-unica?q=` traz pessoas (com os documentos
  delas), documentos e conversas, cada parte filtrada pela permissão.
- **Atendimento usa o Documentos** — o assistente lê o acervo com a ACL de um
  usuário de serviço (`atendimento.assistente`), que nasce sem acesso: só o
  que o administrador liberar chega ao prompt.
- **Atendimento consulta o cadastro** — identifica a pessoa pelo telefone, usa
  a ficha (sem CPF/RG/endereço) e registra pedidos que aparecem na ficha.

`GET /painel` monta o painel único com um cartão por módulo ativo e os alertas.

## Licença e cobrança

Instalação local = o cliente controla o banco. Por isso, com
`ATMOS_LICENCA_CHAVE_PUBLICA` configurada, módulos e limites vêm de um token
assinado pelo fornecedor (JWT Ed25519):

```bash
python scripts/licenca.py chaves --saida ./chaves
```

```bash
python scripts/licenca.py emitir --chave ./chaves/privada.pem --org "Cliente X" --modulos documentos,pessoas --limite usuarios=20 --limite pessoas=300 --dias 365
```

O token é instalado em `PUT /plataforma/licenca`. Sem chave pública a instalação
fica em **modo livre** (o admin liga os módulos). `GET /plataforma/uso` mede
usuários, armazenamento, pessoas e conversas do mês; `GET /plataforma/fatura`
estima o valor com os preços e o desconto do plano.

## Como rodar (Docker)

```bash
cp .env.example .env
```

Preencha `POSTGRES_PASSWORD`, `SECRET_KEY` e `ADMIN_PASSWORD` no `.env` e suba:

```bash
docker compose up -d --build
```

A API sobe em `http://localhost:8000` (documentação em `/docs`), aplica as
migrations e cria o admin. WhatsApp de teste via QR code:

```bash
docker compose --profile dev up -d evolution
```

## Desenvolvimento

```bash
cd backend && pip install -r requirements-dev.txt
```

```bash
pytest -n auto
```

Os testes usam SQLite por padrão. Para rodar num PostgreSQL de verdade (o banco
é apagado a cada teste):

```bash
TEST_DATABASE_URL=postgresql+psycopg2://atmos:atmos@localhost:5432/atmos_teste pytest tests/test_atmos_*.py
```

## Em aberto

- Preço de cada módulo e do combo (a tabela existe; valores zerados).
- Nome da plataforma e do módulo Pessoas.
- Se o plano Combo também libera as integrações entre os dois módulos dele (hoje
  só o Completo libera, como no plano; a licença ou `integracoes_liberadas`
  sobrescrevem).
- A análise de foto por IA do Automa (detecção de fraude) não foi portada: o
  provedor de IA do núcleo ainda não recebe imagem.
- O Machio fica fora deste plano.
