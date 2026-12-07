# Atmos Live

Uma plataforma, três módulos, um login e um painel. O cliente liga os módulos
que precisa:

| Módulo | Origem | O que faz | Cobra por |
|---|---|---|---|
| **Documentos** | [Thoth](https://github.com/VinciMaxmilian/thoth) | Gestão e versionamento de documentos (GED/EDMS completo) | usuários ativos |
| **Pessoas** | [Irenio](https://github.com/VinciMaxmilian/igr) | Cadastro, documentação e dados de pessoas (funcionários, membros, alunos, associados) | pessoas cadastradas |
| **Atendimento** | [Automa](https://github.com/VinciMaxmilian/automa) | Atendimento automatizado (WhatsApp, Instagram, chat do site) com IA e transferência para humano | conversas no mês |

Planos cumulativos — cada um contém o anterior:

| Plano | Libera |
|---|---|
| **Essencial** | Pessoas (Irenio) |
| **Profissional** | + Documentos (Thoth), com a pasta de cada pessoa e a busca única |
| **Completo** | + Atendimento (Automa), por atendentes humanos, ligado ao cadastro |
| **Premium** | + IA em tudo: assistente e consulta do Documentos, atendimento automático, resumos e perguntas sobre o cadastro de pessoas |

Preços (mensalidade por plano + excedente por módulo) são configuráveis; os
valores ainda estão a definir.

Estado: **backend e interface prontos** (o visual é o tema novo do Thoth).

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
frontend/                Vite + React — base no frontend do Thoth (devel, tema macOS)
  src/lib/plataforma.js  plano, módulos, IA, rótulos e permissões no lado da interface
  src/pages/pessoas/     telas do Pessoas;  src/pages/atendimento/  telas do Atendimento
docker-compose.yml       Postgres, Redis, API, worker, beat, interface (+ Evolution no profile dev)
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

**Fora do plano** (módulo ou IA) o servidor responde `402`
(`codigo: modulo_nao_contratado`) em todas as rotas, inclusive webhooks, e a
interface esconde o menu e explica a tela. O núcleo continua respondendo.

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

**Quem decide os documentos é a empresa.** Nenhum tipo nasce obrigatório. As
pessoas são separadas por vínculo (CLT, Estagiário, Consultor PJ, Terceirizado,
Aprendiz, Temporário — editáveis) e a empresa marca o que cada vínculo
entrega; pode ainda exigir por unidade e, na ficha, exigir a mais ou
dispensar alguém. A própria pessoa, com login, vê em **Meus documentos** o que
falta e envia; o envio fica em análise até o RH aprovar ou recusar (com
motivo), e os dois lados são notificados. Só documento aprovado conta.

Também: documentos com validade (ASO, NR, CNH…) e renovação, foto e anexos, vínculos familiares com
reverso automático, conclusão de curso gerando certificado com vencimento,
importação CSV/XLSX com prévia, exportação CSV, e "dar acesso" (cria o login
da pessoa no núcleo).

## Atendimento: do Automa para o núcleo

Mesmo fluxo do Automa (nota de avaliação → reembolso → silêncio quando há
humano → figurinha → pedido de humano/palavrão → IA), agora:

- No plano **Completo** (sem IA) toda conversa nova vai para a fila dos
  atendentes, com aviso ao cliente; a IA entra no **Premium**.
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

Ligam sozinhas quando os módulos envolvidos estão no plano (a que usa IA, só no Premium):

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

## Login dos colaboradores

Um login só para a plataforma inteira; o que cada um vê depende do plano e dos perfis.

- **Dar acesso** (ficha da pessoa → *Acesso ao sistema*, só administrador): o padrão é
  **convite** — o sistema cria o usuário e gera um link de uso único (7 dias) para a pessoa
  criar a própria senha. O admin não escolhe nem conhece a senha. Ainda dá para definir uma
  senha inicial, se preferir.
- **Em lote** (*Colaboradores → Dar acesso em lote*): convite para todas as pessoas ativas de um
  vínculo e/ou filial que tenham e-mail e ainda não tenham login. Mostra antes quem recebe; o
  usuário é o começo do e-mail. Depois de importar uma planilha, é o caminho para dar login a todos.
- **Esqueci minha senha** (tela de login): link por e-mail, válido por 60 minutos. A resposta é
  sempre a mesma, exista a conta ou não, e há limite de pedidos por hora.
- **Redefinir pelo admin** (*Administração → Usuários* ou a ficha da pessoa): gera um link novo.
- **Trocar senha** (menu da conta): pede a senha atual e encerra as sessões em outros aparelhos.

Os links valem uma vez; gerar um novo invalida os anteriores; só o hash fica no banco. Definir a
senha pelo link encerra todas as sessões da conta. Mínimo de 8 caracteres, diferente do usuário
e do e-mail.

**E-mail:** os links saem por e-mail quando `SMTP_HOST`, `SMTP_REMETENTE` e `APP_URL` (endereço
público do sistema) estão configurados. Sem isso, o admin recebe o link na tela para entregar
(WhatsApp, em mãos) e o "Esqueci minha senha" orienta a pedir ao administrador.
Validades: `CONVITE_VALIDADE_DIAS` (7), `SENHA_REDEFINICAO_MINUTOS` (60), `SENHA_PEDIDOS_POR_HORA` (3).

## Licença e cobrança

Instalação local = o cliente controla o banco. Por isso, com
`ATMOS_LICENCA_CHAVE_PUBLICA` configurada, plano e limites vêm de um token
assinado pelo fornecedor (JWT Ed25519):

```bash
python scripts/licenca.py chaves --saida ./chaves
```

```bash
python scripts/licenca.py emitir --chave ./chaves/privada.pem --org "Cliente X" --plano profissional --limite usuarios=20 --limite pessoas=300 --dias 365
```

O token é instalado em **Administração → Plano e organização → Licença**. Sem
chave pública a instalação fica em **modo livre** (o admin escolhe o plano). `GET /plataforma/uso` mede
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

A interface sobe em `http://localhost:5173` e a API em `http://localhost:8000`
(documentação em `/docs`); o backend aplica as migrations e cria o admin. WhatsApp de teste via QR code:

```bash
docker compose --profile dev up -d evolution
```

## Desenvolvimento

Interface (proxy de `/api` para `localhost:8000`):

```bash
cd frontend && npm install && npm run dev
```

```bash
cd frontend && npm test
```

Backend:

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

- Preço de cada plano e do excedente por módulo (a tabela existe; valores zerados).
- Nome da plataforma, dos planos e do módulo Pessoas.
- A análise de foto por IA do Automa (detecção de fraude) não foi portada: o
  provedor de IA do núcleo ainda não recebe imagem.
- O Machio fica fora deste plano.
