import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AdminDistribuicao from './AdminDistribuicao'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } }
})

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { username: 'admin', role: 'admin' }, logout: vi.fn(), isAdmin: true }),
}))

vi.mock('../contexts/PortalContext', () => ({
  usePortal: () => ({ portal: null, externo: false, carregando: false }),
  PortalProvider: ({ children }) => children,
}))

const REGRAS = [
  { id: 1, projeto_id: null, disciplina_id: 2, disciplina: 'Mecânica',
    tipo_documental_id: null, tipo_documental: null,
    destinatario_tipo: 'grupo', destinatario_id: 5, destinatario: 'Eng. Mecânica',
    finalidade: 'Aprovação', ativo: true, total_usuarios: 3 },
  { id: 2, projeto_id: null, disciplina_id: null, disciplina: null,
    tipo_documental_id: null, tipo_documental: null,
    destinatario_tipo: 'grupo', destinatario_id: 6, destinatario: 'Vazio',
    finalidade: null, ativo: true, total_usuarios: 0 },
]

function respostas({ herdada = false, regras = REGRAS } = {}) {
  api.get.mockImplementation((url, config) => {
    if (url === '/distribuicao/regras') {
      const projeto = config?.params?.projeto_id
      return Promise.resolve({ data: { projeto_id: projeto ?? null, herdada: projeto ? herdada : false, regras } })
    }
    if (url === '/hierarquia/projetos') return Promise.resolve({ data: [{ id: 7, nome: 'Ponte' }] })
    if (url === '/taxonomias/disciplina/itens') {
      return Promise.resolve({ data: [{ id: 2, nome: 'Mecânica', caminho: 'Mecânica' }] })
    }
    if (url === '/permissoes/grupos') {
      return Promise.resolve({ data: [{ id: 5, nome: 'Eng. Mecânica' }] })
    }
    if (url === '/usuarios') return Promise.resolve({ data: [{ id: 3, username: 'caio' }] })
    return Promise.resolve({ data: [] })
  })
}

function montar() {
  return render(<MemoryRouter><AdminDistribuicao /></MemoryRouter>)
}

beforeEach(() => {
  vi.clearAllMocks()
  respostas()
})

describe('AdminDistribuicao', () => {
  it('lista a matriz com critério vazio como "qualquer"', async () => {
    montar()
    const linha = (await screen.findByText('Eng. Mecânica', { selector: 'strong' })).closest('tr')
    expect(within(linha).getByText('Mecânica')).toBeInTheDocument()
    expect(within(linha).getByText('qualquer')).toBeInTheDocument()
  })

  it('destaca linha que não entrega a ninguém', async () => {
    montar()
    const linha = (await screen.findByText('Vazio')).closest('tr')
    expect(within(linha).getByTitle('Esta linha não entrega a ninguém')).toBeInTheDocument()
  })

  it('adiciona linha no escopo do projeto escolhido', async () => {
    api.post.mockResolvedValue({ data: {} })
    montar()
    await screen.findByText('Vazio')

    await userEvent.selectOptions(screen.getByLabelText('Escopo da matriz'), '7')
    await userEvent.selectOptions(screen.getByLabelText('Disciplina'), '2')
    await waitFor(() => expect(within(screen.getByLabelText('Destinatário'))
      .getByText('Eng. Mecânica')).toBeInTheDocument())
    await userEvent.selectOptions(screen.getByLabelText('Destinatário'), '5')
    await userEvent.click(screen.getByRole('button', { name: 'Adicionar' }))

    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/distribuicao/regras', {
      projeto_id: 7, disciplina_id: 2, tipo_documental_id: null,
      destinatario_tipo: 'grupo', destinatario_id: 5, finalidade_id: null,
    }))
  })

  it('trocar o tipo de destinatário troca a lista de alvos', async () => {
    montar()
    await screen.findByText('Vazio')
    await userEvent.selectOptions(screen.getByLabelText('Tipo de destinatário'), 'usuario')
    await waitFor(() => expect(within(screen.getByLabelText('Destinatário'))
      .getByText('caio')).toBeInTheDocument())
  })

  it('matriz herdada da global fica só leitura e explica a substituição', async () => {
    respostas({ herdada: true })
    montar()
    await screen.findByText('Vazio')
    await userEvent.selectOptions(screen.getByLabelText('Escopo da matriz'), '7')

    expect(await screen.findByText(/não tem matriz própria/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Desativar' })).not.toBeInTheDocument()
  })

  it('linha própria inativa segue editável mesmo com a global herdada', async () => {
    const propriaInativa = { ...REGRAS[1], id: 9, projeto_id: 7, destinatario: 'Antigo',
                             ativo: false }
    respostas({ herdada: true, regras: [REGRAS[0], propriaInativa] })
    montar()
    await screen.findByText('Antigo')
    await userEvent.selectOptions(screen.getByLabelText('Escopo da matriz'), '7')
    await screen.findByText(/não tem matriz própria/)

    const global = screen.getByText('Eng. Mecânica', { selector: 'strong' }).closest('tr')
    expect(within(global).queryByRole('button')).not.toBeInTheDocument()
    const propria = screen.getByText('Antigo').closest('tr')
    expect(within(propria).getByRole('button', { name: 'Reativar' })).toBeInTheDocument()
  })

  it('excluir pede confirmação', async () => {
    api.delete.mockResolvedValue({ data: { ok: true } })
    montar()
    await userEvent.click(await screen.findByRole('button', { name: 'Excluir linha de Vazio' }))
    expect(api.delete).not.toHaveBeenCalled()

    const modal = screen.getByText('Excluir linha da matriz').closest('.modal')
    await userEvent.click(within(modal).getByRole('button', { name: 'Excluir' }))
    await waitFor(() => expect(api.delete).toHaveBeenCalledWith('/distribuicao/regras/2'))
  })
})
