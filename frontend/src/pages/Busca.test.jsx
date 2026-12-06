import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Busca from './Busca'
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

const VAZIO = { documentos: [], conteudo: [], comentarios: [], revisoes: [], projetos: [], usuarios: [] }

const RESULTADO = {
  ...VAZIO,
  consulta: 'P-101', termos: ['P-101'],
  documentos: [{ id: 1, codigo: 'DEFAULT-MEC-001', titulo: 'Datasheet bomba', projeto: 'Ponte',
                 disciplina: 'Mecânica', revisao: 'B' }],
  conteudo: [{ id: 1, codigo: 'DEFAULT-MEC-001', titulo: 'Datasheet bomba', arquivo_id: 7,
               arquivo: 'ds.pdf', trecho: '…Bomba centrífuga P-101 vazão 120…' }],
  usuarios: [{ id: 3, username: 'bia', departamento: 'Mecânica' }],
}

function montar(rota = '/busca?q=P-101') {
  return render(
    <MemoryRouter initialEntries={[rota]}>
      <Routes>
        <Route path="/busca" element={<Busca />} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  api.get.mockImplementation(url =>
    Promise.resolve({ data: url === '/busca' ? RESULTADO : [] }))
})

describe('Busca', () => {
  it('consulta o servidor com o termo da URL', async () => {
    montar()
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/busca',
      { params: { q: 'P-101', limite: 20 } }))
  })

  it('agrupa por seção e omite seções vazias', async () => {
    montar()
    expect(await screen.findByLabelText('Documentos')).toBeInTheDocument()
    expect(screen.getByLabelText('No conteúdo dos arquivos')).toBeInTheDocument()
    expect(screen.queryByLabelText('Comentários')).not.toBeInTheDocument()
  })

  it('destaca o termo no trecho do conteúdo', async () => {
    montar()
    const secao = await screen.findByLabelText('No conteúdo dos arquivos')
    expect(within(secao).getByText('P-101', { selector: 'mark' })).toBeInTheDocument()
    expect(within(secao).getByText('arquivo: ds.pdf')).toBeInTheDocument()
  })

  it('o resultado leva ao documento', async () => {
    montar()
    const secao = await screen.findByLabelText('Documentos')
    expect(within(secao).getByRole('link')).toHaveAttribute('href', '/documentos/1')
  })

  it('sem resultado explica que só busca no que se pode acessar', async () => {
    api.get.mockResolvedValue({ data: { ...VAZIO, consulta: 'xyz', termos: ['xyz'] } })
    montar('/busca?q=xyz')
    expect(await screen.findByText(/entre o que você pode acessar/)).toBeInTheDocument()
  })

  it('a caixa do topo navega para a busca única do Atmos', async () => {
    render(
      <MemoryRouter initialEntries={['/busca?q=velho']}>
        <Routes>
          <Route path="/busca" element={<Busca />} />
          <Route path="/busca-unica" element={<p>busca única</p>} />
        </Routes>
      </MemoryRouter>,
    )
    const caixa = screen.getByLabelText('Busca global')
    expect(caixa).toHaveValue('velho')
    await userEvent.clear(caixa)
    await userEvent.type(caixa, 'XV-200{enter}')
    expect(await screen.findByText('busca única')).toBeInTheDocument()
  })

  it('mostra o erro do servidor', async () => {
    api.get.mockRejectedValue({ response: { data: { detail: 'Seções inválidas' } } })
    montar()
    expect(await screen.findByText('Seções inválidas')).toBeInTheDocument()
  })
})
