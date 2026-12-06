import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Comentarios from './Comentarios'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } }
})

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { id: 1, username: 'ana' }, logout: vi.fn(), isAdmin: false }),
}))

const COMENTARIOS = [
  {
    id: 1, documento_id: 5, revisao_id: 9, revisao_rotulo: '2', parent_id: null,
    usuario: { id: 2, username: 'bia' }, texto: 'Confere a cota, @ana',
    created_at: '2026-09-20T10:00:00Z', editado_em: null, excluido: false,
    codigo: 'C-001', disciplina_id: null, pagina: 3, item: '4.2.1',
    status: 'aberto', tecnico: true, resolvido: false,
    resolvido_por: null, resolvido_em: null, mencionados: ['ana'],
    respostas: [
      {
        id: 2, documento_id: 5, revisao_id: 9, revisao_rotulo: '2', parent_id: 1,
        usuario: { id: 1, username: 'ana' }, texto: 'Corrigido',
        created_at: '2026-09-20T11:00:00Z', excluido: false,
        status: 'aberto', tecnico: false, resolvido: false,
        mencionados: [], respostas: [],
      },
    ],
  },
]

function montar(props = {}) {
  return render(<Comentarios documentoId={5} revisoes={[{ id: 9, rotulo: '2' }]} {...props} />)
}

describe('Comentarios', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    api.get.mockResolvedValue({ data: COMENTARIOS })
    api.post.mockResolvedValue({ data: {} })
    api.put.mockResolvedValue({ data: {} })
    api.delete.mockResolvedValue({ data: {} })
  })

  it('mostra o comentário e a resposta aninhada', async () => {
    montar()
    expect(await screen.findByText(/Confere a cota/)).toBeInTheDocument()
    expect(screen.getByText('Corrigido')).toBeInTheDocument()
  })

  it('destaca a menção sem injetar HTML', async () => {
    montar()
    const mencao = await screen.findByText('@ana')
    expect(mencao.tagName).toBe('STRONG')
  })

  it('identifica o comentário técnico', async () => {
    montar()
    expect(await screen.findByText('técnico')).toBeInTheDocument()
    expect(screen.getByText('C-001')).toBeInTheDocument()
    expect(screen.getByText(/Página: 3/)).toBeInTheDocument()
  })

  it('envia comentário simples', async () => {
    montar()
    await screen.findByText(/Confere a cota/)

    await userEvent.type(screen.getByPlaceholderText(/Escreva um comentário/), 'Tudo certo')
    await userEvent.click(screen.getByRole('button', { name: 'Comentar' }))

    await waitFor(() => {
      expect(api.post).toHaveBeenCalledWith('/documentos/5/comentarios',
        { texto: 'Tudo certo' })
    })
  })

  it('envia comentário técnico com os campos da folha', async () => {
    montar()
    await screen.findByText(/Confere a cota/)

    await userEvent.type(screen.getByPlaceholderText(/Escreva um comentário/), 'Cota errada')
    await userEvent.click(screen.getByLabelText(/Comentário técnico/))
    await userEvent.type(screen.getByPlaceholderText(/Código/), 'C-9')
    await userEvent.type(screen.getByPlaceholderText('Página'), '7')
    await userEvent.click(screen.getByRole('button', { name: 'Comentar' }))

    await waitFor(() => {
      expect(api.post).toHaveBeenCalledWith('/documentos/5/comentarios',
        { texto: 'Cota errada', codigo: 'C-9', pagina: 7 })
    })
  })

  it('responder envia parent_id', async () => {
    montar()
    await screen.findByText(/Confere a cota/)

    await userEvent.click(screen.getByRole('button', { name: 'Responder' }))
    await userEvent.type(screen.getByPlaceholderText(/Escreva um comentário/), 'ok')
    await userEvent.click(screen.getByRole('button', { name: 'Responder', selector: 'button.btn-primary' }))

    await waitFor(() => {
      expect(api.post).toHaveBeenCalledWith('/documentos/5/comentarios',
        { texto: 'ok', parent_id: 1 })
    })
  })

  it('só oferece remover o próprio comentário', async () => {
    montar()
    await screen.findByText(/Confere a cota/)
    // O de 'bia' não é meu; a resposta de 'ana' é.
    expect(screen.getAllByRole('button', { name: 'Remover' })).toHaveLength(1)
  })

  it('filtra só pendentes', async () => {
    montar()
    await screen.findByText(/Confere a cota/)
    await userEvent.click(screen.getByLabelText(/Só pendentes/))

    await waitFor(() => {
      expect(api.get).toHaveBeenCalledWith('/documentos/5/comentarios',
        { params: { apenas_pendentes: true } })
    })
  })

  it('resolve um comentário', async () => {
    montar()
    await screen.findByText(/Confere a cota/)
    await userEvent.click(screen.getByRole('button', { name: 'Resolver' }))

    await waitFor(() => {
      expect(api.put).toHaveBeenCalledWith('/comentarios/1', { resolvido: true })
    })
  })
})
