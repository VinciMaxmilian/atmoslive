import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AdminSLA from './AdminSLA'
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

const ATIVIDADES = [
  { id: 1, nome: 'Elaboração', fluxo_id: 1, prazo_horas: 24, aviso_antecedencia_horas: 4 },
  { id: 2, nome: 'Aprovação', fluxo_id: 1, prazo_horas: null, aviso_antecedencia_horas: null },
]

const DEGRAUS = [
  { id: 9, atividade_id: 1, apos_horas: 2, destino: 'responsavel_atividade', ativo: true },
  { id: 10, atividade_id: 1, apos_horas: 24, destino: 'usuario', usuario_id: 5, ativo: true },
]

function respostas(degraus = DEGRAUS) {
  api.get.mockImplementation(url => {
    if (url === '/workflow/atividades') return Promise.resolve({ data: ATIVIDADES })
    if (url === '/workflow/fluxos') {
      return Promise.resolve({ data: [{ id: 1, numero: 0, nome: 'Padrão' }] })
    }
    if (url === '/workflow/atividades/1/escalonamentos') {
      return Promise.resolve({ data: degraus })
    }
    if (url === '/usuarios') {
      return Promise.resolve({ data: [{ id: 5, username: 'coord' }] })
    }
    return Promise.resolve({ data: [] })
  })
}

function montar() {
  return render(<MemoryRouter><AdminSLA /></MemoryRouter>)
}

describe('AdminSLA', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    respostas()
  })

  it('lista as atividades com o prazo atual', async () => {
    montar()
    const linha = (await screen.findByText('Elaboração')).closest('tr')
    expect(within(linha).getByLabelText('Prazo de Elaboração')).toHaveValue(24)
  })

  it('não oferece escalonamento para atividade sem prazo', async () => {
    montar()
    const linha = (await screen.findByText('Aprovação')).closest('tr')
    expect(within(linha).getByText('defina um prazo')).toBeInTheDocument()
    expect(within(linha).queryByRole('button', { name: 'Configurar' })).not.toBeInTheDocument()
  })

  it('salva o prazo da atividade', async () => {
    api.put.mockResolvedValue({ data: {} })
    montar()
    const linha = (await screen.findByText('Elaboração')).closest('tr')

    // `fireEvent.change` e não `userEvent.type`: digitar "48" num input
    // controlado gera dois renders, e sob carga a asserção chegava a ver
    // apenas o "4" — o teste ficava intermitente. Aqui o valor entra de uma vez.
    const campo = within(linha).getByLabelText('Prazo de Elaboração')
    fireEvent.change(campo, { target: { value: '48' } })
    await userEvent.click(within(linha).getByRole('button', { name: 'Salvar' }))

    await waitFor(() => expect(api.put).toHaveBeenCalledWith('/workflow/atividades/1',
      { prazo_horas: 48, aviso_antecedencia_horas: 4 }))
  })

  it('mostra os degraus numerados, do mais cedo para o mais tarde', async () => {
    montar()
    const linha = (await screen.findByText('Elaboração')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Configurar' }))

    expect(await screen.findByText(/degrau 1/)).toBeInTheDocument()
    expect(screen.getByText(/degrau 2/)).toBeInTheDocument()
  })

  it('avisa quando não há degrau: o atraso não notifica ninguém', async () => {
    respostas([])
    montar()
    const linha = (await screen.findByText('Elaboração')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Configurar' }))

    expect(await screen.findByText(/não será notificado a ninguém/)).toBeInTheDocument()
  })

  it('pede o alvo só quando o destino exige', async () => {
    montar()
    const linha = (await screen.findByText('Elaboração')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Configurar' }))
    await screen.findByText(/degrau 1/)

    expect(screen.queryByLabelText('Quem recebe')).not.toBeInTheDocument()
    await userEvent.selectOptions(screen.getByLabelText('Destino do aviso'), 'usuario')
    expect(screen.getByLabelText('Quem recebe')).toBeInTheDocument()
  })

  it('adiciona degrau com o alvo escolhido', async () => {
    api.post.mockResolvedValue({ data: {} })
    montar()
    const linha = (await screen.findByText('Elaboração')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Configurar' }))
    await screen.findByText(/degrau 1/)

    // Mesma razão do teste acima: valor de uma vez, sem render intermediário.
    fireEvent.change(screen.getByLabelText('Horas de atraso'),
                     { target: { value: '48' } })
    await userEvent.selectOptions(screen.getByLabelText('Destino do aviso'), 'usuario')
    await userEvent.selectOptions(screen.getByLabelText('Quem recebe'), '5')
    await userEvent.click(screen.getByRole('button', { name: 'Adicionar degrau' }))

    await waitFor(() => expect(api.post).toHaveBeenCalledWith(
      '/workflow/atividades/1/escalonamentos',
      { apos_horas: 48, destino: 'usuario', usuario_id: 5, ativo: true },
    ))
  })

  it('remove degrau', async () => {
    api.delete.mockResolvedValue({ data: { ok: true } })
    montar()
    const linha = (await screen.findByText('Elaboração')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Configurar' }))
    await screen.findByText(/degrau 1/)

    await userEvent.click(screen.getAllByRole('button', { name: 'Remover' })[0])
    await waitFor(() => expect(api.delete).toHaveBeenCalledWith('/workflow/escalonamentos/9'))
  })
})
