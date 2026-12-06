import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AdminCodificacao from './AdminCodificacao'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } }
})

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { username: 'admin', role: 'admin' }, logout: vi.fn(), isAdmin: true }),
}))

const PLACEHOLDERS = {
  placeholders: ['ano', 'disciplina', 'empresa', 'projeto', 'seq', 'tipo'],
  exemplo: '{empresa}-{disciplina}-{projeto}-{tipo}-{seq}',
}

const TEMPLATES = [
  {
    id: 1, nome: 'Padrão', template: '{empresa}-{projeto}-{seq}',
    escopo: 'global', escopo_id: null, tamanho_sequencial: 5, ativo: true, sistema: false,
  },
]

const CONTADORES = [
  { id: 7, chave: 'DEFAULT-PONTE-#', valor: 42, atualizado_em: null, observacao: null },
]

function respostas() {
  api.get.mockImplementation(url => {
    if (url === '/codificacao/placeholders') return Promise.resolve({ data: PLACEHOLDERS })
    if (url === '/codificacao/templates') return Promise.resolve({ data: TEMPLATES })
    if (url === '/codificacao/contadores') return Promise.resolve({ data: CONTADORES })
    return Promise.resolve({ data: [] })
  })
}

function montar() {
  return render(<MemoryRouter><AdminCodificacao /></MemoryRouter>)
}

describe('AdminCodificacao', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    respostas()
  })

  it('monta a ajuda a partir dos placeholders do backend', async () => {
    montar()
    for (const p of PLACEHOLDERS.placeholders) {
      expect(await screen.findByRole('button', { name: `{${p}}` })).toBeInTheDocument()
    }
  })

  it('pré-preenche o template com o exemplo do backend', async () => {
    montar()
    await waitFor(() => {
      expect(screen.getByDisplayValue(PLACEHOLDERS.exemplo)).toBeInTheDocument()
    })
  })

  it('clicar num placeholder acrescenta ao template', async () => {
    montar()
    await screen.findByRole('button', { name: '{ano}' })
    await userEvent.click(screen.getByRole('button', { name: '{ano}' }))
    expect(screen.getByDisplayValue(`${PLACEHOLDERS.exemplo}{ano}`)).toBeInTheDocument()
  })

  it('esconde o seletor de recurso quando o escopo é global', async () => {
    montar()
    await screen.findByRole('button', { name: '{seq}' })
    // Só o select de escopo existe; o de recurso aparece nos outros escopos.
    const selects = screen.getAllByRole('combobox')
    expect(selects).toHaveLength(1)
  })

  it('avisa quando não há template configurado', async () => {
    api.get.mockImplementation(url => {
      if (url === '/codificacao/placeholders') return Promise.resolve({ data: PLACEHOLDERS })
      return Promise.resolve({ data: [] })
    })
    montar()
    expect(await screen.findByText(/código provisório/)).toBeInTheDocument()
  })

  it('lista os contadores com o último número emitido', async () => {
    montar()
    await userEvent.click(await screen.findByRole('button', { name: /Contadores/ }))
    const tabela = within(await screen.findByRole('table'))
    expect(await tabela.findByText('DEFAULT-PONTE-#')).toBeInTheDocument()
    expect(tabela.getByText('42')).toBeInTheDocument()
  })

  it('ajusta o contador enviando o novo valor', async () => {
    api.put.mockResolvedValue({ data: {} })
    montar()
    await userEvent.click(await screen.findByRole('button', { name: /Contadores/ }))
    await userEvent.click(await screen.findByRole('button', { name: 'Ajustar' }))

    const campo = screen.getByDisplayValue('42')
    await userEvent.clear(campo)
    await userEvent.type(campo, '847')
    await userEvent.click(screen.getByRole('button', { name: 'Salvar' }))

    await waitFor(() => {
      expect(api.put).toHaveBeenCalledWith('/codificacao/contadores/7', {
        valor: 847, observacao: null,
      })
    })
  })
})
