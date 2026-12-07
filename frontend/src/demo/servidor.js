/*
 * API simulada do modo demonstração. Responde em memória às mesmas rotas do
 * backend, com os dados de `dados.js`. As alterações valem até recarregar a
 * página (ou até "Restaurar dados de exemplo" no menu da conta).
 */
import { agora, criarBanco, dias } from './dados'

const CHAVE = 'atmos.demo.v1'
let db = carregar()

function carregar() {
  try {
    const salvo = sessionStorage.getItem(CHAVE)
    if (salvo) return JSON.parse(salvo)
  } catch { /* sem storage */ }
  return criarBanco()
}
function salvar() { try { sessionStorage.setItem(CHAVE, JSON.stringify(db)) } catch { /* ok */ } }
export function restaurarDemo() { db = criarBanco(); salvar() }

// ── planos ─────────────────────────────────────────────────────────────
const MODULOS = [
  ['pessoas', 'Pessoas', 'Irenio', 'Cadastro, documentação e dados de pessoas.'],
  ['documentos', 'Documentos', 'Thoth', 'Gestão e versionamento de documentos.'],
  ['atendimento', 'Atendimento', 'Automa', 'Atendimento ao cliente por WhatsApp, Instagram e site.'],
  ['comercial', 'Comercial', 'Atmos Live', 'Prospecção por CNAE, mapa, rotas, custos e comissões.'],
]
const PLANOS = [
  ['essencial', 'Essencial', 1, ['pessoas'], false, 'Cadastro, documentação e dados de pessoas.'],
  ['profissional', 'Profissional', 2, ['pessoas', 'documentos'], false, 'Pessoas + gestão e versionamento de documentos, com a pasta de cada pessoa.'],
  ['completo', 'Completo', 3, ['pessoas', 'documentos', 'atendimento'], false, 'Pessoas + Documentos + atendimento ao cliente por atendentes.'],
  ['comercial', 'Comercial', 1, ['comercial'], false, 'Para representantes: empresas da região por CNAE, mapa, rotas, custos, vendas e comissões.'],
  ['premium', 'Premium', 5, ['pessoas', 'documentos', 'atendimento', 'comercial'], true, 'Tudo, com IA: os quatro módulos e a IA em cada um deles.'],
].map(([chave, nome, nivel, modulos, ia, descricao]) => ({ chave, nome, nivel, modulos, ia, descricao }))
const plano = () => PLANOS.find(p => p.chave === db.plano)
const ativo = m => plano().modulos.includes(m)
const INTEGRACOES = [
  ['pasta_pessoa', 'Pasta da pessoa no Documentos', 'Cada pessoa tem uma pasta no Documentos.', ['documentos', 'pessoas'], false],
  ['busca_unica', 'Busca única', 'Procurar uma pessoa traz também os documentos dela.', ['documentos', 'pessoas'], false],
  ['atendimento_documentos', 'Atendimento usa os documentos', 'O assistente responde com os documentos.', ['atendimento', 'documentos'], true],
  ['atendimento_pessoas', 'Atendimento consulta o cadastro', 'Identifica a pessoa pelo telefone.', ['atendimento', 'pessoas'], false],
].map(([chave, nome, descricao, exige, exige_ia]) => {
  return { chave, nome, descricao, exige, exige_ia }
})
function integracoes() {
  return INTEGRACOES.map(i => {
    const faltam = i.exige.filter(m => !ativo(m))
    const semIa = i.exige_ia && !plano().ia
    return { ...i, modulos_faltando: faltam, ativa: !faltam.length && !semIa,
      motivo: !faltam.length && !semIa ? null : faltam.length ? 'módulos fora do plano' : 'exige o plano com IA' }
  })
}
const PRESET = {
  pessoa: ['Colaborador', 'Colaboradores'], unidade: ['Filial', 'Filiais'], grupo: ['Departamento', 'Departamentos'],
  encontro: ['Reunião', 'Reuniões'], categoria: ['Vínculo', 'Vínculos'], curso: ['Treinamento', 'Treinamentos'],
  turma: ['Turma', 'Turmas'], contribuicao: ['Lançamento', 'Lançamentos'], comunicado: ['Comunicado', 'Comunicados'],
  responsavel: ['Gestor', 'Gestores'], conversa: ['Conversa', 'Conversas'], equipe: ['Equipe', 'Equipes'],
}
function rotulos() {
  const r = {}
  for (const [k, [s, p]] of Object.entries(PRESET)) r[k] = { singular: s, plural: p }
  return { ...r, ...db.rotulos }
}

// ── auxiliares ─────────────────────────────────────────────────────────
class Erro extends Error { constructor(status, detail) { super(detail); this.status = status; this.detail = detail } }
const proximo = lista => Math.max(0, ...lista.map(x => x.id)) + 1
const porId = (lista, id, nome = 'Registro') => { const x = lista.find(i => i.id === Number(id)); if (!x) throw new Erro(404, `${nome} não encontrado`); return x }
const nome = id => db.pessoas.find(p => p.id === id)?.nome || null
const hojeIso = () => new Date().toISOString().slice(0, 10)
const diffDias = d => Math.round((new Date(`${d}T00:00:00`) - new Date(`${hojeIso()}T00:00:00`)) / 86400000)

function situacaoDoc(d) {
  if (d.substituido_por_id) return ['substituido', null]
  if (d.status === 'pendente') return ['em_analise', null]
  if (d.status === 'recusado') return ['recusado', null]
  if (!d.valido_ate) return ['sem_validade', null]
  const n = diffDias(d.valido_ate)
  return [n < 0 ? 'vencido' : n <= 30 ? 'vencendo' : 'valido', n]
}
const docOut = d => { const [situacao, dias_para_vencer] = situacaoDoc(d); return { ...d, situacao, dias_para_vencer } }

function resumoPessoa(p) {
  return { ...p, categoria_nome: db.categorias.find(c => c.id === p.categoria_id)?.nome || null,
    unidade_nome: db.unidades.find(u => u.id === p.unidade_id)?.nome || null, tem_foto: false }
}
function requisitos(p) {
  return db.tipos.filter(t => t.ativo && t.obrigatorio && (!t.categorias?.length || t.categorias.includes(p.categoria_id))
    && (!t.unidades?.length || t.unidades.includes(p.unidade_id)))
    .map(t => ({ tipo_id: t.id, tipo: t.nome, origem: 'regra', dispensado: false, descricao: t.descricao, validade_meses: t.validade_meses, permite_envio: t.permite_envio }))
}
function pendencias(p) {
  const docs = db.documentos.filter(d => d.pessoa_id === p.id && !d.substituido_por_id)
  const saida = []
  for (const r of requisitos(p)) {
    const doTipo = docs.filter(d => d.tipo_id === r.tipo_id)
    const aprovados = doTipo.filter(d => d.status === 'aprovado')
    if (aprovados.some(d => !d.valido_ate || diffDias(d.valido_ate) >= 0)) continue
    const motivo = doTipo.some(d => d.status === 'pendente') ? 'em_analise' : aprovados.length ? 'vencido'
      : doTipo.some(d => d.status === 'recusado') ? 'recusado' : 'ausente'
    saida.push({ tipo_id: r.tipo_id, tipo: r.tipo, motivo, descricao: r.descricao, permite_envio: true })
  }
  return saida
}
function vencimentos(diasLimite = 30) {
  return db.documentos.filter(d => d.status === 'aprovado' && !d.substituido_por_id && d.valido_ate && diffDias(d.valido_ate) <= diasLimite)
    .map(d => ({ ...docOut(d), pessoa_nome: nome(d.pessoa_id) })).sort((a, b) => a.valido_ate.localeCompare(b.valido_ate))
}
function fichaPessoa(p) {
  const r = resumoPessoa(p)
  const grupos = db.grupos.filter(g => (g.id === 2 && p.unidade_id === 2) || (g.id === 1 && p.id <= 2) || (g.id === 4 && [5, 7].includes(p.id)))
  const pres = db.encontros.flatMap(e => (e.presencas[p.id] ? [{ encontro_id: e.id, titulo: e.titulo, data: e.data, status: e.presencas[p.id] }] : []))
  const presentes = pres.filter(x => x.status === 'presente').length
  return {
    ...r, responsavel_nome: nome(p.responsavel_id),
    grupos: grupos.map(g => ({ grupo_id: g.id, grupo_nome: g.nome, funcao: g.responsavel_id === p.id ? 'Responsável' : null, desde: null, ativo: true })),
    funcoes: p.id === 5 ? [{ id: 1, funcao: 'Brigadista', desde: null, ativo: true, observacao: null }] : [],
    marcos: [{ id: 1, marco: 'Admissão', data: p.data_ingresso, observacao: null }],
    vinculos: p.id === 1 ? [{ id: 1, relacionada_id: 4, relacionada_nome: 'Diego Ramos', tipo: 'conjuge', observacao: null }] : [],
    documentos: db.documentos.filter(d => d.pessoa_id === p.id).map(docOut).reverse(),
    pendencias: pendencias(p), requisitos: requisitos(p),
    acompanhados: db.pessoas.filter(x => x.responsavel_id === p.id).map(x => ({ id: x.id, nome: x.nome })),
    presencas: { total: pres.length, presente: presentes, ausente: pres.filter(x => x.status === 'ausente').length, justificado: 0,
      taxa: pres.length ? Math.round(1000 * presentes / pres.length) / 10 : 0, recentes: pres },
    matriculas: db.matriculas.filter(m => m.pessoa_id === p.id).map(m => ({ id: m.id, turma_id: m.turma_id, turma_nome: db.turmas.find(t => t.id === m.turma_id)?.nome, curso_id: 1, situacao: m.situacao, concluido_em: null })),
    entregas: db.entregas.filter(e => e.pessoa_id === p.id).map(e => ({ ...e, material_nome: db.materiais.find(m => m.id === e.material_id)?.nome })),
  }
}

// ── comercial ──────────────────────────────────────────────────────────
const hav = (a, b) => {
  const r = x => x * Math.PI / 180
  const h = Math.sin(r(b[0] - a[0]) / 2) ** 2 + Math.cos(r(a[0])) * Math.cos(r(b[0])) * Math.sin(r(b[1] - a[1]) / 2) ** 2
  return 2 * 6371 * Math.asin(Math.sqrt(h)) * 1.3
}
function montarRota(rota, clientes) {
  const origem = [rota.origem_lat, rota.origem_lon]
  const livres = [...clientes]
  const ordem = []
  let atual = origem
  while (livres.length) {
    livres.sort((a, b) => hav(atual, [a.lat, a.lon]) - hav(atual, [b.lat, b.lon]))
    const c = livres.shift()
    ordem.push({ cliente: c, km: hav(atual, [c.lat, c.lon]) })
    atual = [c.lat, c.lon]
  }
  let total = ordem.reduce((s, x) => s + x.km, 0)
  if (rota.voltar_origem) total += hav(atual, origem)
  rota.distancia_km = Math.round(total * 100) / 100
  rota.paradas = ordem.map((x, i) => ({ id: rota.id * 100 + i + 1, ordem: i + 1, cliente_id: x.cliente.id, status: 'pendente',
    observacao: null, visitado_em: null, distancia_anterior_km: Math.round(x.km * 100) / 100 }))
}
/* Exemplo pronto: uma rota de hoje (com duas visitas feitas) e uma de ontem.
   Semeada na primeira resposta, porque montarRota depende de constantes
   definidas abaixo do carregamento do banco. */
function semearRotas() {
  if (db.rotas_semeadas) return
  db.rotas_semeadas = true
  if (db.rotas.length) return
  const rep = db.representantes[0]
  const comLocal = db.clientes.filter(c => c.lat && c.lon)
  const nova = (id, nome, data, lista, status) => {
    const r = { id, representante_id: 1, nome, data, origem_endereco: rep.base_endereco, origem_lat: rep.base_lat, origem_lon: rep.base_lon, voltar_origem: true, status }
    montarRota(r, lista)
    return r
  }
  const hoje = nova(1, 'Centro e Cambuí', hojeIso(), comLocal.slice(0, 5), 'em_andamento')
  hoje.paradas.slice(0, 2).forEach((p, i) => { p.status = 'visitado'; p.visitado_em = agora(90 - i * 40) })
  const ontem = nova(2, 'Barão Geraldo', dias(-1), comLocal.slice(5, 9), 'concluida')
  ontem.paradas.forEach(p => { p.status = 'visitado'; p.visitado_em = agora(1440) })
  db.rotas.push(hoje, ontem)
}

function rotaOut(r) {
  const paradas = r.paradas.map(p => {
    const c = db.clientes.find(x => x.id === p.cliente_id)
    return { ...p, cliente: { id: c.id, nome: c.nome, lat: c.lat, lon: c.lon, endereco: [c.logradouro, c.numero].filter(Boolean).join(' '),
      bairro: c.bairro, telefone: c.telefone, contato_nome: c.contato_nome, status: c.status } }
  })
  const pend = paradas.filter(p => p.status === 'pendente').map(p => `${p.cliente.lat},${p.cliente.lon}`)
  const o = `${r.origem_lat},${r.origem_lon}`
  return { ...r, metodo_distancia: 'linha_reta', paradas,
    link_navegacao: pend.length ? `https://www.google.com/maps/dir/?api=1&travelmode=driving&origin=${o}&destination=${r.voltar_origem ? o : pend.at(-1)}&waypoints=${(r.voltar_origem ? pend : pend.slice(0, -1)).slice(0, 9).join('%7C')}` : null }
}
function relatorio(de, ate) {
  const dentro = d => d >= de && d <= ate
  const linhas = db.representantes.map(r => {
    const vs = db.vendas.filter(v => v.representante_id === r.id && dentro(v.data))
    const ds = db.despesas.filter(d => d.representante_id === r.id && dentro(d.data))
    const valor = vs.reduce((s, v) => s + Number(v.valor), 0)
    const com = vs.reduce((s, v) => s + Number(v.comissao_valor), 0)
    const paga = vs.filter(v => v.comissao_status === 'paga').reduce((s, v) => s + Number(v.comissao_valor), 0)
    const desp = ds.reduce((s, d) => s + Number(d.valor), 0)
    const porTipo = {}
    for (const d of ds) porTipo[d.tipo] = (Number(porTipo[d.tipo] || 0) + Number(d.valor)).toFixed(2)
    const visitas = db.rotas.filter(x => x.representante_id === r.id).flatMap(x => x.paradas).filter(p => p.status === 'visitado').length + (r.id === 1 ? 14 : 6)
    const km = ds.reduce((s, d) => s + (d.km || 0), 0)
    return { representante_id: r.id, nome: r.nome, visitas, conversao_visitas: r.id === 1 ? 64.3 : 50, vendas_qtd: vs.length,
      vendas_valor: valor.toFixed(2), ticket_medio: vs.length ? (valor / vs.length).toFixed(2) : null, comissao: com.toFixed(2),
      comissao_paga: paga.toFixed(2), comissao_pendente: (com - paga).toFixed(2), despesas: desp.toFixed(2), despesas_por_tipo: porTipo,
      km_rodados: km, custo_km_estimado: (km * Number(r.custo_km)).toFixed(2), resultado: (com - desp).toFixed(2), clientes_novos: 3, meta: r.meta_mensal }
  })
  const soma = k => linhas.reduce((s, l) => s + Number(l[k]), 0)
  return { de, ate, representantes: linhas, totais: { visitas: soma('visitas'), vendas_qtd: soma('vendas_qtd'), vendas_valor: soma('vendas_valor').toFixed(2),
    comissao: soma('comissao').toFixed(2), despesas: soma('despesas').toFixed(2), km: soma('km_rodados'), clientes_novos: soma('clientes_novos'),
    resultado: (soma('comissao') - soma('despesas')).toFixed(2) } }
}

// ── tabela de rotas ────────────────────────────────────────────────────
const R = []
// :id, :doc, :pid… são números (assim /pessoas/categorias não cai em /pessoas/:id); :p e :m são texto.
const rota = (metodo, padrao, fn, modulo) => R.push({ metodo, fn, modulo,
  re: new RegExp(`^${padrao.replace(/:(\w+)/g, (_, n) => (['p', 'm'].includes(n) ? `(?<${n}>[^/]+)` : `(?<${n}>\\d+)`))}$`) })
const usuario = { id: 1, username: 'admin', email: 'admin@exemplo.com.br', role: 'admin' }

rota('post', '/auth/login', () => ({ access_token: 'demo', token_type: 'bearer', user: usuario }))
rota('get', '/auth/me', () => usuario)
rota('post', '/auth/(logout|refresh)', () => ({ ok: true }))
rota('get', '/portal/me', () => ({ externo: false }))
rota('get', '/flags', () => ({}))
rota('get', '/notificacoes', () => ({ itens: db.notificacoes, total: db.notificacoes.length, nao_lidas: db.notificacoes.filter(n => n.estado === 'nao_lida').length }))
rota('post', '/notificacoes/marcar-lidas', () => { db.notificacoes.forEach(n => { n.estado = 'lida' }); return { ok: true } })

// plataforma
rota('get', '/plataforma', () => ({
  organizacao: db.organizacao, modo_livre: true,
  modulos: MODULOS.map(([chave, nome, origem, descricao]) => ({ chave, nome, origem, descricao, ativo: ativo(chave) })),
  plano: plano(), recursos: { ia: plano().ia }, integracoes: integracoes(), rotulos: rotulos(),
  usuario: { id: 1, username: 'admin', admin: true, permissoes: [] },
}))
rota('get', '/plataforma/planos', () => PLANOS.map(p => ({ ...p, valor_mensal: db.precos.planos[p.chave], atual: p.chave === db.plano })))
rota('put', '/plataforma/plano', (_, b) => { db.plano = b.plano; return { ...plano(), modulos_ativos: plano().modulos } })
rota('put', '/plataforma/organizacao', (_, b) => Object.assign(db.organizacao, b))
rota('get', '/plataforma/rotulos', () => rotulos())
rota('put', '/plataforma/rotulos', (_, b) => { Object.assign(db.rotulos, b); return rotulos() })
rota('delete', '/plataforma/rotulos', () => { db.rotulos = {}; return rotulos() })
rota('get', '/plataforma/licenca', () => ({ modo_livre: true, licenca: null, erro: null }))
rota('get', '/plataforma/precos', () => db.precos)
rota('put', '/plataforma/precos/planos/:p', ({ p }, b) => { db.precos.planos[p] = String(b.valor_mensal); return b })
rota('put', '/plataforma/precos/modulos/:m', ({ m }, b) => { db.precos.modulos[m] = b; return b })
rota('get', '/plataforma/uso', () => [
  { metrica: 'usuarios', nome: 'Usuários ativos', valor: 6, limite: null }, { metrica: 'armazenamento_mb', nome: 'Armazenamento (MB)', valor: 340, limite: null },
  { metrica: 'pessoas', nome: 'Pessoas cadastradas', valor: db.pessoas.length, limite: null }, { metrica: 'conversas_mes', nome: 'Conversas por mês', valor: db.conversas.length, limite: null },
  { metrica: 'representantes', nome: 'Representantes ativos', valor: db.representantes.length, limite: null }])
rota('get', '/plataforma/fatura', () => {
  const uso = { pessoas: db.pessoas.length, documentos: 6, atendimento: db.conversas.length, comercial: db.representantes.length }
  const nomes = { pessoas: ['Pessoas', 'pessoas cadastradas'], documentos: ['Documentos', 'usuários ativos'], atendimento: ['Atendimento', 'conversas no mês'], comercial: ['Comercial', 'representantes ativos'] }
  const itens = plano().modulos.map(m => { const pr = db.precos.modulos[m]; const exc = Math.max(0, uso[m] - pr.franquia)
    return { modulo: m, nome: nomes[m][0], metrica: nomes[m][1], quantidade: uso[m], franquia: pr.franquia, valor_unidade: pr.valor_unidade, excedente: exc, valor: (exc * Number(pr.valor_unidade)).toFixed(2) } })
  const exc = itens.reduce((s, i) => s + Number(i.valor), 0)
  const mensal = Number(db.precos.planos[db.plano])
  return { competencia: hojeIso().slice(0, 7), plano: db.plano, mensalidade: mensal.toFixed(2), itens, excedentes: exc.toFixed(2), total: (mensal + exc).toFixed(2) }
})
rota('get', '/plataforma/permissoes', () => [])
rota('get', '/usuarios', () => usuariosDemo().map(u => ({ is_active: true, ...u })))
// ── senhas: convite, esqueci, definir, trocar, redefinir e lote ──────────
const expira = horas => new Date(Date.now() + horas * 3600000).toISOString().replace('Z', '')
const linkDemo = (tipo, username) => `/definir-senha?token=demo-${tipo}-${encodeURIComponent(username)}`
const lerTokenDemo = t => { const m = /^demo-(convite|redefinicao)-(.+)$/.exec(t || ''); return m && { tipo: m[1], username: decodeURIComponent(m[2]) } }
rota('get', '/auth/senha/opcoes', () => ({ email_disponivel: true, senha_minima: 8 }))
rota('post', '/auth/senha/esqueci', () => ({ ok: true, mensagem: 'Se houver uma conta com esse usuário ou e-mail, enviamos um link para redefinir a senha. (Na demonstração nenhum e-mail sai de verdade.)' }))
rota('get', '/auth/senha/token', (_, __, q) => { const t = lerTokenDemo(q.token); if (!t) throw new Erro(400, 'Link inválido ou expirado. Peça um novo.'); return { ...t, expira_em: expira(t.tipo === 'convite' ? 168 : 1) } })
rota('post', '/auth/senha/definir', (_, b) => { const t = lerTokenDemo(b.token); if (!t) throw new Erro(400, 'Link inválido ou expirado. Peça um novo.'); if ((b.senha || '').length < 8) throw new Erro(400, 'A senha precisa ter pelo menos 8 caracteres'); return { ok: true, username: t.username } })
rota('post', '/auth/senha/trocar', (_, b) => { if ((b.nova_senha || '').length < 8) throw new Erro(400, 'A senha precisa ter pelo menos 8 caracteres'); return { ok: true, sessoes_encerradas: 1 } })
const usuariosDemo = () => [usuario, { id: 2, username: 'ana', email: 'ana@exemplo.com.br', role: 'user' }, { id: 3, username: 'rafael', email: 'rafael@exemplo.com.br', role: 'user' }, ...(db.usuarios_extra || [])]
rota('post', '/usuarios/:id/redefinir-senha', ({ id }) => { const u = usuariosDemo().find(x => x.id === Number(id)) || { username: `usuario${id}`, email: null }
  return { link: linkDemo('redefinicao', u.username), expira_em: expira(1), enviado: Boolean(u.email), username: u.username, email: u.email } })
function darAcessoDemo(p, username, perfis) {
  db.usuarios_extra = db.usuarios_extra || []
  const id = 100 + db.usuarios_extra.length
  db.usuarios_extra.push({ id, username, email: p.email, role: 'user', is_active: true, perfis })
  p.usuario_id = id
  return id
}
rota('post', '/pessoas/:id/acesso', ({ id }, b) => { const p = porId(db.pessoas, id, 'Pessoa')
  if (p.usuario_id) throw new Erro(409, 'Esta pessoa já tem acesso ao sistema')
  if (!b.username || b.username.length < 3) throw new Erro(400, 'Informe o usuário')
  if (usuariosDemo().some(u => u.username === b.username)) throw new Erro(409, 'Username já existe')
  darAcessoDemo(p, b.username, b.perfis)
  return { pessoa: fichaPessoa(p), username: b.username, convite: b.senha ? null : { link: linkDemo('convite', b.username), expira_em: expira(168), enviado: Boolean(b.email || p.email) } } }, 'pessoas')
rota('post', '/pessoas/acesso/lote', (_, b) => {
  const alvo = b.pessoa_ids?.length ? db.pessoas.filter(p => b.pessoa_ids.includes(p.id))
    : db.pessoas.filter(p => p.situacao === 'ativo' && (!b.categoria_id || p.categoria_id === b.categoria_id) && (!b.unidade_id || p.unidade_id === b.unidade_id))
  if (!alvo.length && !b.categoria_id && !b.unidade_id && !b.pessoa_ids?.length) throw new Erro(400, 'Escolha as pessoas, um vínculo ou uma filial')
  let criados = 0
  const itens = alvo.map(p => {
    const base = { pessoa_id: p.id, nome: p.nome, email: p.email }
    if (p.usuario_id) return { ...base, situacao: 'ja_tem' }
    if (!p.email) return { ...base, situacao: 'sem_email' }
    const username = p.email.split('@')[0]
    if (b.simular) return { ...base, situacao: 'previsto', username }
    darAcessoDemo(p, username, b.perfis); criados++
    return { ...base, situacao: 'criado', username, link: linkDemo('convite', username), enviado: true }
  })
  return { criados, ignorados: itens.filter(i => !['criado', 'previsto'].includes(i.situacao)).length, itens } }, 'pessoas')
rota('get', '/permissoes/perfis', () => ['usuario_padrao', 'consulta_pessoas', 'gestor_pessoas', 'atendente', 'representante'].map((nome, i) => ({ id: i + 1, nome, ativo: true })))

rota('get', '/painel', () => {
  const c = {}
  const alertas = []
  if (ativo('pessoas')) {
    const v = vencimentos()
    const mes = new Date().getMonth() + 1
    c.pessoas = { total: db.pessoas.length, ativos: db.pessoas.filter(p => p.situacao === 'ativo').length, novos_no_mes: 2,
      aniversariantes_mes: db.pessoas.filter(p => Number(p.data_nascimento.slice(5, 7)) === mes).map(p => ({ id: p.id, nome: p.nome, dia: Number(p.data_nascimento.slice(8)) })),
      documentos_vencidos: v.filter(d => d.situacao === 'vencido').length, documentos_vencendo: v.filter(d => d.situacao === 'vencendo').length,
      documentos_em_analise: db.documentos.filter(d => d.status === 'pendente').length }
    if (c.pessoas.documentos_vencidos) alertas.push({ modulo: 'pessoas', tipo: 'documentos_vencidos', texto: `${c.pessoas.documentos_vencidos} documento(s) de pessoas vencido(s)`, link: '/pessoas/vencimentos' })
    if (c.pessoas.documentos_vencendo) alertas.push({ modulo: 'pessoas', tipo: 'documentos_vencendo', texto: `${c.pessoas.documentos_vencendo} documento(s) vencendo em breve`, link: '/pessoas/vencimentos' })
  }
  if (ativo('documentos')) c.documentos = { documentos: db.documentosThoth.length, comigo: 2, notificacoes_nao_lidas: db.notificacoes.filter(n => n.estado === 'nao_lida').length }
  if (ativo('atendimento')) {
    const esc = db.conversas.filter(x => x.status === 'escalada').length
    c.atendimento = { abertas: db.conversas.filter(x => x.status === 'aberta').length, escaladas: esc, pedidos_abertos: db.pedidos.filter(p => p.status === 'aberto').length }
    if (esc) alertas.push({ modulo: 'atendimento', tipo: 'conversas_escaladas', texto: `${esc} conversa(s) esperando atendente`, link: '/atendimento?status=escalada' })
  }
  if (ativo('comercial')) c.comercial = { clientes: db.clientes.filter(x => x.status === 'cliente').length, prospects: db.clientes.filter(x => ['prospect', 'contatado'].includes(x.status)).length,
    rotas_hoje: db.rotas.filter(r => r.data === hojeIso()).length, base_receita: db.estabelecimentos.length }
  return { modulos: plano().modulos, plano: db.plano, ia: plano().ia, cartoes: c, alertas }
})
rota('get', '/busca-unica', (_, __, q) => {
  const t = (q.q || '').toLowerCase()
  return {
    pessoas: ativo('pessoas') ? db.pessoas.filter(p => p.nome.toLowerCase().includes(t)).map(p => ({ ...resumoPessoa(p),
      documentos_pessoais: db.documentos.filter(d => d.pessoa_id === p.id && !d.substituido_por_id).map(docOut), documentos_pasta: [] })) : [],
    documentos: ativo('documentos') ? db.documentosThoth.filter(d => d.nome.toLowerCase().includes(t) || d.codigo.toLowerCase().includes(t)) : [],
    conversas: ativo('atendimento') ? db.conversas.filter(c => (c.nome_contato || '').toLowerCase().includes(t)).map(c => ({ id: c.id, contato: c.contato, nome_contato: c.nome_contato, status: c.status, canal: c.canal, pessoa_id: c.pessoa_id })) : [],
  }
})

// pessoas
rota('get', '/pessoas', (_, __, q) => {
  let l = db.pessoas.filter(p => !p.excluido)
  if (q.busca) { const t = q.busca.toLowerCase(); l = l.filter(p => p.nome.toLowerCase().includes(t) || (p.telefone || '').includes(t) || (p.email || '').includes(t)) }
  if (q.situacao) l = l.filter(p => p.situacao === q.situacao)
  if (q.categoria_id) l = l.filter(p => p.categoria_id === Number(q.categoria_id))
  if (q.unidade_id) l = l.filter(p => p.unidade_id === Number(q.unidade_id))
  const skip = Number(q.skip || 0); const limit = Number(q.limit || 50)
  return { total: l.length, itens: l.slice(skip, skip + limit).map(resumoPessoa) }
}, 'pessoas')
rota('get', '/pessoas/resumo', () => fichaPessoa(db.pessoas[0]) && { total: db.pessoas.length, ativos: db.pessoas.length, por_categoria: {}, novos_no_mes: 2, aniversariantes_mes: [], documentos_vencidos: 0, documentos_vencendo: 0, documentos_em_analise: 1 }, 'pessoas')
rota('get', '/pessoas/vencimentos', (_, __, q) => vencimentos(Number(q.dias || 30)), 'pessoas')
rota('get', '/pessoas/documentos-em-analise', () => db.documentos.filter(d => d.status === 'pendente').map(d => ({ ...docOut(d), pessoa_nome: nome(d.pessoa_id) })), 'pessoas')
rota('get', '/pessoas/eu', () => { const p = db.pessoas[0]; return { pessoa: { id: p.id, nome: p.nome, categoria: 'CLT', unidade: 'Matriz Campinas' }, requisitos: requisitos(p), pendencias: pendencias(p), documentos: db.documentos.filter(d => d.pessoa_id === p.id).map(docOut) } }, 'pessoas')
rota('post', '/pessoas/eu/documentos', () => { const d = { id: proximo(db.documentos), pessoa_id: 1, tipo_id: 5, tipo: 'ASO', status: 'pendente', enviado_pela_pessoa: true, valido_ate: null, criado_em: agora() }; db.documentos.push(d); return docOut(d) }, 'pessoas')
rota('post', '/pessoas', (_, b) => { const p = { ...b, id: proximo(db.pessoas), situacao: b.situacao || 'ativo', criado_em: agora(), atualizado_em: agora(), usuario_id: null }; db.pessoas.push(p); return p }, 'pessoas')
rota('get', '/pessoas/:id', ({ id }) => fichaPessoa(porId(db.pessoas, id, 'Pessoa')), 'pessoas')
rota('put', '/pessoas/:id', ({ id }, b) => Object.assign(porId(db.pessoas, id, 'Pessoa'), b), 'pessoas')
rota('delete', '/pessoas/:id', ({ id }) => { porId(db.pessoas, id).excluido = true; return null }, 'pessoas')
rota('post', '/pessoas/:id/documentos', ({ id }, b) => { const t = db.tipos.find(x => x.id === b.tipo_id); const d = { substituido_por_id: null, status: 'aprovado', ...b, id: proximo(db.documentos), pessoa_id: Number(id), tipo: t?.nome || b.tipo, criado_em: agora() }
  if (b.substitui_id) porId(db.documentos, b.substitui_id).substituido_por_id = d.id
  db.documentos.push(d); return docOut(d) }, 'pessoas')
rota('post', '/pessoas/:id/documentos/:doc/analise', (_, b, __, { doc }) => { const d = porId(db.documentos, doc); d.status = b.aprovar ? 'aprovado' : 'recusado'; d.motivo_recusa = b.aprovar ? null : b.motivo; return docOut(d) }, 'pessoas')
rota('delete', '/pessoas/:id/documentos/:doc', (_, __, ___, { doc }) => { db.documentos = db.documentos.filter(d => d.id !== Number(doc)); return null }, 'pessoas')
rota('post', '/pessoas/:id/ia/resumo', ({ id }) => {
  if (!plano().ia) throw new Erro(402, 'Inteligência artificial não faz parte do plano desta instalação')
  const f = fichaPessoa(porId(db.pessoas, id))
  return { resposta: `**${f.nome}** — ${f.cargo}, vínculo ${f.categoria_nome}${f.unidade_nome ? ` na ${f.unidade_nome}` : ''}.\n\n` +
    (f.pendencias.length ? `- Pendências: ${f.pendencias.map(x => `${x.tipo} (${x.motivo.replace('_', ' ')})`).join(', ')}.\n` : '- Documentação exigida em dia.\n') +
    `- Presença nos encontros: ${f.presencas.taxa}%.\n- Sugestão: ${f.pendencias.length ? 'cobrar a regularização dos documentos esta semana.' : 'nada urgente.'}`, provedor: 'demonstração', modelo: 'gemini (simulado)' }
}, 'pessoas')
rota('post', '/pessoas/ia/perguntar', (_, b) => {
  if (!plano().ia) throw new Erro(402, 'Inteligência artificial não faz parte do plano desta instalação')
  const v = vencimentos()
  return { resposta: `Sobre "${b.pergunta}":\n\n- ${db.pessoas.length} colaboradores ativos (${db.pessoas.filter(p => p.categoria_id === 1).length} CLT).\n- ${v.length} documento(s) vencidos ou vencendo em 30 dias: ${v.map(d => `${d.tipo} de ${d.pessoa_nome}`).join('; ')}.`, provedor: 'demonstração', modelo: 'gemini (simulado)' }
}, 'pessoas')
for (const [rotaNome, chave] of [['categorias', 'categorias'], ['tipos-documento', 'tipos'], ['cursos', 'cursos'], ['materiais', 'materiais']]) {
  rota('get', `/pessoas/${rotaNome}`, () => db[chave], 'pessoas')
  rota('post', `/pessoas/${rotaNome}`, (_, b) => { const x = { ...b, id: proximo(db[chave]) }; db[chave].push(x); return x }, 'pessoas')
  rota('put', `/pessoas/${rotaNome}/:id`, ({ id }, b) => Object.assign(porId(db[chave], id), b), 'pessoas')
}
rota('get', '/pessoas/categorias/:id/documentos-exigidos', ({ id }) => ({ categoria_id: Number(id), tipo_ids: db.tipos.filter(t => t.obrigatorio && !t.unidades?.length && (!t.categorias?.length || t.categorias.includes(Number(id)))).map(t => t.id) }), 'pessoas')
rota('put', '/pessoas/categorias/:id/documentos-exigidos', ({ id }, b) => {
  const cid = Number(id)
  for (const t of db.tipos.filter(x => !x.unidades?.length)) {
    const cats = new Set(t.obrigatorio ? (t.categorias?.length ? t.categorias : db.categorias.map(c => c.id)) : [])
    if (b.tipo_ids.includes(t.id)) cats.add(cid); else cats.delete(cid)
    t.obrigatorio = cats.size > 0; t.categorias = cats.size ? [...cats] : null
  }
  return { categoria_id: cid, tipo_ids: b.tipo_ids }
}, 'pessoas')
rota('get', '/pessoas/unidades', () => db.unidades.map(u => ({ ...u, responsavel_nome: nome(u.responsavel_id), total_pessoas: db.pessoas.filter(p => p.unidade_id === u.id).length })), 'pessoas')
rota('post', '/pessoas/unidades', (_, b) => { const u = { ...b, id: proximo(db.unidades) }; db.unidades.push(u); return u }, 'pessoas')
rota('put', '/pessoas/unidades/:id', ({ id }, b) => Object.assign(porId(db.unidades, id), b), 'pessoas')
rota('get', '/pessoas/grupos', () => db.grupos.map(g => ({ ...g, responsavel_nome: nome(g.responsavel_id), total_membros: 3 })), 'pessoas')
rota('get', '/pessoas/grupos/:id/membros', ({ id }) => db.pessoas.slice(0, 3).map((p, i) => ({ id: i + 1, grupo_id: Number(id), pessoa_id: p.id, pessoa_nome: p.nome, funcao: null, ativo: true })), 'pessoas')
rota('get', '/pessoas/turmas', () => db.turmas.map(t => ({ ...t, curso_nome: db.cursos.find(c => c.id === t.curso_id)?.nome, total_matriculas: db.matriculas.filter(m => m.turma_id === t.id).length })), 'pessoas')
rota('get', '/pessoas/turmas/:id/matriculas', ({ id }) => db.matriculas.filter(m => m.turma_id === Number(id)).map(m => ({ ...m, pessoa_nome: nome(m.pessoa_id) })), 'pessoas')
rota('put', '/pessoas/matriculas/:id', ({ id }, b) => Object.assign(porId(db.matriculas, id), b, { concluido_em: b.situacao === 'concluido' ? hojeIso() : null }), 'pessoas')
rota('get', '/pessoas/entregas', () => db.entregas.map(e => ({ ...e, material_nome: db.materiais.find(m => m.id === e.material_id)?.nome, pessoa_nome: nome(e.pessoa_id) })), 'pessoas')
rota('post', '/pessoas/entregas', (_, b) => { const e = { ...b, id: proximo(db.entregas), devolvido_em: null }; db.entregas.push(e); return e }, 'pessoas')
rota('post', '/pessoas/entregas/:id/devolucao', ({ id }) => Object.assign(porId(db.entregas, id), { devolvido_em: hojeIso() }), 'pessoas')
const encontroOut = e => ({ ...e, presentes: Object.values(e.presencas).filter(s => s === 'presente').length, ausentes: Object.values(e.presencas).filter(s => s === 'ausente').length, justificados: 0, visitantes: e.visitantes.length })
rota('get', '/pessoas/encontros', () => db.encontros.map(encontroOut), 'pessoas')
rota('post', '/pessoas/encontros', (_, b) => { const e = { ...b, id: proximo(db.encontros), presencas: {}, visitantes: [] }; db.encontros.push(e); return encontroOut(e) }, 'pessoas')
rota('get', '/pessoas/encontros/:id', ({ id }) => { const e = porId(db.encontros, id); return { ...encontroOut(e), presencas: Object.entries(e.presencas).map(([pid, status]) => ({ pessoa_id: Number(pid), pessoa_nome: nome(Number(pid)), status })), lista_visitantes: e.visitantes } }, 'pessoas')
rota('get', '/pessoas/encontros/:id/sugestao-chamada', ({ id }) => { const e = porId(db.encontros, id); return db.pessoas.filter(p => !e.unidade_id || p.unidade_id === e.unidade_id).map(p => ({ pessoa_id: p.id, pessoa_nome: p.nome })) }, 'pessoas')
rota('put', '/pessoas/encontros/:id/chamada', ({ id }, b) => { const e = porId(db.encontros, id); e.presencas = Object.fromEntries(b.presencas.map(p => [p.pessoa_id, p.status])); e.visitantes = b.visitantes.map((v, i) => ({ id: i + 1, ...v, pessoa_id: null })); return { ...encontroOut(e), presencas: [], lista_visitantes: e.visitantes } }, 'pessoas')
rota('get', '/pessoas/lancamentos', () => db.lancamentos.map(l => ({ ...l, pessoa_nome: nome(l.pessoa_id) })), 'pessoas')
rota('get', '/pessoas/lancamentos/resumo', () => { const e = db.lancamentos.filter(l => l.tipo === 'entrada').reduce((s, l) => s + Number(l.valor), 0); const sa = db.lancamentos.filter(l => l.tipo === 'saida').reduce((s, l) => s + Number(l.valor), 0); return { entradas: e.toFixed(2), saidas: sa.toFixed(2), saldo: (e - sa).toFixed(2), por_categoria: [] } }, 'pessoas')
rota('post', '/pessoas/lancamentos', (_, b) => { const l = { ...b, id: proximo(db.lancamentos) }; db.lancamentos.push(l); return l }, 'pessoas')
rota('get', '/pessoas/comunicados', () => db.comunicados, 'pessoas')
rota('post', '/pessoas/comunicados', (_, b) => { const c = { ...b, id: proximo(db.comunicados), criado_em: agora(), publicado_em: b.status === 'publicado' ? agora() : null }; db.comunicados.push(c); return c }, 'pessoas')

// atendimento
const conversaOut = c => ({ ...c, msgs: undefined, motivo_escalada: c.motivo || null, pessoa_nome: nome(c.pessoa_id), ultima_mensagem: c.mensagens.at(-1)?.conteudo, aguardando_avaliacao: false })
rota('get', '/atendimento/resumo', () => ({ abertas: db.conversas.filter(c => c.status === 'aberta').length, escaladas: db.conversas.filter(c => c.status === 'escalada').length,
  resolvidas: db.conversas.filter(c => c.status === 'resolvida').length, hoje: db.conversas.length, ultimos_30_dias: 38, resolvidas_pela_ia_30d: 27,
  taxa_resolucao_ia_30d: plano().ia ? 71.1 : 0, avaliacao_media: 4.6, pedidos_abertos: db.pedidos.filter(p => p.status === 'aberto').length, canal: 'meta', ia: plano().ia }), 'atendimento')
rota('get', '/atendimento/conversas', (_, __, q) => { let l = db.conversas; if (q.status) l = l.filter(c => c.status === q.status); return { total: l.length, itens: l.map(conversaOut) } }, 'atendimento')
rota('get', '/atendimento/conversas/:id', ({ id }) => { const c = porId(db.conversas, id, 'Conversa'); return { ...conversaOut(c), pedidos: db.pedidos.filter(p => p.conversa_id === c.id) } }, 'atendimento')
rota('post', '/atendimento/conversas/:id/responder', ({ id }, b) => { const c = porId(db.conversas, id); const m = { id: Date.now(), papel: 'atendente', conteudo: b.texto, criado_em: agora(), fontes: null }; c.mensagens.push(m); c.status = 'escalada'; c.atualizado_em = agora(); return m }, 'atendimento')
for (const [acao, status] of [['resolver', 'resolvida'], ['escalar', 'escalada'], ['devolver-ia', 'aberta']]) {
  rota('post', `/atendimento/conversas/:id/${acao}`, ({ id }) => { const c = porId(db.conversas, id); c.status = status; return conversaOut(c) }, 'atendimento')
}
rota('put', '/atendimento/conversas/:id/atribuir', ({ id }, b) => conversaOut(Object.assign(porId(db.conversas, id), b, { status: 'escalada' })), 'atendimento')
rota('put', '/atendimento/conversas/:id/pessoa', ({ id }, b) => conversaOut(Object.assign(porId(db.conversas, id), b)), 'atendimento')
rota('get', '/atendimento/equipes', () => db.equipes, 'atendimento')
rota('post', '/atendimento/equipes', (_, b) => { const e = { ...b, id: proximo(db.equipes) }; db.equipes.push(e); return e }, 'atendimento')
rota('get', '/atendimento/pedidos', (_, __, q) => db.pedidos.filter(p => !q.status || p.status === q.status), 'atendimento')
rota('put', '/atendimento/pedidos/:id', ({ id }, b) => Object.assign(porId(db.pedidos, id), b), 'atendimento')
rota('get', '/atendimento/conhecimento', () => { if (!plano().ia) throw new Erro(402, 'Inteligência artificial não faz parte do plano desta instalação'); return db.conhecimento }, 'atendimento')
rota('post', '/atendimento/conhecimento', (_, b) => { const k = { ...b, id: proximo(db.conhecimento), status: 'pronto', trechos: 1, criado_em: agora() }; db.conhecimento.push(k); return k }, 'atendimento')
rota('get', '/atendimento/config', () => ({ nome_assistente: 'Atena', prompt_sistema: 'Você é a assistente da Distribuidora Exemplo…', ia_ativa: true, usar_base_conhecimento: true, usar_documentos: true,
  usar_cadastro_pessoas: true, mensagem_fallback: 'Recebemos sua mensagem! Um atendente irá responder em breve.', mensagem_transferencia: 'Entendi! Estou te transferindo para um atendente humano.',
  mensagem_escalada: 'Sua mensagem foi encaminhada para um atendente.', mensagem_despedida: 'Fico feliz em ajudar!', pedir_avaliacao: true,
  mensagem_avaliacao: 'De 1 a 5, como você avalia o atendimento?', mensagem_agradecimento: 'Obrigado pela sua avaliação!', temperatura: 0.4 }), 'atendimento')
rota('put', '/atendimento/config', (_, b) => b, 'atendimento')
rota('get', '/atendimento/canal', () => ({ modo: 'meta' }), 'atendimento')
rota('post', '/atendimento/testar', (_, b) => ({ conversa_id: 99, respostas: [`(demonstração) Recebi: "${b.texto}". Funcionamos de segunda a sexta, das 8h às 18h.`], acao: 'respondida' }), 'atendimento')

// comercial
rota('get', '/comercial/eu', () => ({ gerir: true, representante: db.representantes[0] }), 'comercial')
rota('get', '/comercial/resumo', () => { const s = {}; for (const c of db.clientes) s[c.status] = (s[c.status] || 0) + 1
  const mes = hojeIso().slice(0, 7); const vs = db.vendas.filter(v => v.data.startsWith(mes))
  return { carteira: s, rotas_hoje: db.rotas.filter(r => r.data === hojeIso()).length, vendas_mes: vs.reduce((t, v) => t + Number(v.valor), 0).toFixed(2),
    comissao_mes: vs.reduce((t, v) => t + Number(v.comissao_valor), 0).toFixed(2), despesas_mes: db.despesas.filter(d => d.data.startsWith(mes)).reduce((t, d) => t + Number(d.valor), 0).toFixed(2), base_receita: db.estabelecimentos.length } }, 'comercial')
rota('get', '/comercial/mapa', () => db.clientes.filter(c => c.lat != null), 'comercial')
rota('get', '/comercial/base', () => ({ total: db.estabelecimentos.length, por_uf: { SP: db.estabelecimentos.length }, cnaes: 1359,
  ultima_importacao: { id: 1, competencia: '2026-11', status: 'concluida', filtros: { ufs: ['SP'] }, lidos: 4753435, gravados: db.estabelecimentos.length, erro: null, iniciado_em: agora(600), concluido_em: agora(598) },
  aviso: 'Dados públicos do CNPJ (Receita Federal). Na demonstração, as empresas são fictícias. Telefone e e-mail podem estar desatualizados; respeite quem pedir para não ser contatado (LGPD).' }), 'comercial')
rota('post', '/comercial/base/importar', () => ({ status: 'enfileirada' }), 'comercial')
rota('get', '/comercial/municipios', (_, __, q) => (q.uf && q.uf !== 'SP' ? [] : [{ codigo: '6291', nome: 'CAMPINAS', uf: 'SP' }, { codigo: '6375', nome: 'HORTOLANDIA', uf: 'SP' }, { codigo: '7145', nome: 'SUMARE', uf: 'SP' }]), 'comercial')
rota('get', '/comercial/cnaes', (_, __, q) => { const t = (q.busca || '').toLowerCase(); return db.cnaes.filter(c => c.descricao.toLowerCase().includes(t) || c.codigo.startsWith(t.replace(/\D/g, '') || 'x')) }, 'comercial')
rota('get', '/comercial/prospeccao', (_, __, q) => {
  let l = db.estabelecimentos.filter(e => e.uf === (q.uf || 'SP').toUpperCase())
  if (q.municipio) l = l.filter(e => e.municipio_codigo === q.municipio)
  if (q.cnaes) { const cs = q.cnaes.split(','); l = l.filter(e => cs.includes(e.cnae)) }
  if (q.bairro) l = l.filter(e => e.bairro.toLowerCase().includes(q.bairro.toLowerCase()))
  if (q.busca) l = l.filter(e => e.nome.toLowerCase().includes(q.busca.toLowerCase()))
  if (q.com_telefone) l = l.filter(e => e.telefone1)
  const carteira = new Set(db.clientes.filter(c => c.representante_id === 1).map(c => c.cnpj))
  if (q.ocultar_carteira) l = l.filter(e => !carteira.has(e.cnpj))
  const skip = Number(q.skip || 0); const limit = Number(q.limit || 50)
  return { total: l.length, itens: l.slice(skip, skip + limit).map(e => ({ ...e, na_carteira: carteira.has(e.cnpj) })) }
}, 'comercial')
rota('post', '/comercial/prospeccao/adicionar', (_, b) => { let n = 0; const ja = new Set(db.clientes.filter(c => c.representante_id === 1).map(c => c.cnpj))
  for (const cnpj of b.cnpjs) { if (ja.has(cnpj)) continue; const e = db.estabelecimentos.find(x => x.cnpj === cnpj); if (!e) continue
    db.clientes.push({ id: proximo(db.clientes), representante_id: 1, cnpj, nome: e.nome, cnae: e.cnae, status: 'prospect', origem: 'receita', logradouro: e.endereco, numero: e.numero, bairro: e.bairro, cidade: 'CAMPINAS', uf: 'SP', cep: e.cep, lat: e.lat, lon: e.lon, telefone: e.telefone1, email: e.email, contato_nome: null, nao_contatar: false, observacoes: null, ultima_visita_em: null }); n++ }
  return { adicionados: n, ja_na_carteira: b.cnpjs.length - n } }, 'comercial')
rota('get', '/comercial/clientes', (_, __, q) => { let l = db.clientes; if (q.status) l = l.filter(c => c.status === q.status); if (q.busca) l = l.filter(c => c.nome.toLowerCase().includes(q.busca.toLowerCase())); return { total: l.length, itens: l } }, 'comercial')
rota('post', '/comercial/clientes', (_, b) => { const c = { ...b, id: proximo(db.clientes), representante_id: 1, origem: 'manual', lat: -22.9 + Math.random() * 0.03, lon: -47.07 + Math.random() * 0.03 }; db.clientes.push(c); return c }, 'comercial')
rota('put', '/comercial/clientes/:id', ({ id }, b) => Object.assign(porId(db.clientes, id, 'Cliente'), b), 'comercial')
rota('post', '/comercial/clientes/geocodificar', () => ({ localizados: 0, nao_localizados: 0, restantes_sem_local: 0 }), 'comercial')
rota('get', '/comercial/rotas', () => db.rotas.map(r => ({ id: r.id, nome: r.nome, data: r.data, status: r.status, distancia_km: r.distancia_km, paradas: r.paradas.length, visitadas: r.paradas.filter(p => p.status === 'visitado').length, representante_id: 1 })), 'comercial')
rota('post', '/comercial/rotas', (_, b) => { const rep = db.representantes[0]
  const r = { id: proximo(db.rotas), representante_id: 1, nome: b.nome, data: b.data, origem_endereco: b.origem_endereco || rep.base_endereco, origem_lat: rep.base_lat, origem_lon: rep.base_lon, voltar_origem: b.voltar_origem, status: 'planejada' }
  montarRota(r, db.clientes.filter(c => b.cliente_ids.includes(c.id))); db.rotas.push(r); return { ...rotaOut(r), sem_localizacao: [] } }, 'comercial')
rota('get', '/comercial/rotas/:id', ({ id }) => rotaOut(porId(db.rotas, id, 'Rota')), 'comercial')
rota('post', '/comercial/rotas/:id/reotimizar', ({ id }) => { const r = porId(db.rotas, id); const est = Object.fromEntries(r.paradas.map(p => [p.cliente_id, p]))
  montarRota(r, r.paradas.map(p => db.clientes.find(c => c.id === p.cliente_id))); r.paradas.forEach(p => Object.assign(p, { status: est[p.cliente_id].status, visitado_em: est[p.cliente_id].visitado_em })); return rotaOut(r) }, 'comercial')
rota('put', '/comercial/rotas/:id/paradas/:pid', ({ id }, b, __, { pid }) => { const r = porId(db.rotas, id); const p = r.paradas.find(x => x.id === Number(pid))
  p.status = b.status; p.visitado_em = ['visitado', 'nao_atendido'].includes(b.status) ? agora() : null
  const c = db.clientes.find(x => x.id === p.cliente_id); if (b.status === 'visitado' && c.status === 'prospect') c.status = 'contatado'
  const est = new Set(r.paradas.map(x => x.status)); r.status = !est.has('pendente') ? 'concluida' : est.size > 1 ? 'em_andamento' : 'planejada'; return rotaOut(r) }, 'comercial')
const vendaOut = v => ({ ...v, cliente_nome: db.clientes.find(c => c.id === v.cliente_id)?.nome || null })
rota('get', '/comercial/vendas', () => db.vendas.map(vendaOut).sort((a, b) => b.data.localeCompare(a.data)), 'comercial')
rota('post', '/comercial/vendas', (_, b) => { const pct = Number(db.representantes[0].percentual_comissao)
  const v = { id: proximo(db.vendas), representante_id: 1, cliente_id: b.cliente_id, data: b.data, valor: Number(b.valor).toFixed(2), descricao: b.descricao, comissao_percentual: pct.toFixed(2), comissao_valor: (Number(b.valor) * pct / 100).toFixed(2), comissao_status: 'pendente' }
  db.vendas.push(v); const c = db.clientes.find(x => x.id === b.cliente_id); if (c) c.status = 'cliente'; return vendaOut(v) }, 'comercial')
rota('put', '/comercial/vendas/:id/comissao', ({ id }, b) => vendaOut(Object.assign(porId(db.vendas, id), { comissao_status: b.paga ? 'paga' : 'pendente' })), 'comercial')
rota('get', '/comercial/despesas', () => [...db.despesas].sort((a, b) => b.data.localeCompare(a.data)), 'comercial')
rota('post', '/comercial/despesas', (_, b) => { const d = { ...b, id: proximo(db.despesas), representante_id: 1, valor: Number(b.valor).toFixed(2) }; db.despesas.push(d); return d }, 'comercial')
rota('delete', '/comercial/despesas/:id', ({ id }) => { db.despesas = db.despesas.filter(d => d.id !== Number(id)); return null }, 'comercial')
rota('get', '/comercial/relatorio', (_, __, q) => relatorio(q.de || dias(-30), q.ate || dias(0)), 'comercial')
rota('get', '/comercial/representantes', () => db.representantes, 'comercial')
rota('post', '/comercial/representantes', (_, b) => { const r = { ...b, id: proximo(db.representantes) }; db.representantes.push(r); return r }, 'comercial')
rota('put', '/comercial/representantes/:id', ({ id }, b) => Object.assign(porId(db.representantes, id), b), 'comercial')
rota('post', '/comercial/ia/sugerir-cnaes', () => { if (!plano().ia) throw new Erro(402, 'Inteligência artificial não faz parte do plano desta instalação')
  return { cnaes: db.cnaes.filter(c => ['4711302', '4712100', '4729699'].includes(c.codigo)).map(c => ({ ...c, motivo: 'Revendem produtos ao consumidor final' })), provedor: 'demonstração', modelo: 'gemini (simulado)' } }, 'comercial')
rota('post', '/comercial/ia/analise', () => { if (!plano().ia) throw new Erro(402, 'Inteligência artificial não faz parte do plano desta instalação')
  return { resposta: '**O que está bom**\n- Karina já fez mais da metade da meta, com ticket médio alto.\n\n**O que preocupa**\n- Comissões pendentes acumulando.\n- Combustível é o maior custo.\n\n**Ações**\n1. Agrupar visitas por bairro (Cambuí e Centro) para reduzir km.\n2. Pagar as comissões pendentes até sexta.\n3. Converter os prospects já contatados em pedido.', provedor: 'demonstração', modelo: 'gemini (simulado)' } }, 'comercial')

// documentos (Thoth) — o mínimo para as telas de consulta abrirem
rota('get', '/documentos', () => ({ total: db.documentosThoth.length, itens: db.documentosThoth }), 'documentos')
rota('get', '/hierarquia/ambientes', () => [{ id: 1, nome: 'Corporativo' }], 'documentos')
rota('get', '/hierarquia/tipos-documento', () => [{ id: 1, nome: 'Procedimento' }], 'documentos')

// ── despacho ───────────────────────────────────────────────────────────
const NOME_MODULO = { pessoas: 'Pessoas', documentos: 'Documentos', atendimento: 'Atendimento', comercial: 'Comercial' }

/* Resposta de rota sem simulação: uma lista vazia em que qualquer campo
   lido (itens, acoes, dados…) também é uma lista vazia. As telas do núcleo
   abrem "sem dados" em vez de quebrar. */
function vazio() {
  return new Proxy([], {
    get(alvo, chave) {
      if (chave in alvo || typeof chave === 'symbol' || chave === 'then' || chave === 'toJSON') return alvo[chave]
      return vazio()
    },
  })
}

export async function responder(config) {
  const metodo = (config.method || 'get').toLowerCase()
  const url = (config.url || '').replace(/^https?:\/\/[^/]+/, '').replace(/^\/api/, '').split('?')[0]
  const query = { ...(config.params || {}) }
  let corpo = config.data
  if (typeof corpo === 'string') { try { corpo = JSON.parse(corpo) } catch { /* form */ } }
  if (corpo instanceof FormData || corpo instanceof URLSearchParams) corpo = Object.fromEntries(corpo.entries())
  await new Promise(r => setTimeout(r, 120))
  semearRotas()
  const achada = R.find(r => r.metodo === metodo && r.re.test(url))
  let status = 200
  let data
  try {
    if (!achada) {
      // Rota sem simulação: lista vazia que também serve onde a tela espera
      // um objeto paginado ({ itens, total }) ou um catálogo ({ acoes }).
      data = metodo === 'get' ? vazio() : { ok: true }
    } else {
      if (achada.modulo && !ativo(achada.modulo)) throw new Erro(402, `Módulo ${NOME_MODULO[achada.modulo]} não faz parte do plano desta instalação`)
      const params = url.match(achada.re).groups || {}
      data = achada.fn(params, corpo || {}, query, params)
      if (metodo === 'post' && achada.fn && data && !url.includes('/auth/')) status = 201
      salvar()
    }
  } catch (e) {
    if (!(e instanceof Erro)) throw e
    status = e.status
    data = { detail: e.detail, codigo: status === 402 ? 'modulo_nao_contratado' : 'erro' }
  }
  if (data === null) status = 204
  const resposta = { data, status, statusText: String(status), headers: {}, config, request: {} }
  if (status >= 400) {
    const erro = new Error(`Request failed with status code ${status}`)
    erro.response = resposta
    erro.config = config
    throw erro
  }
  return resposta
}
