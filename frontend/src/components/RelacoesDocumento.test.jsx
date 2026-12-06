import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import RelacoesDocumento from './RelacoesDocumento'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } }
})

const TIPOS = [
  { tipo: 'substitui', rotulo: 'substitui', derivada: true, simetrica: false },
  { tipo: 'referencia', rotulo: 'referencia', derivada: false, simetrica: false },
  { tipo: 'depende_de', rotulo: 'depende de', derivada: false, simetrica: false },
]

const RELACOES = [
  { id: 1, tipo: 'depende_de', origem_id: 5, destino_id: 6, derivada: false, direcao: 'saida',
    rotulo: 'depende de', observacao: 'carga', documento: { id: 6, codigo: 'MC-001', titulo: 'Memória', revisao: 'A', status_documental: 'VIG' } },
  { id: null, tipo: 'substitui', origem_id: 5, destino_id: 4, derivada: true, direcao: 'saida',
    rotulo: 'substitui', observacao: null, documento: { id: 4, codigo: 'MD-000', titulo: 'Antigo', revisao: '0', status_documental: 'SUB' } },
]

const VINCULOS = [
  { id: 8, papel: 'datasheet', papel_rotulo: 'Folha de dados', ativo: { id: 9, tag: 'P-101', descricao: 'Bomba' } },
]

function respostas() {
  api.get.mockImplementation(url => {
    if (url === '/engenharia/documentos/5/relacoes') return Promise.resolve({ data: RELACOES })
    if (url === '/engenharia/documentos/5/ativos') return Promise.resolve({ data: VINCULOS })
    if (url === '/engenharia/relacoes/tipos') return Promise.resolve({ data: TIPOS })
    if (url === '/engenharia/ativos/catalogo') {
      return Promise.resolve({ data: { papeis: [{ valor: 'manual', rotulo: 'Manual' }, { valor: 'outro', rotulo: 'Outro' }] } })
    }
    if (url === '/engenharia/ativos') return Promise.resolve({ data: [{ id: 9, tag: 'P-101' }, { id: 10, tag: 'P-102' }] })
    if (url === '/documentos') return Promise.resolve({ data: { itens: [{ id: 7, codigo: 'DE-007', nome: 'Desenho' }] } })
    return Promise.resolve({ data: [] })
  })
}

function montar() {
  return render(<MemoryRouter><RelacoesDocumento documentoId={5} projetoId={7} /></MemoryRouter>)
}

describe('RelacoesDocumento', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    respostas()
  })

  it('lista relações; a derivada do ciclo de vida não tem remover', async () => {
    montar()
    expect(await screen.findByText('MC-001')).toHaveAttribute('href', '/documentos/6')
    expect(screen.getByText('substituído')).toBeInTheDocument()
    expect(screen.getByText('pelo ciclo de vida')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: /Remover relação/ })).toHaveLength(1)
    expect(screen.getByRole('link', { name: 'P-101' })).toHaveAttribute('href', '/ativos?ativo=9')
  })

  it('substituir pede confirmação antes de criar', async () => {
    api.post.mockResolvedValue({ data: {} })
    montar()
    await screen.findByText('MC-001')
    await userEvent.selectOptions(screen.getByLabelText('Tipo de relação'), 'substitui')
    await userEvent.type(screen.getByLabelText('Buscar documento'), 'De')
    await screen.findByRole('option', { name: 'DE-007 — Desenho' })
    await userEvent.selectOptions(screen.getByLabelText('Documento'), '7')
    await userEvent.click(screen.getByRole('button', { name: 'Relacionar' }))
    expect(api.post).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Substituir' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/engenharia/documentos/5/relacoes',
      { destino_id: 7, tipo: 'substitui', observacao: null }))
  })

  it('vincula o documento a um ativo com papel', async () => {
    api.post.mockResolvedValue({ data: {} })
    montar()
    await screen.findByText('MC-001')
    const form = screen.getByRole('button', { name: 'Vincular' }).closest('form')
    await within(form).findByRole('option', { name: 'P-102' })
    await userEvent.selectOptions(within(form).getByLabelText('Ativo'), '10')
    await userEvent.selectOptions(within(form).getByLabelText('Papel'), 'manual')
    await userEvent.click(within(form).getByRole('button', { name: 'Vincular' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/engenharia/documentos/5/ativos',
      { ativo_id: 10, papel: 'manual' }))
  })
})
