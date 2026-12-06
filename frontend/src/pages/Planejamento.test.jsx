import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Planejamento from './Planejamento'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } }
})

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { username: 'ana', role: 'user' }, logout: vi.fn(), isAdmin: false }),
}))

vi.mock('../contexts/PortalContext', () => ({
  usePortal: () => ({ portal: null, externo: false, carregando: false }),
  PortalProvider: ({ children }) => children,
}))

const LINHAS = [
  {
    // Em dia contra a previsão atual, mas o plano escorregou 60 dias: é o
    // caso que a baseline existe para expor.
    documento_id: 1, codigo: 'DEFAULT-MEC-001', titulo: 'Memorial',
    data_prevista_baseline: '2026-01-10', data_prevista: '2026-03-11',
    data_real: '2026-03-11', data_aprovacao_prevista: null, data_aprovacao_real: null,
    dias_atraso: 0, dias_desvio: 60, na_baseline: true,
  },
  {
    documento_id: 2, codigo: 'DEFAULT-ELE-002', titulo: 'Diagrama unifilar',
    data_prevista_baseline: null, data_prevista: '2026-04-01',
    data_real: null, data_aprovacao_prevista: null, data_aprovacao_real: null,
    dias_atraso: -5, dias_desvio: null, na_baseline: false,
  },
]

const BASELINES = [
  { id: 20, nome: 'Aditivo 1', projeto_id: 3, versao: 2, tipo: 'reprogramacao',
    origem_id: 10, justificativa: 'aditivo 1', vigente: true, total_itens: 2 },
  { id: 10, nome: 'Contratual', projeto_id: 3, versao: 1, tipo: 'inicial',
    origem_id: null, justificativa: null, vigente: false, total_itens: 1 },
]

function respostas({ baselines = BASELINES } = {}) {
  api.get.mockImplementation(url => {
    if (url === '/planejamento') return Promise.resolve({ data: LINHAS })
    if (url === '/baselines') return Promise.resolve({ data: baselines })
    if (url === '/hierarquia/projetos') {
      return Promise.resolve({ data: [{ id: 3, nome: 'Ponte' }] })
    }
    return Promise.resolve({ data: [] })
  })
}

function montar() {
  return render(<MemoryRouter><Planejamento /></MemoryRouter>)
}

beforeEach(() => {
  vi.clearAllMocks()
  respostas()
})

describe('Planejamento', () => {
  it('mostra atraso e desvio em colunas separadas, nunca somados', async () => {
    montar()
    const linha = (await screen.findByText('DEFAULT-MEC-001')).closest('tr')
    expect(within(linha).getByText('0d')).toBeInTheDocument()
    expect(within(linha).getByText('+60d')).toBeInTheDocument()
    expect(within(linha).queryByText('+60d', { selector: 'strong' })).toBeInTheDocument()
    expect(within(linha).queryByText(/\+?60d.*0d|0d.*60d/)).not.toBeInTheDocument()
  })

  it('adiantamento aparece negativo e desvio ausente aparece como traço', async () => {
    montar()
    const linha = (await screen.findByText('DEFAULT-ELE-002')).closest('tr')
    expect(within(linha).getByText('-5d')).toBeInTheDocument()
    expect(within(linha).getByText('fora da baseline')).toBeInTheDocument()
    expect(within(linha).getAllByText('—').length).toBeGreaterThan(0)
  })

  it('versões anteriores continuam selecionáveis como referência', async () => {
    montar()
    await screen.findByText('DEFAULT-MEC-001')
    const seletor = screen.getByLabelText('Baseline de referência')
    expect(within(seletor).getByText('Vigente: Aditivo 1 (v2)')).toBeInTheDocument()

    await userEvent.selectOptions(seletor, '10')
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/planejamento',
      { params: { baseline_id: '10' } }))
  })

  it('histórico mostra a baseline superada, sem opção de editar', async () => {
    montar()
    const historico = (await screen.findByText('Histórico de baselines')).closest('section')
    expect(within(historico).getByText('superada')).toBeInTheDocument()
    expect(within(historico).getByText('vigente')).toBeInTheDocument()
    expect(within(historico).queryByRole('button')).not.toBeInTheDocument()
  })

  it('sem baseline avisa que o previsto persegue a realidade', async () => {
    respostas({ baselines: [] })
    montar()
    expect(await screen.findByText(/nunca\s+acusa atraso/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Congelar baseline' })).toBeInTheDocument()
  })

  it('reprogramar pede confirmação e envia a justificativa', async () => {
    api.post.mockResolvedValue({ data: { ...BASELINES[0], id: 30, versao: 3 } })
    montar()
    await screen.findByText('DEFAULT-MEC-001')
    await userEvent.selectOptions(screen.getByLabelText('Projeto'), '3')

    await userEvent.click(screen.getByRole('button', { name: 'Reprogramar' }))
    await userEvent.type(screen.getByLabelText('Nome'), 'Aditivo 2')
    await userEvent.type(screen.getByLabelText('Justificativa'), 'aditivo 2')
    await userEvent.click(screen.getByRole('button', { name: 'Congelar' }))

    // Nada vai ao servidor antes da confirmação.
    expect(api.post).not.toHaveBeenCalled()
    expect(screen.getByText(/continua consultável/)).toBeInTheDocument()

    const botoes = screen.getAllByRole('button', { name: 'Congelar' })
    await userEvent.click(botoes[botoes.length - 1])

    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/baselines', {
      nome: 'Aditivo 2', projeto_id: 3, justificativa: 'aditivo 2',
    }))
    expect(await screen.findByText(/Baseline v3 congelada/)).toBeInTheDocument()
  })

  it('mostra o erro do servidor ao congelar', async () => {
    api.post.mockRejectedValue({ response: { data: { detail: 'Não há documentos para congelar' } } })
    respostas({ baselines: [] })
    montar()
    await userEvent.click(await screen.findByRole('button', { name: 'Congelar baseline' }))
    await userEvent.type(screen.getByLabelText('Nome'), 'Contratual')
    await userEvent.click(screen.getByRole('button', { name: 'Congelar' }))
    const botoes = screen.getAllByRole('button', { name: 'Congelar' })
    await userEvent.click(botoes[botoes.length - 1])

    expect(await screen.findByText('Não há documentos para congelar')).toBeInTheDocument()
  })
})
