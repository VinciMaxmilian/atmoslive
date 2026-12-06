import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import IntegracaoMCP from './IntegracaoMCP'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } }
})

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { username: 'eng1', role: 'user' }, logout: vi.fn(), isAdmin: false }),
}))

vi.mock('../contexts/PortalContext', () => ({
  usePortal: () => ({ portal: null, externo: false, carregando: false }),
  PortalProvider: ({ children }) => children,
}))

const INFO = {
  habilitado: true, caminho: '/mcp', versoes: ['2025-11-25'], prefixo_token: 'indoc_mcp_',
  limite_por_hora: 600,
  ferramentas: [{ nome: 'buscar_documentos', descricao: 'Busca documentos.' }],
}

const TOKENS = [
  { id: 1, nome: 'Claude Desktop', prefixo: 'indoc_mcp_abcd1234', usuario_id: 2,
    criado_em: '2026-09-01T10:00:00', expira_em: '2099-01-01T00:00:00', revogado_em: null, ultimo_uso_em: null },
  { id: 2, nome: 'Antigo', prefixo: 'indoc_mcp_zzzz9999', usuario_id: 2,
    criado_em: '2026-01-01T10:00:00', expira_em: '2099-01-01T00:00:00',
    revogado_em: '2026-02-01T00:00:00', ultimo_uso_em: null },
]

function respostas({ info = INFO, tokens = TOKENS } = {}) {
  api.get.mockImplementation(url => {
    if (url === '/mcp/info') return Promise.resolve({ data: info })
    if (url === '/mcp/tokens') return Promise.resolve({ data: tokens })
    return Promise.resolve({ data: [] })
  })
}

function montar() {
  return render(<MemoryRouter><IntegracaoMCP /></MemoryRouter>)
}

describe('IntegracaoMCP', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    respostas()
  })

  it('lista os tokens e só oferece revogar o vigente', async () => {
    montar()
    const vigente = (await screen.findByText('Claude Desktop')).closest('tr')
    expect(within(vigente).getByRole('button', { name: 'Revogar' })).toBeInTheDocument()
    const revogado = screen.getByText('Antigo').closest('tr')
    expect(within(revogado).getByText('revogado')).toBeInTheDocument()
    expect(within(revogado).queryByRole('button', { name: 'Revogar' })).not.toBeInTheDocument()
  })

  it('cria o token e mostra o valor uma vez, já nos exemplos de configuração', async () => {
    api.post.mockResolvedValue({ data: { id: 3, nome: 'CI', token: 'indoc_mcp_SEGREDO123' } })
    montar()
    await screen.findByText('Claude Desktop')
    await userEvent.type(screen.getByLabelText('Nome do token'), 'CI')
    await userEvent.click(screen.getByRole('button', { name: 'Criar token' }))

    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/mcp/tokens', { nome: 'CI', validade_dias: 90 }))
    expect(await screen.findByLabelText('Token criado')).toHaveTextContent('indoc_mcp_SEGREDO123')
    expect(screen.getAllByText(/indoc_mcp_SEGREDO123/).length).toBeGreaterThan(1)

    await userEvent.click(screen.getByRole('button', { name: 'Já copiei' }))
    expect(screen.queryByText(/indoc_mcp_SEGREDO123/)).not.toBeInTheDocument()
  })

  it('mostra o endereço do servidor e as ferramentas', async () => {
    montar()
    expect(await screen.findByText('buscar_documentos')).toBeInTheDocument()
    expect(screen.getAllByText(/\/api\/v1\/mcp/).length).toBeGreaterThan(0)
  })

  it('revoga depois de confirmar', async () => {
    api.delete.mockResolvedValue({ data: {} })
    montar()
    const linha = (await screen.findByText('Claude Desktop')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Revogar' }))
    const modal = screen.getByText(/O cliente que o usa perde o acesso/).closest('div')
    expect(modal).toBeInTheDocument()
    const botoes = screen.getAllByRole('button', { name: 'Revogar' })
    await userEvent.click(botoes[botoes.length - 1])
    await waitFor(() => expect(api.delete).toHaveBeenCalledWith('/mcp/tokens/1'))
  })

  it('servidor desabilitado: avisa e não oferece criar', async () => {
    respostas({ info: { ...INFO, habilitado: false }, tokens: [] })
    montar()
    expect(await screen.findByText(/MCP_HABILITADO=false/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Criar token' })).not.toBeInTheDocument()
  })
})
