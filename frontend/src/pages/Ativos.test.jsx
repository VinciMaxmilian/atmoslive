import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Ativos from './Ativos'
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

const CATALOGO = {
  papeis: [{ valor: 'datasheet', rotulo: 'Folha de dados' }, { valor: 'manual', rotulo: 'Manual' }],
  status: [{ valor: 'projetado', rotulo: 'Projetado' }, { valor: 'em_operacao', rotulo: 'Em operação' }],
}

const ATIVO = {
  id: 9, projeto_id: 7, projeto: 'Ponte', tag: 'P-101', descricao: 'Bomba de água',
  classe: 'bomba', pai_id: 2, caminho: ['U-100', 'P-101'], status: 'projetado',
  fabricante: null, modelo: null, numero_serie: null, atributos: { vazao: '50 m3/h' },
  ativo: true, criado_em: '2026-09-01T10:00:00', total_documentos: 1,
}

const DETALHE = {
  ...ATIVO,
  filhos: [{ id: 10, tag: 'P-101-M', descricao: 'Motor', status: 'projetado', ativo: true }],
  documentos: [{ papel: 'datasheet', rotulo: 'Folha de dados', itens: [
    { id: 1, papel: 'datasheet', documento: { id: 5, codigo: 'DS-101', titulo: 'Folha de dados', revisao: 'B' },
      ativo: { id: 9, tag: 'P-101' } },
  ] }],
}

function respostas() {
  api.get.mockImplementation(url => {
    if (url === '/engenharia/ativos') return Promise.resolve({ data: [ATIVO] })
    if (/^\/engenharia\/ativos\/\d+$/.test(url)) return Promise.resolve({ data: DETALHE })
    if (url === '/engenharia/ativos/catalogo') return Promise.resolve({ data: CATALOGO })
    if (url === '/hierarquia/projetos') return Promise.resolve({ data: [{ id: 7, nome: 'Ponte' }] })
    return Promise.resolve({ data: [] })
  })
}

function montar(rota = '/ativos') {
  return render(<MemoryRouter initialEntries={[rota]}><Ativos /></MemoryRouter>)
}

describe('Ativos', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    respostas()
  })

  it('lista com o caminho na hierarquia e o rótulo do status', async () => {
    montar()
    const tabela = within(await screen.findByRole('table'))
    expect(await tabela.findByText('U-100 / P-101')).toBeInTheDocument()
    expect(await tabela.findByText('Projetado')).toBeInTheDocument()
  })

  it('detalhe agrupa os documentos por papel e mostra os componentes', async () => {
    montar('/ativos?ativo=9')
    const secao = await screen.findByRole('region', { name: 'Ativo P-101' })
    expect(within(secao).getByText('Folha de dados', { selector: '.kicker' })).toBeInTheDocument()
    expect(within(secao).getByText('DS-101')).toHaveAttribute('href', '/documentos/5')
    expect(within(secao).getByRole('button', { name: 'P-101-M' })).toBeInTheDocument()
    expect(within(secao).getByText('vazao')).toBeInTheDocument()
  })

  it('cadastra um ativo no projeto escolhido', async () => {
    api.post.mockResolvedValue({ data: { ...ATIVO, id: 11, tag: 'P-102' } })
    montar()
    await userEvent.click(await screen.findByRole('button', { name: 'Novo ativo' }))
    await screen.findAllByRole('option', { name: 'Ponte' })
    await userEvent.selectOptions(screen.getByLabelText('Projeto do ativo'), '7')
    await userEvent.type(screen.getByLabelText('Tag'), 'p-102')
    await userEvent.click(screen.getByRole('button', { name: 'Cadastrar' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/engenharia/ativos',
      expect.objectContaining({ projeto_id: 7, tag: 'p-102', pai_id: null, status: 'projetado' })))
  })
})
