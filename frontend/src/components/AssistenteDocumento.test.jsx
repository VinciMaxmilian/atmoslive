import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AssistenteDocumento from './AssistenteDocumento'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } }
})

const REVISOES = [
  { id: 1, indice: 0, rotulo: 'A' },
  { id: 2, indice: 1, rotulo: 'B' },
]

const SUGESTAO = { id: 5, campo: 'disciplina', rotulo: 'Mecânica', confianca: 0.82,
                   justificativa: 'cita bomba e vazão', status: 'pendente', aplicavel: true }

function respostas({ status = { disponivel: true }, sugestoes = [SUGESTAO] } = {}) {
  api.get.mockImplementation(url => {
    if (url === '/ia/status') return Promise.resolve({ data: status })
    if (url === '/documentos/9/revisoes') return Promise.resolve({ data: REVISOES })
    if (url === '/ia/documentos/9/sugestoes') return Promise.resolve({ data: sugestoes })
    return Promise.resolve({ data: [] })
  })
}

function montar(props = {}) {
  return render(<MemoryRouter><AssistenteDocumento documentoId={9} podeDecidir {...props} /></MemoryRouter>)
}

describe('AssistenteDocumento', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    respostas()
  })

  it('IA indisponível: só o aviso', async () => {
    respostas({ status: { disponivel: false, motivo: 'IA desativada.' } })
    montar()
    expect(await screen.findByText(/IA desativada/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Resumir documento' })).not.toBeInTheDocument()
  })

  it('mostra a sugestão com confiança e aplica com decisão explícita', async () => {
    api.post.mockResolvedValue({ data: {} })
    montar()
    const linha = (await screen.findByText('Mecânica')).closest('tr')
    expect(within(linha).getByText('82%')).toBeInTheDocument()
    await userEvent.click(within(linha).getByRole('button', { name: 'Aplicar' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/ia/sugestoes/5/decisao', { aceitar: true }))
  })

  it('sem poder decidir, a sugestão fica só como pendente', async () => {
    montar({ podeDecidir: false })
    const linha = (await screen.findByText('Mecânica')).closest('tr')
    expect(within(linha).queryByRole('button', { name: 'Aplicar' })).not.toBeInTheDocument()
    expect(within(linha).getByText('pendente')).toBeInTheDocument()
  })

  it('compara as duas últimas revisões e lista as mudanças referenciadas', async () => {
    api.post.mockResolvedValue({ data: {
      revisao_a: 'A', revisao_b: 'B', resposta: 'Alterada a vazão [M1].',
      totais: { adicionado: 0, removido: 0, alterado: 1 },
      itens: [{ ref: 'M1', tipo: 'alterado', arquivo_b: 'mem.pdf', linha_b: 3,
                de: 'vazão 40', para: 'vazão 50', citada: true }],
    } })
    montar()
    await userEvent.click(await screen.findByRole('button', { name: 'Resumir mudanças' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/ia/documentos/9/comparar',
      { revisao_a: 0, revisao_b: 1 }))
    expect((await screen.findByText(/Alterada a vazão/)).closest('p'))
      .toHaveTextContent('Alterada a vazão M1.')
  })

  it('pergunta presa ao documento', async () => {
    api.post.mockResolvedValue({ data: { tipo: 'sem_referencia', resposta: 'Não encontrei.', fontes: [] } })
    montar()
    await userEvent.type(await screen.findByLabelText('Pergunta sobre este documento'), 'Qual a pressão?')
    await userEvent.click(screen.getByRole('button', { name: 'Perguntar' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/ia/chat',
      { pergunta: 'Qual a pressão?', documento_id: 9 }))
    expect(await screen.findByText('Não encontrei.')).toBeInTheDocument()
  })
})
