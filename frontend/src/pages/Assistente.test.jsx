import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Assistente from './Assistente'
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

const DISPONIVEL = { disponivel: true, provedor: 'local', extrativo: true,
                     limites: { pergunta_caracteres: 2000 } }

function respostas(status = DISPONIVEL) {
  api.get.mockImplementation(url => {
    if (url === '/ia/status') return Promise.resolve({ data: status })
    if (url === '/hierarquia/projetos') return Promise.resolve({ data: [{ id: 4, nome: 'Ponte' }] })
    return Promise.resolve({ data: [] })
  })
}

function montar() {
  return render(<MemoryRouter><Assistente /></MemoryRouter>)
}

describe('Assistente', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    respostas()
  })

  it('sem provedor: mostra o motivo e não oferece o campo de pergunta', async () => {
    respostas({ disponivel: false, motivo: 'IA desativada nesta instalação (IA_PROVIDER=nenhum).' })
    montar()
    expect(await screen.findByText(/IA_PROVIDER=nenhum/)).toBeInTheDocument()
    expect(screen.queryByLabelText('Pergunta')).not.toBeInTheDocument()
  })

  it('pergunta e mostra a resposta com as fontes ligadas ao documento', async () => {
    api.post.mockResolvedValue({ data: {
      tipo: 'documental', resposta: 'A vazão é 50 m³/h [F1].', citou: true, provedor: 'local',
      fontes: [{ ref: 'F1', documento_id: 10, codigo: 'MEM-001', titulo: 'Memorial da bomba',
                 revisao: 'B', arquivo: 'mem.pdf', trecho: 'vazão de 50 m³/h', citada: true }],
    } })
    montar()
    await userEvent.type(await screen.findByLabelText('Pergunta'), 'Qual a vazão da P-101?')
    await userEvent.selectOptions(screen.getByLabelText('Projeto'), '4')
    await userEvent.click(within(screen.getByLabelText('Pergunta').closest('form')).getByRole('button', { name: 'Perguntar' }))

    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/ia/chat',
      { pergunta: 'Qual a vazão da P-101?', projeto_id: 4, historico: [] }))
    // A citação vira etiqueta: o parágrafo é "texto + <span>F1</span> + ponto".
    const paragrafo = (await screen.findByText(/A vazão é 50 m³\/h/)).closest('p')
    expect(paragrafo).toHaveTextContent('A vazão é 50 m³/h F1.')
    expect(within(paragrafo).getByText('F1')).toHaveClass('md-cita')
    expect(screen.getByRole('link', { name: 'MEM-001' })).toHaveAttribute('href', '/documentos/10')
    expect(screen.getByText('citada')).toBeInTheDocument()
  })

  it('aba de indicadores usa o endpoint próprio e mostra a consulta executada', async () => {
    api.post.mockResolvedValue({ data: {
      tipo: 'estruturada', resposta: 'Atraso médio por disciplina.', fontes: [],
      consulta: { ferramenta: 'kpi_por_grupo', argumentos: { chave: 'atraso_medio' },
                  resultado: { linhas: [{ grupo: 'Mecânica', valor: 3, unidade: 'dias' }] } },
    } })
    montar()
    await userEvent.click(await screen.findByRole('button', { name: /Indicadores/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Mostre o atraso documental por disciplina.' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/ia/indicadores',
      { pergunta: 'Mostre o atraso documental por disciplina.', projeto_id: null }))
    expect(await screen.findByText(/Consulta: kpi_por_grupo/)).toBeInTheDocument()
    expect(screen.getByText('Mecânica')).toBeInTheDocument()
  })

  it('mostra o erro do servidor (ex.: cota esgotada)', async () => {
    api.post.mockRejectedValue({ response: { status: 429,
      data: { detail: 'Limite de 60 operações de IA por hora atingido.' } } })
    montar()
    await userEvent.type(await screen.findByLabelText('Pergunta'), 'Teste')
    await userEvent.click(within(screen.getByLabelText('Pergunta').closest('form')).getByRole('button', { name: 'Perguntar' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/Limite de 60 operações/)
  })
})
