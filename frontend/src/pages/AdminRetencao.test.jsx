import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AdminRetencao from './AdminRetencao'
import AdminLixeira from './AdminLixeira'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn() } }
})

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { username: 'admin', role: 'admin' }, logout: vi.fn(), isAdmin: true }),
}))

vi.mock('../contexts/PortalContext', () => ({
  usePortal: () => ({ portal: null, externo: false, carregando: false }),
  PortalProvider: ({ children }) => children,
}))

const PENDENCIA = { id: 3, documento_id: 9, codigo: 'DEFAULT-REL-009', titulo: 'Relatório 2019',
                    politica: 'Relatórios — 5 anos', vence_em: '2025-01-01', destino: 'eliminar',
                    status: 'pendente' }

beforeEach(() => {
  vi.clearAllMocks()
  api.get.mockImplementation(url => {
    if (url === '/retencao/politicas') {
      return Promise.resolve({ data: [{ id: 1, nome: 'Relatórios — 5 anos', prazo_meses: 60,
        destino: 'eliminar', ativo: true }] })
    }
    if (url === '/retencao/pendencias') return Promise.resolve({ data: [PENDENCIA] })
    if (url === '/lixeira/documentos') {
      return Promise.resolve({ data: [{ id: 9, codigo: 'DEFAULT-REL-009', titulo: 'Relatório 2019',
        projeto: 'Ponte', excluido_em: '2026-09-30T10:00:00', excluido_por: 'ana',
        motivo_exclusao: 'Retenção — prazo cumprido' }] })
    }
    return Promise.resolve({ data: [] })
  })
  api.post.mockResolvedValue({ data: { pendencias_criadas: 0 } })
})

function montar(Comp) {
  return render(<MemoryRouter><Comp /></MemoryRouter>)
}

describe('AdminRetencao', () => {
  it('varrer avisa que nada foi eliminado', async () => {
    montar(AdminRetencao)
    await userEvent.click(await screen.findByRole('button', { name: 'Varrer agora' }))
    expect(await screen.findByText(/Nada foi eliminado/)).toBeInTheDocument()
  })

  it('decidir sugere o destino da política e exige justificativa', async () => {
    montar(AdminRetencao)
    const linha = (await screen.findByText('DEFAULT-REL-009')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Decidir' }))
    expect(screen.getByLabelText('Decisão')).toHaveValue('eliminar')
    await userEvent.type(screen.getByLabelText('Justificativa'), 'prazo legal cumprido')
    await userEvent.click(screen.getByRole('button', { name: 'Registrar decisão' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/retencao/pendencias/3/decidir', {
      decisao: 'eliminar', justificativa: 'prazo legal cumprido', nova_avaliacao_em: null,
    }))
  })

  it('manter pede a data da nova avaliação', async () => {
    montar(AdminRetencao)
    const linha = (await screen.findByText('DEFAULT-REL-009')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Decidir' }))
    await userEvent.selectOptions(screen.getByLabelText('Decisão'), 'manter')
    expect(screen.getByLabelText('Nova avaliação em')).toBeRequired()
  })
})

describe('AdminLixeira', () => {
  it('lista com motivo e restaura', async () => {
    montar(AdminLixeira)
    const linha = (await screen.findByText('DEFAULT-REL-009')).closest('tr')
    expect(within(linha).getByText('Retenção — prazo cumprido')).toBeInTheDocument()
    await userEvent.click(within(linha).getByRole('button', { name: 'Restaurar' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/lixeira/documentos/9/restaurar'))
  })
})
