import { render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Portal from './Portal'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } }
})

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { username: 'fornec1', role: 'user' }, logout: vi.fn(), isAdmin: false }),
}))

let portalMock = { portal: null, externo: false, carregando: false }
vi.mock('../contexts/PortalContext', () => ({
  usePortal: () => portalMock,
  PortalProvider: ({ children }) => children,
}))

const ME_EXTERNO = {
  usuario: 'fornec1', email: 'fornec1@fora.com', externo: true,
  organizacao: { id: 1, nome: 'Construtora X', tipo: 'fornecedor', ativo: true },
  projetos: [
    { id: 1, nome: 'Ponte', codigo: 'PNT', area: 'Civil', ambiente: 'Eng',
      permissoes: ['read', 'download'] },
    { id: 2, nome: 'Viaduto', codigo: 'VDT', area: 'Civil', ambiente: 'Eng',
      permissoes: ['read', 'approve'] },
  ],
}

const RESUMO = { documentos: 12, tarefas: 3, grds_a_confirmar: 2, atrasados: 1 }

function montar() {
  return render(<MemoryRouter><Portal /></MemoryRouter>)
}

describe('Portal', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    api.get.mockResolvedValue({ data: RESUMO })
    portalMock = { portal: ME_EXTERNO, externo: true, carregando: false }
  })

  it('mostra o nome da organização no título', async () => {
    // `findByRole` e não `findByText`: o nome aparece também no rodapé da
    // barra lateral, e um match ambíguo faria o teste falhar por acidente.
    montar()
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Construtora X' }),
    ).toBeInTheDocument()
  })

  it('mostra os contadores do resumo', async () => {
    montar()
    await waitFor(() => expect(screen.getByText('12')).toBeInTheDocument())
    expect(screen.getByText('3')).toBeInTheDocument()
    expect(screen.getByText('2')).toBeInTheDocument()
  })

  it('lista um projeto por linha com as permissões daquele projeto', async () => {
    // O ponto da FASE 27: as permissões não são somadas entre projetos.
    montar()
    const ponte = (await screen.findByText('Ponte')).closest('tr')
    const viaduto = screen.getByText('Viaduto').closest('tr')

    expect(within(ponte).getByText('Consultar')).toBeInTheDocument()
    expect(within(ponte).queryByText('Aprovar')).not.toBeInTheDocument()
    expect(within(viaduto).getByText('Aprovar')).toBeInTheDocument()
  })

  it('avisa quando nenhum projeto foi liberado', async () => {
    portalMock = {
      portal: { ...ME_EXTERNO, projetos: [] }, externo: true, carregando: false,
    }
    montar()
    expect(await screen.findByText(/Nenhum projeto liberado/)).toBeInTheDocument()
  })

  it('para o usuário interno não mostra a seção de projetos liberados', async () => {
    portalMock = {
      portal: { usuario: 'ana', email: 'a@a', externo: false, organizacao: null, projetos: [] },
      externo: false, carregando: false,
    }
    montar()
    expect(await screen.findByText('Meu painel')).toBeInTheDocument()
    expect(screen.queryByText('Projetos liberados')).not.toBeInTheDocument()
  })

  it('mostra o erro quando o resumo falha', async () => {
    api.get.mockRejectedValue({ response: { data: { detail: 'Indisponível' } } })
    montar()
    expect(await screen.findByText('Indisponível')).toBeInTheDocument()
  })
})
