import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import api from '../api'
import PrivateRoute from '../components/PrivateRoute'
import AdminPlataforma from './AdminPlataforma'
import MeusDocumentos from './pessoas/MeusDocumentos'
import PessoasLista from './pessoas/PessoasLista'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } }
})
vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { id: 1, username: 'ana', role: 'admin' }, logout: vi.fn(), isAdmin: true }),
}))
vi.mock('../contexts/PortalContext', () => ({
  usePortal: () => ({ portal: null, externo: false, carregando: false }),
  PortalProvider: ({ children }) => children,
}))
vi.mock('../components/SinoNotificacoes', () => ({ default: () => null }))

const estado = { plat: null }
vi.mock('../lib/plataforma', async orig => ({ ...(await orig()), usePlataforma: () => estado.plat, invalidarPlataforma: vi.fn() }))

function plataforma(plano) {
  const ativos = { essencial: ['pessoas'], profissional: ['pessoas', 'documentos'] }[plano] || ['pessoas', 'documentos', 'atendimento']
  return {
    plano: { chave: plano, nome: plano[0].toUpperCase() + plano.slice(1) }, modo_livre: true,
    modulos: ['pessoas', 'documentos', 'atendimento'].map(chave => ({ chave, ativo: ativos.includes(chave) })),
    recursos: { ia: plano === 'premium' }, integracoes: [], rotulos: { pessoa: { singular: 'Colaborador', plural: 'Colaboradores' } },
    organizacao: { nome: 'Org' }, usuario: { admin: true, permissoes: [] },
  }
}

beforeEach(() => {
  vi.clearAllMocks()
  estado.plat = plataforma('premium')
})

describe('rota fora do plano', () => {
  it('explica em vez de abrir a tela', async () => {
    estado.plat = plataforma('essencial')
    render(
      <MemoryRouter initialEntries={['/documentos']}>
        <Routes><Route path="/documentos" element={<PrivateRoute><p>tela</p></PrivateRoute>} /></Routes>
      </MemoryRouter>,
    )
    expect(await screen.findByText(/Documentos não faz parte do seu plano/)).toBeInTheDocument()
    expect(screen.queryByText('tela')).not.toBeInTheDocument()
    expect(screen.getByText('Profissional')).toBeInTheDocument()
  })

  it('a IA fora do plano também', async () => {
    estado.plat = plataforma('completo')
    render(
      <MemoryRouter initialEntries={['/pessoas/assistente']}>
        <Routes><Route path="/pessoas/assistente" element={<PrivateRoute><p>tela</p></PrivateRoute>} /></Routes>
      </MemoryRouter>,
    )
    expect(await screen.findByText(/Inteligência artificial não faz parte/)).toBeInTheDocument()
  })
})

describe('Plano e organização', () => {
  it('lista os 4 planos e troca o plano', async () => {
    api.get.mockImplementation(url => Promise.resolve({ data: url === '/plataforma/planos' ? [
      { chave: 'essencial', nome: 'Essencial', nivel: 1, modulos: ['pessoas'], ia: false, descricao: '', valor_mensal: '0.00', atual: false },
      { chave: 'premium', nome: 'Premium', nivel: 4, modulos: ['pessoas', 'documentos', 'atendimento'], ia: true, descricao: '', valor_mensal: '0.00', atual: true },
    ] : [] }))
    api.put.mockResolvedValue({ data: {} })
    render(<MemoryRouter><AdminPlataforma /></MemoryRouter>)
    expect(await screen.findByText('IA em tudo')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Usar este plano' }))
    await waitFor(() => expect(api.put).toHaveBeenCalledWith('/plataforma/plano', { plano: 'essencial' }))
  })
})

describe('Pessoas', () => {
  it('lista com os rótulos da organização', async () => {
    api.get.mockImplementation(url => Promise.resolve({ data: url === '/pessoas'
      ? { total: 1, itens: [{ id: 3, nome: 'Ana Souza', situacao: 'ativo', categoria_nome: 'CLT', telefone: '11988887777' }] } : [] }))
    render(<MemoryRouter><PessoasLista /></MemoryRouter>)
    expect(await screen.findByRole('link', { name: 'Ana Souza' })).toHaveAttribute('href', '/pessoas/3')
    expect(screen.getByRole('heading', { name: 'Colaboradores' })).toBeInTheDocument()
    expect(screen.getByText('(11) 98888-7777')).toBeInTheDocument()
  })

  it('Meus documentos mostra o que falta e envia', async () => {
    api.get.mockResolvedValue({ data: {
      pessoa: { id: 1, nome: 'Joana', categoria: 'CLT' },
      requisitos: [{ tipo_id: 5, tipo: 'ASO', permite_envio: true, descricao: 'Exame admissional' },
        { tipo_id: 6, tipo: 'CTPS', permite_envio: true }],
      pendencias: [{ tipo_id: 5, tipo: 'ASO', motivo: 'recusado' }],
      documentos: [{ id: 9, tipo: 'ASO', situacao: 'recusado', motivo_recusa: 'Ilegível' }],
    } })
    api.post.mockResolvedValue({ data: {} })
    render(<MemoryRouter><MeusDocumentos /></MemoryRouter>)
    expect(await screen.findByText('Recusado — envie de novo')).toBeInTheDocument()
    expect(screen.getByText('Entregue')).toBeInTheDocument()
    expect(screen.getByText(/Ilegível/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Enviar' }))
    const arquivo = new File(['x'], 'aso.pdf', { type: 'application/pdf' })
    await userEvent.upload(screen.getByLabelText(/Arquivo/), arquivo)
    const botoes = screen.getAllByRole('button', { name: 'Enviar' })
    await userEvent.click(botoes.at(-1))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/pessoas/eu/documentos', expect.any(FormData)))
  })
})
