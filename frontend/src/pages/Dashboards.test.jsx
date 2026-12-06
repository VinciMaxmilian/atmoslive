import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Dashboards from './Dashboards'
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

const OPERACIONAL = {
  cards: [
    { chave: 'ativos', nome: 'Documentos ativos', valor: 42, unidade: '', amostra: null, detalhe: null },
    { chave: 'atrasados', nome: 'Atrasados', valor: 3, unidade: '', amostra: null, detalhe: null },
  ],
  graficos: [
    {
      chave: 'por_disciplina', nome: 'Por disciplina', tipo: 'barra',
      rotulos: ['Civil', '(não informado)'],
      conjuntos: [{ nome: 'Documentos', valores: [30, 12] }],
      detalhe: null,
    },
  ],
}

const ENGENHARIA = {
  indicadores: [
    { chave: 'avanco', nome: 'Avanço documental', valor: null, unidade: '%', amostra: 0,
      detalhe: 'sem peso configurado o documento não entra na conta' },
    { chave: 'atraso_medio', nome: 'Atraso médio', valor: 12.5, unidade: 'dias', amostra: 8, detalhe: null },
  ],
  curva: {
    chave: 'planejado_realizado', nome: 'Planejado × realizado (acumulado)',
    tipo: 'linha', rotulos: ['2026-01', '2026-02', '2026-03'],
    conjuntos: [
      { nome: 'Planejado', valores: [10, 25, 40] },
      { nome: 'Realizado', valores: [8, 19] },
    ],
    detalhe: 'a curva realizada para no mês corrente',
  },
}

const FORNECEDORES = {
  aviso: 'Números de entrega e prazo. Não constituem avaliação do fornecedor.',
  organizacoes: [
    {
      organizacao_id: 1, organizacao: 'Construtora X', tipo: 'fornecedor',
      documentos: 10, entregues: 7, atrasados: 2, revisoes: 14,
      taxa_reprovacao: 25.0, revisoes_com_desfecho: 8,
      tempo_resposta_dias: 3.5, amostra_resposta: 6, comentarios_pendentes: 4,
    },
    {
      organizacao_id: 2, organizacao: 'Nunca entrou', tipo: 'cliente',
      documentos: 0, entregues: 0, atrasados: 0, revisoes: 0,
      taxa_reprovacao: null, revisoes_com_desfecho: 0,
      tempo_resposta_dias: null, amostra_resposta: 0, comentarios_pendentes: 0,
    },
  ],
}

function respostas() {
  api.get.mockImplementation(url => {
    if (url === '/dashboards/operacional') return Promise.resolve({ data: OPERACIONAL })
    if (url === '/dashboards/engenharia') return Promise.resolve({ data: ENGENHARIA })
    if (url === '/dashboards/fornecedores') return Promise.resolve({ data: FORNECEDORES })
    if (url === '/hierarquia/projetos') {
      return Promise.resolve({ data: [{ id: 3, nome: 'Ponte' }] })
    }
    return Promise.resolve({ data: [] })
  })
}

function montar() {
  return render(<MemoryRouter><Dashboards /></MemoryRouter>)
}

beforeEach(() => {
  vi.clearAllMocks()
  respostas()
})

describe('Dashboards', () => {
  it('abre no painel operacional com os cards', async () => {
    montar()
    expect(await screen.findByText('Documentos ativos')).toBeInTheDocument()
    expect(screen.getByText('42')).toBeInTheDocument()
  })

  it('desenha o gráfico com os valores legíveis no DOM', async () => {
    // Os números ficam no DOM de propósito: o gráfico é conferível e
    // acessível, o que um <canvas> não daria.
    montar()
    await screen.findByText('Por disciplina')
    expect(screen.getByText('Civil')).toBeInTheDocument()
    expect(screen.getByText('30')).toBeInTheDocument()
    expect(screen.getByText('(não informado)')).toBeInTheDocument()
  })

  it('indicador sem amostra aparece como traço, não como zero', async () => {
    montar()
    await userEvent.click(await screen.findByRole('button', { name: /Engenharia/ }))

    const cartao = (await screen.findByText('Avanço documental')).closest('.card')
    expect(within(cartao).getByText('—')).toBeInTheDocument()
    expect(within(cartao).queryByText('0')).not.toBeInTheDocument()
  })

  it('mostra a amostra ao lado da média', async () => {
    montar()
    await userEvent.click(await screen.findByRole('button', { name: /Engenharia/ }))

    const cartao = (await screen.findByText('Atraso médio')).closest('.card')
    expect(within(cartao).getByText('12,5')).toBeInTheDocument()
    expect(within(cartao).getByText('amostra: 8')).toBeInTheDocument()
  })

  it('a curva mostra as duas séries com início e fim', async () => {
    montar()
    await userEvent.click(await screen.findByRole('button', { name: /Engenharia/ }))

    const planejado = (await screen.findByText('Planejado')).closest('tr')
    expect(within(planejado).getByText('40')).toBeInTheDocument()
    // A realizada para antes: o último valor dela é menor e de outro mês.
    const realizado = screen.getByText('Realizado').closest('tr')
    expect(within(realizado).getByText('19')).toBeInTheDocument()
  })

  it('o painel de fornecedores mostra o aviso vindo do servidor', async () => {
    montar()
    await userEvent.click(await screen.findByRole('button', { name: /Fornecedores/ }))
    expect(await screen.findByText(/Não constituem avaliação do fornecedor/))
      .toBeInTheDocument()
  })

  it('não exibe nota, ranking nem semáforo do fornecedor', async () => {
    montar()
    await userEvent.click(await screen.findByRole('button', { name: /Fornecedores/ }))
    await screen.findByText('Construtora X')

    const cabecalhos = screen.getAllByRole('columnheader').map(c => c.textContent.toLowerCase())
    for (const proibido of ['nota', 'score', 'conceito', 'ranking', 'posição']) {
      expect(cabecalhos.some(c => c.includes(proibido))).toBe(false)
    }
  })

  it('organização sem histórico mostra traço, não zero por cento', async () => {
    montar()
    await userEvent.click(await screen.findByRole('button', { name: /Fornecedores/ }))

    const linha = (await screen.findByText('Nunca entrou')).closest('tr')
    // Dois traços: taxa de reprovação e tempo de resposta. Nenhum é zero.
    expect(within(linha).getAllByText(/^—$/)).toHaveLength(2)
    expect(within(linha).queryByText(/0%/)).not.toBeInTheDocument()
    expect(within(linha).queryByText(/0 d/)).not.toBeInTheDocument()
  })

  it('filtrar por projeto refaz a consulta do painel aberto', async () => {
    montar()
    await screen.findByText('Documentos ativos')

    await userEvent.selectOptions(screen.getByLabelText('Projeto'), '3')

    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/dashboards/operacional',
      { params: { projeto_id: '3' } }))
  })

  it('mostra o erro quando o painel falha', async () => {
    api.get.mockImplementation(url => {
      if (url === '/hierarquia/projetos') return Promise.resolve({ data: [] })
      return Promise.reject({ response: { data: { detail: 'Sem permissão' } } })
    })
    montar()
    expect(await screen.findByText('Sem permissão')).toBeInTheDocument()
  })
})
