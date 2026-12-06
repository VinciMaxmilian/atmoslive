import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Navbar from './Navbar'
import { atalhosPara, grupoDaRota, itensContaPara, navegacaoPara } from '../data/navegacao'
import { CHAVE_TEMA } from '../theme'

const auth = { user: { username: 'ana', role: 'admin' }, logout: vi.fn(), isAdmin: true }
const portal = { portal: null, externo: false, carregando: false }

const MODULOS = ['pessoas', 'documentos', 'atendimento', 'comercial']
function plataforma(plano = 'premium', { admin = true, permissoes = [], rotulos = {} } = {}) {
  const ativos = { essencial: ['pessoas'], profissional: ['pessoas', 'documentos'], completo: ['pessoas', 'documentos', 'atendimento'],
    comercial: ['comercial'] }[plano] || MODULOS
  return {
    plano: { chave: plano, nome: plano },
    modulos: MODULOS.map(chave => ({ chave, ativo: ativos.includes(chave) })),
    recursos: { ia: plano === 'premium' },
    integracoes: [],
    rotulos,
    organizacao: { nome: 'Org' },
    usuario: { admin, permissoes },
  }
}
const estado = { plat: plataforma() }

vi.mock('../contexts/AuthContext', () => ({ useAuth: () => auth }))
vi.mock('../contexts/PortalContext', () => ({
  usePortal: () => portal,
  PortalProvider: ({ children }) => children,
}))
vi.mock('./SinoNotificacoes', () => ({ default: () => <span>sino</span> }))
vi.mock('../lib/plataforma', async orig => ({ ...(await orig()), usePlataforma: () => estado.plat }))

function montar(rota = '/documentos') {
  return render(<MemoryRouter initialEntries={[rota]}><Navbar /></MemoryRouter>)
}
const rotas = grupos => grupos.flatMap(g => g.itens.map(i => i.para))
const perfil = (plat, extra = {}) => ({ externo: false, isAdmin: true, plat, ...extra })

beforeEach(() => {
  try { localStorage.removeItem('atmos.sidebar.recolhida') } catch { /* ok */ }
  auth.isAdmin = true
  portal.externo = false
  estado.plat = plataforma()
  document.documentElement.dataset.theme = 'light'
  try { localStorage.removeItem(CHAVE_TEMA) } catch { /* ok */ }
})

describe('navegação por plano', () => {
  it('Essencial: só Pessoas e o núcleo, sem Documentos, Atendimento nem IA', () => {
    const grupos = navegacaoPara(perfil(plataforma('essencial')))
    expect(grupos.map(g => g.id)).toEqual(['pessoas', 'trabalho', 'admin'])
    expect(rotas(grupos)).toContain('/pessoas')
    expect(rotas(grupos)).toContain('/notificacoes')
    expect(rotas(grupos)).not.toContain('/documentos')
    expect(rotas(grupos)).not.toContain('/pessoas/assistente')
    expect(rotas(grupos)).not.toContain('/admin/hierarquia')
    expect(rotas(grupos)).toContain('/admin/plataforma')
    expect(atalhosPara(perfil(plataforma('essencial'))).map(a => a.para)).toEqual([])
  })

  it('Profissional: entra o Documentos, ainda sem IA', () => {
    const grupos = navegacaoPara(perfil(plataforma('profissional')))
    expect(grupos.map(g => g.id)).toEqual(['pessoas', 'trabalho', 'documentos', 'admin'])
    expect(rotas(grupos)).not.toContain('/integracao-mcp')
    expect(atalhosPara(perfil(plataforma('profissional'))).map(a => a.para)).toEqual([])
  })

  it('Completo: entra o Atendimento, sem a base de conhecimento (IA)', () => {
    const grupos = navegacaoPara(perfil(plataforma('completo')))
    expect(grupos.map(g => g.id)).toContain('atendimento')
    expect(grupos.map(g => g.id)).not.toContain('comercial')
    expect(rotas(grupos)).toContain('/atendimento')
    expect(rotas(grupos)).not.toContain('/atendimento/conhecimento')
  })

  it('Comercial: só o módulo dos representantes', () => {
    const grupos = navegacaoPara(perfil(plataforma('comercial')))
    expect(grupos.map(g => g.id)).toEqual(['trabalho', 'comercial', 'admin'])
    expect(rotas(grupos)).toEqual(expect.arrayContaining(['/comercial/prospeccao', '/comercial/rotas', '/comercial/base']))
    expect(rotas(grupos)).not.toContain('/pessoas')
    const rep = navegacaoPara(perfil(plataforma('comercial', { admin: false, permissoes: ['comercial:usar'] }), { isAdmin: false }))
    expect(rotas(rep)).toContain('/comercial/rotas')
    expect(rotas(rep)).not.toContain('/comercial/base')
  })

  it('Premium: IA em tudo', () => {
    const grupos = navegacaoPara(perfil(plataforma('premium')))
    expect(rotas(grupos)).toEqual(expect.arrayContaining(['/pessoas/assistente', '/atendimento/conhecimento', '/integracao-mcp']))
    expect(atalhosPara(perfil(plataforma('premium'))).map(a => a.para)).toEqual(['/assistente'])
  })

  it('enquanto a plataforma carrega, só o núcleo aparece', () => {
    const grupos = navegacaoPara(perfil(null))
    expect(rotas(grupos)).toContain('/notificacoes')
    expect(rotas(grupos)).not.toContain('/pessoas')
    expect(rotas(grupos)).not.toContain('/documentos')
  })

  it('itens de módulo respeitam o código de permissão', () => {
    const semPerm = navegacaoPara(perfil(plataforma('premium', { admin: false }), { isAdmin: false }))
    expect(rotas(semPerm)).not.toContain('/atendimento')
    expect(rotas(semPerm)).not.toContain('/pessoas/financeiro')
    const atendente = navegacaoPara(perfil(plataforma('premium', { admin: false, permissoes: ['atendimento:ler'] }), { isAdmin: false }))
    expect(rotas(atendente)).toContain('/atendimento')
    expect(rotas(atendente)).not.toContain('/atendimento/configuracao')
  })

  it('os nomes seguem os rótulos da organização', () => {
    const plat = plataforma('essencial', { rotulos: { pessoa: { singular: 'Membro', plural: 'Membros' } } })
    expect(navegacaoPara(perfil(plat))[0].rotulo).toBe('Membros')
  })

  it('externo vê o portal e não vê telas internas nem administração', () => {
    const grupos = navegacaoPara(perfil(plataforma(), { externo: true }))
    expect(rotas(grupos)).toContain('/portal')
    expect(rotas(grupos)).not.toContain('/ld')
    expect(rotas(grupos)).not.toContain('/pessoas')
    expect(rotas(grupos)).not.toContain('/admin')
  })

  it('Meus documentos só com o módulo Pessoas', () => {
    expect(itensContaPara(perfil(plataforma())).map(i => i.para)).toContain('/meus-documentos')
  })

  it('o grupo ativo é o do item mais específico da rota', () => {
    const grupos = navegacaoPara(perfil(plataforma()))
    expect(grupoDaRota(grupos, '/documentos/42')).toBe('documentos')
    expect(grupoDaRota(grupos, '/admin/workflow/3/editor')).toBe('admin')
    expect(grupoDaRota(grupos, '/pessoas/12')).toBe('pessoas')
    expect(grupoDaRota(grupos, '/pessoas/vencimentos')).toBe('pessoas')
  })
})

describe('Navbar', () => {
  it('marca é Atmos Live e leva ao painel', () => {
    montar()
    expect(screen.getByRole('link', { name: 'Atmos Live — início' })).toHaveAttribute('href', '/painel')
  })

  it('o grupo da rota atual já vem aberto na sidebar', () => {
    montar('/grds')
    const gatilho = screen.getByRole('button', { name: /Documentos/ })
    expect(gatilho).toHaveAttribute('aria-expanded', 'true')
    expect(gatilho.closest('.sidebar-grupo')).toHaveClass('ativo')
    const nav = screen.getByRole('navigation', { name: 'Navegação principal' })
    expect(within(nav).getByRole('link', { name: /Indicadores/ })).toHaveAttribute('href', '/indicadores')
  })

  it('abre e fecha um grupo pelo título', async () => {
    montar('/painel')
    const gatilho = screen.getByRole('button', { name: /Administração/ })
    expect(gatilho).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(gatilho)
    expect(gatilho).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByRole('link', { name: 'Auditoria' })).toHaveAttribute('href', '/admin/auditoria')
    await userEvent.click(gatilho)
    expect(screen.queryByRole('link', { name: 'Auditoria' })).not.toBeInTheDocument()
  })

  it('no plano Essencial não há grupo de Documentos', () => {
    estado.plat = plataforma('essencial')
    montar('/pessoas')
    expect(screen.queryByRole('button', { name: /^Documentos/ })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Pessoas/ })).toBeInTheDocument()
  })

  it('o atalho do assistente fica ativo na própria rota (Premium)', () => {
    montar('/assistente')
    const nav = screen.getByRole('navigation', { name: 'Navegação principal' })
    const link = within(nav).getByRole('link', { name: 'Assistente IA' })
    expect(link).toHaveAttribute('href', '/assistente')
    expect(link).toHaveClass('active')
  })

  it('sem perfil de admin não mostra Administração', () => {
    auth.isAdmin = false
    montar()
    expect(screen.queryByRole('button', { name: /Administração/ })).not.toBeInTheDocument()
  })

  it('recolhe a sidebar para os ícones, lembra a escolha e expande de novo', async () => {
    montar('/grds')
    await userEvent.click(screen.getByRole('button', { name: 'Recolher menu lateral' }))
    expect(document.getElementById('sidebar')).toHaveClass('recolhida')
    expect(document.documentElement).toHaveClass('sidebar-recolhida')
    expect(localStorage.getItem('atmos.sidebar.recolhida')).toBe('1')
    expect(screen.queryByRole('link', { name: /Indicadores/ })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Expandir menu lateral' }))
    expect(document.getElementById('sidebar')).not.toHaveClass('recolhida')
    expect(screen.getByRole('link', { name: /Indicadores/ })).toBeInTheDocument()
  })

  it('clicar num grupo com a sidebar recolhida expande e abre o grupo', async () => {
    localStorage.setItem('atmos.sidebar.recolhida', '1')
    montar('/painel')
    await userEvent.click(screen.getByRole('button', { name: /Administração/ }))
    expect(document.getElementById('sidebar')).not.toHaveClass('recolhida')
    expect(screen.getByRole('link', { name: 'Auditoria' })).toBeInTheDocument()
  })

  it('no celular o botão de menu abre a gaveta e Esc fecha', async () => {
    montar()
    await userEvent.click(screen.getByRole('button', { name: 'Abrir menu' }))
    expect(document.getElementById('sidebar')).toHaveClass('aberta')
    await userEvent.keyboard('{Escape}')
    expect(document.getElementById('sidebar')).not.toHaveClass('aberta')
  })

  it('menu da conta abre com o nome do usuário e fecha com Esc', async () => {
    montar()
    await userEvent.click(screen.getByRole('button', { name: 'Conta' }))
    const menu = screen.getByRole('menu', { name: 'Conta' })
    expect(within(menu).getByText('ana')).toBeInTheDocument()
    expect(within(menu).getByRole('menuitem', { name: 'Sair' })).toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('menu', { name: 'Conta' })).not.toBeInTheDocument()
  })

  it('o botão de tema troca para escuro e lembra a escolha', async () => {
    montar()
    await userEvent.click(screen.getByRole('button', { name: 'Usar tema escuro' }))
    expect(document.documentElement.dataset.theme).toBe('dark')
    expect(localStorage.getItem(CHAVE_TEMA)).toBe('dark')
    expect(screen.getByRole('button', { name: 'Usar tema claro' })).toBeInTheDocument()
  })

  it('tema trocado fora do botão também é refletido', async () => {
    montar()
    await act(async () => { document.documentElement.dataset.theme = 'dark' })
    expect(await screen.findByRole('button', { name: 'Usar tema claro' })).toBeInTheDocument()
  })
})
