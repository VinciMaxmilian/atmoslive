import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AdminFlags from './AdminFlags'
import api from '../api'
import { filtrarPorFlags, flagDaRota, ligada } from '../lib/flags'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), put: vi.fn(), post: vi.fn() } }
})

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { id: 1, username: 'admin', role: 'admin' }, logout: vi.fn(), isAdmin: true }),
}))

vi.mock('../contexts/PortalContext', () => ({
  usePortal: () => ({ portal: null, externo: false, carregando: false }),
  PortalProvider: ({ children }) => children,
}))

const IA = { chave: 'ia', nome: 'Inteligência artificial', descricao: 'Assistente',
             efeito: 'API /ia responde 404', padrao: true, configurada: false, habilitada: true,
             perfis: [], grupos: [], usuarios: [], observacao: null }

beforeEach(() => {
  vi.clearAllMocks()
  api.get.mockImplementation(url => {
    if (url === '/flags/catalogo') return Promise.resolve({ data: [IA] })
    if (url === '/permissoes/grupos') return Promise.resolve({ data: [{ id: 7, nome: 'Piloto' }] })
    if (url === '/flags') return Promise.resolve({ data: { ia: true } })
    return Promise.resolve({ data: [] })
  })
  api.put.mockResolvedValue({ data: { ...IA, configurada: true } })
})

describe('AdminFlags', () => {
  it('lista o catálogo e salva o público escolhido', async () => {
    render(<MemoryRouter><AdminFlags /></MemoryRouter>)
    const linha = (await screen.findByText('Inteligência artificial')).closest('tr')
    expect(within(linha).getByText('ligada')).toBeInTheDocument()
    expect(within(linha).getByText('todos')).toBeInTheDocument()

    await userEvent.click(within(linha).getByRole('button', { name: /Configurar/ }))
    const form = screen.getByRole('form', { name: /Configurar Inteligência/ })
    await userEvent.selectOptions(within(form).getByLabelText('Grupos'), '7')
    await userEvent.click(within(form).getByRole('button', { name: 'Salvar' }))

    expect(api.put).toHaveBeenCalledWith('/flags/ia', expect.objectContaining({
      habilitada: true, grupos: [7], perfis: [], usuarios: [],
    }))
    expect(await screen.findByText(/configuração salva/)).toBeInTheDocument()
  })
})

describe('lib/flags', () => {
  it('na dúvida mostra: só esconde o que o servidor disse que está desligado', () => {
    expect(ligada(null, 'ia')).toBe(true)
    expect(ligada({}, 'ia')).toBe(true)
    expect(ligada({ ia: false }, 'ia')).toBe(false)
    expect(ligada({ ia: false }, undefined)).toBe(true)
  })

  it('casa a rota pelo prefixo mais longo', () => {
    expect(flagDaRota('/assistente')).toBe('ia')
    expect(flagDaRota('/admin/portal')).toBe('portal')
    expect(flagDaRota('/portal/x')).toBe('portal')
    expect(flagDaRota('/portais')).toBe(null)
    expect(flagDaRota('/documentos')).toBe(null)
    const itens = [{ para: '/assistente' }, { para: '/documentos' }]
    expect(filtrarPorFlags(itens, { ia: false })).toEqual([{ para: '/documentos' }])
  })
})
