import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import CicloDocumento from './CicloDocumento'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn() } }
})

function montar(ciclo) {
  api.get.mockResolvedValue({ data: ciclo })
  return render(<MemoryRouter><CicloDocumento documentoId={4} onMudou={vi.fn()} /></MemoryRouter>)
}

const VIGENTE = { documento_id: 4, status_documental: 'VIG', rotulo: 'vigente', vigente: true,
                  substituido_por: null, substitui: [] }

beforeEach(() => {
  vi.clearAllMocks()
  api.post.mockResolvedValue({ data: {} })
})

describe('CicloDocumento', () => {
  it('vigente não mostra faixa', async () => {
    montar(VIGENTE)
    await screen.findByText('Alterar status documental')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('substituído mostra a faixa com link para o substituto', async () => {
    montar({ ...VIGENTE, status_documental: 'SUB', rotulo: 'substituído', vigente: false,
             motivo: 'revisão geral', substituido_por: { id: 9, codigo: 'DEFAULT-MEC-009', titulo: 'Novo' } })
    const faixa = await screen.findByRole('alert')
    expect(faixa).toHaveTextContent('Documento SUBSTITUÍDO')
    expect(faixa).toHaveTextContent('Motivo: revisão geral')
    expect(screen.getByRole('link', { name: /DEFAULT-MEC-009/ })).toHaveAttribute('href', '/documentos/9')
  })

  it('lista quem este documento substitui', async () => {
    montar({ ...VIGENTE, substitui: [{ id: 2, codigo: 'DEFAULT-MEC-002' }] })
    expect(await screen.findByRole('link', { name: 'DEFAULT-MEC-002' })).toBeInTheDocument()
  })

  it('substituir pede o id do substituto', async () => {
    montar(VIGENTE)
    await userEvent.click(await screen.findByText('Alterar status documental'))
    await userEvent.selectOptions(screen.getByLabelText('Novo status'), 'SUB')
    await userEvent.type(screen.getByLabelText('ID do documento substituto'), '9')
    await userEvent.click(screen.getByRole('button', { name: 'Aplicar' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/documentos/4/ciclo',
      { status: 'SUB', motivo: null, substituido_por_id: 9 }))
  })

  it('mostra a recusa do servidor', async () => {
    api.post.mockRejectedValue({ response: { data: { detail: 'Informe o motivo da mudança de status' } } })
    montar(VIGENTE)
    await userEvent.click(await screen.findByText('Alterar status documental'))
    await userEvent.click(screen.getByRole('button', { name: 'Aplicar' }))
    expect(await screen.findByText('Informe o motivo da mudança de status')).toBeInTheDocument()
  })
})
