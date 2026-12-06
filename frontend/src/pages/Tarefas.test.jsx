import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Tarefas from './Tarefas'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } }
})

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { username: 'ana', role: 'user' }, logout: vi.fn(), isAdmin: false }),
}))

const CATEGORIAS = [
  'aguardando_minha_analise', 'aguardando_aprovacao', 'aguardando_revisao',
  'vencendo', 'atrasados', 'delegados', 'meus_documentos',
]

const CONTAGENS = {
  aguardando_minha_analise: 3, aguardando_aprovacao: 1, aguardando_revisao: 0,
  vencendo: 2, atrasados: 5, delegados: 0, meus_documentos: 7,
}

const ITENS = [
  {
    documento_id: 10, codigo: 'DEFAULT-MEC-00001', nome: 'Memorial de Cálculo',
    projeto: 'Ponte', projeto_id: 1, disciplina: 'Mecânica',
    atividade_id: 2, atividade: 'Aprovação', tipo_atividade: 'aprovacao',
    responsavel: 'ana', revisao_indice: 0,
    vence_em: null, situacao_prazo: 'atrasado', horas_restantes: -12,
  },
]

function respostas(itens = ITENS) {
  api.get.mockImplementation(url => {
    if (url === '/tarefas/contagens') {
      return Promise.resolve({ data: { contagens: CONTAGENS, categorias: CATEGORIAS } })
    }
    if (url === '/tarefas') {
      return Promise.resolve({ data: { total: itens.length, skip: 0, limit: 20, itens } })
    }
    if (url === '/hierarquia') {
      return Promise.resolve({
        data: [{ id: 1, nome: 'Eng', areas: [{ id: 1, nome: 'Civil', projetos: [{ id: 1, nome: 'Ponte' }] }] }],
      })
    }
    return Promise.resolve({ data: [] })
  })
}

function montar() {
  return render(<MemoryRouter><Tarefas /></MemoryRouter>)
}

describe('Tarefas', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    respostas()
  })

  it('monta as abas a partir das categorias do backend', async () => {
    montar()
    expect(await screen.findByRole('button', { name: /Minha análise/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Atrasados/ })).toBeInTheDocument()
  })

  it('mostra a contagem de cada categoria', async () => {
    montar()
    await screen.findByRole('button', { name: /Minha análise/ })
    // O chip traz rótulo e número.
    expect(screen.getByText(/Atrasados:/)).toBeInTheDocument()
  })

  it('lista os documentos da categoria ativa', async () => {
    montar()
    const tabela = within(await screen.findByRole('table'))
    expect(await tabela.findByText('Memorial de Cálculo')).toBeInTheDocument()
    expect(tabela.getByText('DEFAULT-MEC-00001')).toBeInTheDocument()
  })

  it('traduz o prazo negativo em atraso legível', async () => {
    montar()
    expect(await screen.findByText('12 h de atraso')).toBeInTheDocument()
  })

  it('troca de categoria refazendo a consulta', async () => {
    montar()
    await screen.findByRole('button', { name: /Minha análise/ })

    await userEvent.click(screen.getByRole('button', { name: /Atrasados/ }))
    await waitFor(() => {
      expect(api.get).toHaveBeenCalledWith('/tarefas', {
        params: { categoria: 'atrasados', skip: 0, limit: 20 },
      })
    })
  })

  it('filtra por projeto', async () => {
    montar()
    await screen.findByRole('table')
    await userEvent.selectOptions(screen.getByRole('combobox'), '1')

    await waitFor(() => {
      expect(api.get).toHaveBeenCalledWith('/tarefas', {
        params: { categoria: 'aguardando_minha_analise', skip: 0, limit: 20, projeto_id: '1' },
      })
    })
  })

  it('avisa quando a categoria está vazia', async () => {
    respostas([])
    montar()
    expect(await screen.findByText(/Nada nesta categoria/)).toBeInTheDocument()
  })
})
