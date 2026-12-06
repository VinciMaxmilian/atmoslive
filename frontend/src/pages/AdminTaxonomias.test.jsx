import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AdminTaxonomias from './AdminTaxonomias'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } }
})

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { username: 'admin', role: 'admin' }, logout: vi.fn(), isAdmin: true }),
}))

const TAXONOMIAS = [
  { slug: 'disciplina', nome: 'Disciplina', hierarquica: true, sistema: true, ativo: true, total_itens: 2 },
  { slug: 'tipo_documental', nome: 'Tipo documental', hierarquica: false, sistema: true, ativo: true, total_itens: 1 },
]

const ARVORE = [
  {
    id: 1, codigo: 'ELE', nome: 'Elétrica', ativo: true, parent_id: null,
    filhos: [{ id: 2, codigo: 'ELE-AT', nome: 'Alta Tensão', ativo: true, parent_id: 1, filhos: [] }],
  },
  { id: 3, codigo: 'SEG', nome: 'Segurança', ativo: false, parent_id: null, filhos: [] },
]

function respostas() {
  api.get.mockImplementation(url => {
    if (url === '/taxonomias') return Promise.resolve({ data: TAXONOMIAS })
    if (url.endsWith('/arvore')) return Promise.resolve({ data: ARVORE })
    return Promise.resolve({ data: [] })
  })
}

function montar() {
  return render(<MemoryRouter><AdminTaxonomias /></MemoryRouter>)
}

describe('AdminTaxonomias', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    respostas()
  })

  async function linhas() {
    // 'Elétrica' também aparece como <option> no seletor de pai; restringir à
    // tabela mantém a asserção sobre o que interessa.
    const tabela = await screen.findByRole('table')
    return within(tabela)
  }

  it('lista os itens ativos da taxonomia selecionada', async () => {
    montar()
    const tabela = await linhas()
    expect(await tabela.findByText('Elétrica')).toBeInTheDocument()
    expect(tabela.getByText('Alta Tensão')).toBeInTheDocument()
  })

  it('esconde item inativo até pedirem para mostrar', async () => {
    montar()
    const tabela = await linhas()
    await tabela.findByText('Elétrica')
    expect(tabela.queryByText('Segurança')).not.toBeInTheDocument()

    await userEvent.click(screen.getByLabelText(/Mostrar inativos/))
    expect(await tabela.findByText('Segurança')).toBeInTheDocument()
  })

  it('marca a taxonomia de sistema', async () => {
    montar()
    expect(await screen.findByText('sistema')).toBeInTheDocument()
  })

  it('mostra o seletor de pai só em taxonomia hierárquica', async () => {
    montar()
    await screen.findByText('Sem pai (raiz)')
    expect(screen.getByText('Sem pai (raiz)')).toBeInTheDocument()
  })

  it('cria item enviando o código digitado', async () => {
    api.post.mockResolvedValue({ data: { id: 9 } })
    montar()
    await (await linhas()).findByText('Elétrica')

    await userEvent.type(screen.getByPlaceholderText(/Código/), 'MEC')
    await userEvent.type(screen.getByPlaceholderText('Nome'), 'Mecânica')
    await userEvent.click(screen.getByRole('button', { name: 'Adicionar item' }))

    await waitFor(() => {
      expect(api.post).toHaveBeenCalledWith('/taxonomias/disciplina/itens', {
        codigo: 'MEC', nome: 'Mecânica', parent_id: null,
      })
    })
  })

  it('desativa item em vez de exigir exclusão', async () => {
    api.put.mockResolvedValue({ data: {} })
    montar()
    await (await linhas()).findByText('Elétrica')

    await userEvent.click(screen.getAllByRole('button', { name: 'Desativar' })[0])
    await waitFor(() => {
      expect(api.put).toHaveBeenCalledWith('/taxonomias/itens/1', { ativo: false })
    })
  })
})
