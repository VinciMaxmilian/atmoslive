import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AdminIA from './AdminIA'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } }
})

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { username: 'admin1', role: 'admin' }, logout: vi.fn(), isAdmin: true }),
}))

vi.mock('../contexts/PortalContext', () => ({
  usePortal: () => ({ portal: null, externo: false, carregando: false }),
  PortalProvider: ({ children }) => children,
}))

const STATUS = {
  disponivel: true, motivo: null, provedor: 'anthropic', modelo: 'claude-sonnet-5-5', extrativo: false,
  embedding: { provedor: 'nenhum', modelo: null, disponivel: false }, recuperacao: 'lexical',
  limites: { pergunta_caracteres: 2000, operacoes_por_hora: 60 },
  sugerir_no_upload: false, autoaplicar_campos: [], mcp_habilitado: true,
}

const INDICE = { trechos: 120, trechos_com_vetor: 0, arquivos_indexados: 30, arquivos_pendentes: 4, status: STATUS }

const TOKENS = [
  { id: 7, nome: 'Agente ERP', prefixo: 'indoc_mcp_aaaa1111', usuario_id: 3, usuario_nome: 'eng1',
    criado_em: '2026-09-01T10:00:00', expira_em: '2099-01-01T00:00:00', revogado_em: null, ultimo_uso_em: null },
  { id: 8, nome: 'Revogado', prefixo: 'indoc_mcp_bbbb2222', usuario_id: 3, usuario_nome: 'eng1',
    criado_em: '2026-09-01T10:00:00', expira_em: '2099-01-01T00:00:00',
    revogado_em: '2026-09-02T10:00:00', ultimo_uso_em: null },
]

function respostas({ indice = INDICE } = {}) {
  api.get.mockImplementation(url => {
    if (url === '/ia/admin/indice') return Promise.resolve({ data: indice })
    if (url === '/mcp/tokens') return Promise.resolve({ data: TOKENS })
    return Promise.resolve({ data: [] })
  })
}

function montar() {
  return render(<MemoryRouter><AdminIA /></MemoryRouter>)
}

describe('AdminIA', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    respostas()
  })

  it('mostra o provedor, os limites e o índice', async () => {
    montar()
    expect(await screen.findByText(/IA disponível — anthropic \/ claude-sonnet-5-5/)).toBeInTheDocument()
    expect(screen.getByText('2000 caracteres')).toBeInTheDocument()
    expect(screen.getByText('lexical (BM25)')).toBeInTheDocument()
    const indice = screen.getByRole('region', { name: 'Índice do RAG' })
    expect(within(indice).getByText('120')).toBeInTheDocument()
    expect(within(indice).getByText('4')).toBeInTheDocument()
  })

  it('pede a lista de tokens de todos e mostra só os ativos, com o dono', async () => {
    montar()
    expect(await screen.findByText('Agente ERP')).toBeInTheDocument()
    expect(api.get).toHaveBeenCalledWith('/mcp/tokens', { params: { todos: true } })
    expect(screen.getByText('eng1')).toBeInTheDocument()
    expect(screen.queryByText('Revogado')).not.toBeInTheDocument()
  })

  it('indisponível: mostra o motivo', async () => {
    respostas({ indice: { ...INDICE, status: { ...STATUS, disponivel: false,
      motivo: 'IA_PROVIDER=anthropic sem chave: defina IA_ANTHROPIC_API_KEY.' } } })
    montar()
    expect(await screen.findByText(/sem chave: defina IA_ANTHROPIC_API_KEY/)).toBeInTheDocument()
  })

  it('reindexa tudo depois de confirmar', async () => {
    api.post.mockResolvedValue({ data: { enfileirado: true } })
    montar()
    await screen.findByText('Agente ERP')
    await userEvent.click(screen.getByLabelText('Só arquivos pendentes'))
    await userEvent.click(screen.getByRole('button', { name: 'Reindexar' }))
    expect(screen.getByText(/Refazer os trechos/)).toBeInTheDocument()
    const botoes = screen.getAllByRole('button', { name: 'Reindexar' })
    await userEvent.click(botoes[botoes.length - 1])
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/ia/admin/reindexar',
      { apenas_pendentes: false, limite: 10000 }))
    expect(await screen.findByText(/Reindexação enfileirada/)).toBeInTheDocument()
  })
})
