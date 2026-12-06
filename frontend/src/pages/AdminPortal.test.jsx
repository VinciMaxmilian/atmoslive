import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AdminPortal from './AdminPortal'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } }
})

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { username: 'admin1', role: 'admin' }, logout: vi.fn(), isAdmin: true }),
}))

vi.mock('../contexts/PortalContext', () => ({
  usePortal: () => ({ portal: null, externo: false, carregando: false }),
  PortalProvider: ({ children }) => children,
}))

const ORGS = [
  { id: 1, nome: 'Construtora X', tipo: 'fornecedor', ativo: true,
    total_projetos: 1, total_usuarios: 2 },
  { id: 2, nome: 'Cliente Y', tipo: 'cliente', ativo: false,
    total_projetos: 0, total_usuarios: 0 },
]

const ACESSOS = [
  { id: 7, organizacao_id: 1, projeto_id: 1, projeto_nome: 'Ponte',
    perfil_id: null, perfil_nome: null, ativo: true },
]

const USUARIOS = [
  { id: 30, username: 'fornec1', email: 'f@fora.com', is_active: true },
]

function respostas() {
  api.get.mockImplementation(url => {
    if (url === '/portal/organizacoes') return Promise.resolve({ data: ORGS })
    if (url === '/portal/organizacoes/1/acessos') return Promise.resolve({ data: ACESSOS })
    if (url === '/portal/organizacoes/1/usuarios') return Promise.resolve({ data: USUARIOS })
    if (url === '/hierarquia/projetos') {
      return Promise.resolve({ data: [{ id: 1, nome: 'Ponte' }, { id: 2, nome: 'Subestação' }] })
    }
    if (url === '/permissoes/perfis') {
      return Promise.resolve({ data: [{ id: 5, nome: 'consulta' }, { id: 6, nome: 'aprovador' }] })
    }
    return Promise.resolve({ data: [] })
  })
}

function montar() {
  return render(<MemoryRouter><AdminPortal /></MemoryRouter>)
}

describe('AdminPortal', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    respostas()
  })

  it('lista as organizações com contagem de projetos e usuários', async () => {
    montar()
    const linha = (await screen.findByText('Construtora X')).closest('tr')
    expect(within(linha).getByText('Fornecedor')).toBeInTheDocument()
    expect(within(linha).getByText('Ativa')).toBeInTheDocument()
    expect(screen.getByText('Desativada')).toBeInTheDocument()
  })

  it('cria organização', async () => {
    api.post.mockResolvedValue({ data: {} })
    montar()
    await screen.findByText('Construtora X')

    await userEvent.type(screen.getByPlaceholderText('Nome'), 'Projetista Z')
    await userEvent.click(screen.getByRole('button', { name: 'Criar' }))

    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/portal/organizacoes',
      expect.objectContaining({ nome: 'Projetista Z', tipo: 'fornecedor' })))
  })

  it('desativar corta o acesso de todos e a tela diz isso', async () => {
    api.put.mockResolvedValue({ data: {} })
    montar()
    const linha = (await screen.findByText('Construtora X')).closest('tr')

    await userEvent.click(within(linha).getByRole('button', { name: 'Desativar' }))

    await waitFor(() => expect(api.put).toHaveBeenCalledWith('/portal/organizacoes/1',
      { ativo: false }))
    expect(await screen.findByText(/param de valer/)).toBeInTheDocument()
  })

  it('abre o detalhe e mostra os projetos liberados', async () => {
    montar()
    const linha = (await screen.findByText('Construtora X')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Gerir' }))

    expect(await screen.findByText('Projetos liberados')).toBeInTheDocument()
    // Acesso sem perfil configurado mostra que cai no padrão do tipo.
    expect(screen.getByText('padrão (fornecedor)')).toBeInTheDocument()
    expect(screen.getByText('fornec1')).toBeInTheDocument()
  })

  it('libera projeto com o perfil escolhido', async () => {
    api.post.mockResolvedValue({ data: {} })
    montar()
    const linha = (await screen.findByText('Construtora X')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Gerir' }))
    await screen.findByText('Projetos liberados')

    await userEvent.selectOptions(screen.getByDisplayValue('Projeto…'), '2')
    await userEvent.selectOptions(
      screen.getByDisplayValue('Perfil padrão (fornecedor)'), '6',
    )
    await userEvent.click(screen.getByRole('button', { name: 'Liberar' }))

    await waitFor(() => expect(api.post).toHaveBeenCalledWith(
      '/portal/organizacoes/1/acessos',
      { projeto_id: 2, perfil_id: 6, ativo: true },
    ))
  })

  it('revogar acesso avisa que o registro fica no histórico', async () => {
    api.delete.mockResolvedValue({ data: { ok: true } })
    montar()
    const linha = (await screen.findByText('Construtora X')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Gerir' }))
    await screen.findByText('Projetos liberados')

    await userEvent.click(screen.getByRole('button', { name: 'Revogar' }))

    await waitFor(() => expect(api.delete).toHaveBeenCalledWith(
      '/portal/organizacoes/1/acessos/7'))
    expect(await screen.findByText(/histórico/)).toBeInTheDocument()
  })

  it('desvincular usuário avisa que ele também é desativado', async () => {
    api.delete.mockResolvedValue({ data: { ok: true } })
    montar()
    const linha = (await screen.findByText('Construtora X')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Gerir' }))
    await screen.findByText('fornec1')

    await userEvent.click(screen.getByRole('button', { name: 'Desvincular' }))

    await waitFor(() => expect(api.delete).toHaveBeenCalledWith(
      '/portal/organizacoes/1/usuarios/30'))
    expect(await screen.findByText(/desativado/)).toBeInTheDocument()
  })
})
