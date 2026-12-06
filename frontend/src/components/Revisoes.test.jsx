import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Revisoes from './Revisoes'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), put: vi.fn() } }
})

const REVISOES = [
  { id: 1, indice: 0, rotulo: 'A', status: 'obsoleta' },
  { id: 2, indice: 1, rotulo: 'B', status: 'emitida' },
]

const METADADOS = {
  revisao_a: REVISOES[0], revisao_b: REVISOES[1],
  diferencas: [{ campo: 'rotulo', de: 'A', para: 'B' }],
  arquivos_adicionados: [], arquivos_removidos: [], arquivos_alterados: ['m.pdf'],
  arquivos_inalterados: [],
}

const CONTEUDO = {
  revisao_a: 'A', revisao_b: 'B', sem_par_a: [], sem_par_b: ['foto.png'],
  pares: [
    { arquivo_a: 'm_revA.pdf', arquivo_b: 'm_revB.pdf', arquivo_a_id: 1, arquivo_b_id: 2,
      situacao: 'alterado', linhas_adicionadas: 2, linhas_removidas: 1,
      paginas_a: 3, paginas_b: 4, trechos_omitidos: 0,
      trechos: [{ tipo: 'alterado', linha_a: 2, linha_b: 2, de: ['Vazao 100'], para: ['Vazao 120', 'Selo duplo'] }] },
    { arquivo_a: 'x.pdf', arquivo_b: 'x.pdf', arquivo_a_id: 3, arquivo_b_id: 4,
      situacao: 'sem_texto', sem_texto: ['x.pdf'], trechos: [] },
  ],
}

beforeEach(() => {
  vi.clearAllMocks()
  api.get.mockImplementation(url => {
    if (url.endsWith('/revisoes')) return Promise.resolve({ data: REVISOES })
    if (url.endsWith('/comparar')) return Promise.resolve({ data: METADADOS })
    if (url.endsWith('/comparar/conteudo')) return Promise.resolve({ data: CONTEUDO })
    return Promise.resolve({ data: [] })
  })
})

async function comparar() {
  render(<Revisoes documentoId={9} onMudou={vi.fn()} />)
  const [de, para] = await screen.findAllByRole('combobox')
  await userEvent.selectOptions(de, '0')
  await userEvent.selectOptions(para, '1')
  await userEvent.click(screen.getByRole('button', { name: 'Comparar' }))
}

describe('Revisoes — comparação de conteúdo', () => {
  it('mostra linhas removidas e adicionadas do texto', async () => {
    await comparar()
    const secao = await screen.findByLabelText('Diferenças no conteúdo')
    expect(within(secao).getByText('− Vazao 100')).toBeInTheDocument()
    expect(within(secao).getByText('+ Selo duplo')).toBeInTheDocument()
    expect(within(secao).getByText(/páginas 3 → 4/)).toBeInTheDocument()
  })

  it('arquivo sem texto não aparece como idêntico', async () => {
    await comparar()
    const secao = await screen.findByLabelText('Diferenças no conteúdo')
    expect(within(secao).getByText('sem texto para comparar')).toBeInTheDocument()
    expect(within(secao).queryByText('texto idêntico')).not.toBeInTheDocument()
  })

  it('lista o que ficou sem par', async () => {
    await comparar()
    expect(await screen.findByText(/Sem par para comparar: foto.png/)).toBeInTheDocument()
  })

  it('falha no diff de texto não esconde a comparação de metadados', async () => {
    api.get.mockImplementation(url => {
      if (url.endsWith('/revisoes')) return Promise.resolve({ data: REVISOES })
      if (url.endsWith('/comparar')) return Promise.resolve({ data: METADADOS })
      return Promise.reject(new Error('falhou'))
    })
    await comparar()
    expect(await screen.findByText('Metadados alterados')).toBeInTheDocument()
    expect(screen.queryByLabelText('Diferenças no conteúdo')).not.toBeInTheDocument()
  })
})
