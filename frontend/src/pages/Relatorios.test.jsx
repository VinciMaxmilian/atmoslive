import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Relatorios from './Relatorios'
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

const CATALOGO = [
  {
    chave: 'ld', nome: 'Lista de Documentos',
    descricao: 'Situação documental do projeto.',
    formatos: ['csv', 'xlsx', 'pdf'],
    filtros: [{ nome: 'projeto_id', rotulo: 'Projeto', tipo: 'projeto', obrigatorio: false }],
  },
  {
    chave: 'auditoria', nome: 'Trilha de auditoria',
    descricao: 'Eventos registrados.',
    formatos: ['csv', 'xlsx', 'pdf'],
    filtros: [
      { nome: 'de', rotulo: 'De', tipo: 'data', obrigatorio: true },
      { nome: 'acao', rotulo: 'Ação', tipo: 'texto', obrigatorio: false },
    ],
  },
]

function respostas() {
  api.get.mockImplementation(url => {
    if (url === '/relatorios') return Promise.resolve({ data: { relatorios: CATALOGO } })
    if (url === '/hierarquia/projetos') {
      return Promise.resolve({ data: [{ id: 3, nome: 'Ponte' }] })
    }
    return Promise.resolve({ data: new Blob(['x']) })
  })
}

function montar() {
  return render(<MemoryRouter><Relatorios /></MemoryRouter>)
}

/** O cartão do relatório, pela descrição: o nome pode coincidir com um item
 *  do menu lateral ("Lista de Documentos"). */
function cartao(descricao) {
  return screen.findByRole('button', { name: descricao })
}

beforeEach(() => {
  vi.clearAllMocks()
  respostas()
  global.URL.createObjectURL = vi.fn(() => 'blob:fake')
  global.URL.revokeObjectURL = vi.fn()
})

describe('Relatorios', () => {
  it('monta a lista a partir do catálogo do backend, sem hardcodar', async () => {
    montar()
    expect(await screen.findByText('Lista de Documentos')).toBeInTheDocument()
    expect(screen.getByText('Trilha de auditoria')).toBeInTheDocument()
  })

  it('mostra os filtros declarados pelo relatório escolhido', async () => {
    montar()
    await userEvent.click(await cartao(/Eventos registrados/))

    expect(screen.getByLabelText('De')).toBeInTheDocument()
    expect(screen.getByLabelText('Ação')).toBeInTheDocument()
    // Filtro de outro relatório não aparece.
    expect(screen.queryByLabelText('Projeto')).not.toBeInTheDocument()
  })

  it('oferece um botão por formato suportado', async () => {
    montar()
    await userEvent.click(await cartao(/Situação documental/))

    expect(screen.getByRole('button', { name: 'Baixar CSV' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Baixar Excel' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Baixar PDF' })).toBeInTheDocument()
  })

  it('emite com o formato e os filtros preenchidos', async () => {
    montar()
    await userEvent.click(await cartao(/Situação documental/))
    await userEvent.selectOptions(screen.getByLabelText('Projeto'), '3')
    await userEvent.click(screen.getByRole('button', { name: 'Baixar Excel' }))

    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/relatorios/ld',
      expect.objectContaining({
        params: { formato: 'xlsx', projeto_id: '3' },
        responseType: 'blob',
      })))
  })

  it('não emite sem preencher filtro obrigatório', async () => {
    montar()
    await userEvent.click(await cartao(/Eventos registrados/))
    await userEvent.click(screen.getByRole('button', { name: 'Baixar CSV' }))

    expect(await screen.findByText(/Preencha: De/)).toBeInTheDocument()
    expect(api.get).not.toHaveBeenCalledWith('/relatorios/auditoria',
      expect.anything())
  })

  it('mostra o detalhe do erro que veio como blob', async () => {
    // Sem desembrulhar o blob, todo 403 viraria "Erro inesperado".
    api.get.mockImplementation(url => {
      if (url === '/relatorios') return Promise.resolve({ data: { relatorios: CATALOGO } })
      if (url === '/hierarquia/projetos') return Promise.resolve({ data: [] })
      return Promise.reject({
        response: { data: new Blob([JSON.stringify({ detail: 'Restrito a administradores' })]) },
      })
    })

    montar()
    await userEvent.click(await cartao(/Situação documental/))
    await userEvent.click(screen.getByRole('button', { name: 'Baixar PDF' }))

    expect(await screen.findByText('Restrito a administradores')).toBeInTheDocument()
  })
})
