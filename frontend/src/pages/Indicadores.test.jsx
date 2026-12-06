import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Indicadores from './Indicadores'
import IntegracaoBI from './IntegracaoBI'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), delete: vi.fn() } }
})

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { username: 'ana', role: 'user' }, logout: vi.fn(), isAdmin: false }),
}))

vi.mock('../contexts/PortalContext', () => ({
  usePortal: () => ({ portal: null, externo: false, carregando: false }),
  PortalProvider: ({ children }) => children,
}))

const KPIS = [
  { chave: 'sla', nome: 'Cumprimento de SLA', valor: null, unidade: '%', amostra: 0,
    sentido: 'maior_melhor', data_filtrada: 'conclusão do prazo' },
  { chave: 'turnaround', nome: 'Turnaround', valor: 2.5, unidade: 'dias', amostra: 8,
    sentido: 'menor_melhor', data_filtrada: 'saída da atividade' },
]

beforeEach(() => {
  vi.clearAllMocks()
  api.get.mockImplementation(url => {
    if (url === '/dashboards/kpis') {
      return Promise.resolve({ data: { kpis: [{ chave: 'sla', definicao: 'Prazos concluídos até o vencimento.' }] } })
    }
    if (url === '/dashboards/kpis/valores') return Promise.resolve({ data: { kpis: KPIS } })
    if (url === '/dashboards/kpis/turnaround/serie') {
      return Promise.resolve({ data: { chave: 'turnaround', nome: 'Turnaround', tipo: 'linha',
        rotulos: ['2026-01', '2026-02', '2026-03'],
        conjuntos: [{ nome: 'Turnaround', valores: [2, null, 3] }] } })
    }
    if (url === '/bi/tokens') {
      return Promise.resolve({ data: [{ id: 1, nome: 'Power BI', prefixo: 'indoc_bi_ab12cd34',
        expira_em: '2026-12-01T00:00:00', revogado_em: null }] })
    }
    if (url === '/bi/datasets') {
      return Promise.resolve({ data: [{ nome: 'documentos', descricao: 'Um por linha', colunas: ['id', 'codigo'] }] })
    }
    return Promise.resolve({ data: [] })
  })
})

const montar = Comp => render(<MemoryRouter><Comp /></MemoryRouter>)

describe('Indicadores', () => {
  it('KPI sem amostra aparece como traço, com a data que o período filtra', async () => {
    montar(Indicadores)
    const sla = (await screen.findByText('Cumprimento de SLA')).closest('.card')
    expect(sla).toHaveTextContent('—')
    expect(sla).toHaveTextContent('período pela conclusão do prazo')
  })

  it('a série omite meses sem amostra e avisa', async () => {
    montar(Indicadores)
    await userEvent.click(await screen.findByLabelText('Série de Turnaround'))
    expect(await screen.findByText(/1 mês\(es\) sem amostra/)).toBeInTheDocument()
  })

  it('mudar o período refaz a consulta', async () => {
    montar(Indicadores)
    await screen.findByText('Turnaround')
    const [de] = screen.getAllByDisplayValue(/-01-01$/)
    await userEvent.clear(de)
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/dashboards/kpis/valores', { params: {} }))
  })
})

describe('IntegracaoBI', () => {
  it('mostra o token criado uma única vez', async () => {
    api.post.mockResolvedValue({ data: { id: 2, token: 'indoc_bi_SEGREDO', prefixo: 'indoc_bi_SEGREDO' } })
    montar(IntegracaoBI)
    await userEvent.type(await screen.findByLabelText('Nome do token'), 'Metabase')
    await userEvent.click(screen.getByRole('button', { name: 'Criar token' }))
    expect(await screen.findByLabelText('Token criado')).toHaveTextContent('indoc_bi_SEGREDO')
    await userEvent.click(screen.getByRole('button', { name: 'Já copiei' }))
    expect(screen.queryByLabelText('Token criado')).not.toBeInTheDocument()
  })

  it('lista só o prefixo e revoga com confirmação', async () => {
    api.delete.mockResolvedValue({ data: {} })
    montar(IntegracaoBI)
    expect(await screen.findByText('indoc_bi_ab12cd34…')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Revogar' }))
    const botoes = screen.getAllByRole('button', { name: 'Revogar' })
    await userEvent.click(botoes[botoes.length - 1])
    await waitFor(() => expect(api.delete).toHaveBeenCalledWith('/bi/tokens/1'))
  })

  it('cataloga os datasets com a URL', async () => {
    montar(IntegracaoBI)
    expect(await screen.findByText(/\/api\/bi\/datasets\/documentos/)).toBeInTheDocument()
  })
})
