import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import CopiasControladas from './CopiasControladas'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn() }, baixarDe: vi.fn(() => Promise.resolve()) }
})

const COPIAS = [
  { id: 1, numero: 1, detentor: 'Canteiro', revisao_id: 10, revisao: 'A', revisao_atual: 'B',
    desatualizada: true, status: 'ativa' },
  { id: 2, numero: 2, detentor: 'Cliente X', revisao_id: 11, revisao: 'B', revisao_atual: 'B',
    desatualizada: false, status: 'ativa' },
  { id: 3, numero: 3, detentor: 'Arquivo morto', revisao_id: 10, revisao: 'A', revisao_atual: 'B',
    desatualizada: false, status: 'recolhida' },
]

const ARQUIVOS = [
  { id: 100, arquivo_nome: 'memorial_A.pdf', revisao_id: 10 },
  { id: 101, arquivo_nome: 'memorial_B.pdf', revisao_id: 11 },
  { id: 102, arquivo_nome: 'planta_B.dwg', revisao_id: 11 },
]

beforeEach(() => {
  vi.clearAllMocks()
  api.get.mockResolvedValue({ data: COPIAS })
  api.post.mockResolvedValue({ data: {} })
})

describe('CopiasControladas', () => {
  it('mostra situação: desatualizada, em dia, recolhida', async () => {
    render(<CopiasControladas documentoId={9} arquivos={ARQUIVOS} />)
    expect(within((await screen.findByText('Canteiro')).closest('tr')).getByText('desatualizada')).toBeInTheDocument()
    expect(within(screen.getByText('Cliente X').closest('tr')).getByText('em dia')).toBeInTheDocument()
    expect(within(screen.getByText('Arquivo morto').closest('tr')).getByText('recolhida')).toBeInTheDocument()
  })

  it('desatualizada oferece substituir', async () => {
    render(<CopiasControladas documentoId={9} arquivos={ARQUIVOS} />)
    const linha = (await screen.findByText('Canteiro')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Substituir' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/copias-controladas/1/atualizar'))
  })

  it('só oferece arquivos da revisão da cópia, e só os carimbáveis', async () => {
    const { baixarDe } = await import('../api')
    render(<CopiasControladas documentoId={9} arquivos={ARQUIVOS} />)
    const linha = (await screen.findByText('Cliente X')).closest('tr')
    expect(within(linha).queryByText(/memorial_A/)).not.toBeInTheDocument()
    expect(within(linha).queryByText(/planta_B/)).not.toBeInTheDocument()
    await userEvent.click(within(linha).getByRole('button', { name: '↓ memorial_B.pdf' }))
    expect(baixarDe).toHaveBeenCalledWith('/copias-controladas/2/arquivos/101', 'memorial_B.pdf')
  })

  it('recolhida não tem ações', async () => {
    render(<CopiasControladas documentoId={9} arquivos={ARQUIVOS} />)
    const linha = (await screen.findByText('Arquivo morto')).closest('tr')
    expect(within(linha).queryByRole('button')).not.toBeInTheDocument()
  })

  it('emite cópia com detentor', async () => {
    render(<CopiasControladas documentoId={9} arquivos={ARQUIVOS} />)
    await screen.findByText('Canteiro')
    await userEvent.type(screen.getByLabelText('Detentor da cópia'), 'Sala técnica')
    await userEvent.click(screen.getByRole('button', { name: 'Emitir cópia controlada' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/documentos/9/copias-controladas',
      { detentor: 'Sala técnica' }))
  })
})
