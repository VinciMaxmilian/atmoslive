import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AdminVersoes from './AdminVersoes'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }
})

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { id: 1, username: 'admin', role: 'admin' }, logout: vi.fn(), isAdmin: true }),
}))

vi.mock('../contexts/PortalContext', () => ({
  usePortal: () => ({ portal: null, externo: false, carregando: false }),
  PortalProvider: ({ children }) => children,
}))

const V2 = { id: 12, escopo: 'fluxo', chave: 3, numero: 2, origem: 'edicao', autor: 'ana',
             criado_em: '2026-10-01T10:00:00' }
const V1 = { ...V2, id: 11, numero: 1, autor: 'bia' }
const MUDANCA = [{ tabela: 'atividades', incluidas: [], removidas: [],
                   alteradas: [{ id: 5, rotulo: 'Aprovação técnica',
                                 campos: { nome: { antes: 'Aprovação', depois: 'Aprovação técnica' } } }] }]

beforeEach(() => {
  vi.clearAllMocks()
  api.get.mockImplementation(url => {
    if (url === '/config-versoes/escopos') {
      return Promise.resolve({ data: [{ nome: 'fluxo', rotulo: 'Workflow', por_projeto: false }] })
    }
    if (url === '/config-versoes/entidades') {
      return Promise.resolve({ data: [{ escopo: 'fluxo', chave: 3, rotulo: '0 — Padrão', versoes: 2,
                                        ultima_numero: 2, ultima_em: '2026-10-01T10:00:00' }] })
    }
    if (url === '/config-versoes') return Promise.resolve({ data: [V2, V1] })
    if (url === '/config-versoes/12/diff') return Promise.resolve({ data: { de: V1, para: V2, mudancas: MUDANCA } })
    if (url === '/config-versoes/11/previa') return Promise.resolve({ data: { de: null, para: V1, mudancas: MUDANCA } })
    return Promise.resolve({ data: {} })
  })
  api.post.mockResolvedValue({ data: { restaurada: V1, nova: { ...V1, id: 13, numero: 3 } } })
})

describe('AdminVersoes', () => {
  it('mostra o histórico e as diferenças campo a campo', async () => {
    render(<MemoryRouter><AdminVersoes /></MemoryRouter>)
    await userEvent.click(await screen.findByRole('button', { name: 'Histórico de 0 — Padrão' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Diferenças da v2' }))
    const painel = await screen.findByRole('region', { name: 'Diferenças' })
    expect(within(painel).getByText('v1 → v2')).toBeInTheDocument()
    expect(within(painel).getByText(/Aprovação → Aprovação técnica/)).toBeInTheDocument()
    // A vigente não se restaura — só as anteriores.
    expect(screen.queryByRole('button', { name: 'Restaurar v2' })).toBeNull()
  })

  it('restaurar mostra a prévia antes e confirma', async () => {
    render(<MemoryRouter><AdminVersoes /></MemoryRouter>)
    await userEvent.click(await screen.findByRole('button', { name: 'Histórico de 0 — Padrão' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Restaurar v1' }))
    const conf = await screen.findByRole('region', { name: 'Confirmar restauração' })
    expect(within(conf).getByText(/Aprovação → Aprovação técnica/)).toBeInTheDocument()
    await userEvent.click(within(conf).getByRole('button', { name: 'Confirmar restauração' }))
    expect(api.post).toHaveBeenCalledWith('/config-versoes/11/restaurar')
    expect(await screen.findByText('Versão 1 restaurada como versão 3.')).toBeInTheDocument()
  })
})
