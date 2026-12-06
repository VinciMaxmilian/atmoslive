import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Importacao, { textoParaTraducoes, traducoesParaTexto } from './Importacao'
import Exportacoes from './Exportacoes'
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

const LOTE = {
  id: 7, tipo: 'importacao', status: 'rascunho', nome_arquivo: 'lote.csv', formato: 'csv',
  planilha: null, colunas: ['Código', 'Título'], total_linhas: 2,
  mapeamento: { 'Código': 'codigo', 'Título': 'nome' }, padroes: {}, mapa_valores: {}, opcoes: {},
  linhas_validas: 0, linhas_erro: 0, linhas_aviso: 0, linhas_ok: 0, documentos_criados: 0,
  revisoes_criadas: 0, arquivos_importados: 0, criado_em: '2026-10-01T10:00:00',
}

beforeEach(() => {
  vi.clearAllMocks()
  api.get.mockImplementation(url => {
    if (url === '/importacoes') return Promise.resolve({ data: { itens: [LOTE] } })
    if (url === '/importacoes/7') return Promise.resolve({ data: LOTE })
    if (url === '/importacoes/destinos') {
      return Promise.resolve({ data: { destinos: [
        { destino: 'codigo', rotulo: 'Código documental' }, { destino: 'nome', rotulo: 'Título' }],
      campos_dinamicos: ['Contrato'] } })
    }
    if (url === '/importacoes/7/amostra') {
      return Promise.resolve({ data: { linhas: [{ numero: 2, valores: { 'Código': 'A-1', 'Título': 'Memorial' } }] } })
    }
    if (url === '/hierarquia/projetos') return Promise.resolve({ data: [{ id: 3, nome: 'Ponte' }] })
    if (url === '/hierarquia/tipos-documento') return Promise.resolve({ data: [{ id: 4, nome: 'Memorial' }] })
    if (url === '/exportacoes') {
      return Promise.resolve({ data: { itens: [{ id: 2, origem: 'projeto', status: 'concluido',
        total_documentos: 3, total_arquivos: 2, tamanho_bytes: 2048, pode_baixar: true,
        nome_arquivo: 'exportacao-2-projeto.zip', criado_em: '2026-10-01T10:00:00',
        omitidos: [{ codigo: 'B-2', arquivo: 'b.pdf', motivo: 'sem permissão de download' }] }] } })
    }
    return Promise.resolve({ data: [] })
  })
  api.put.mockResolvedValue({ data: LOTE })
  api.post.mockImplementation(url => {
    if (url === '/importacoes/7/validar') {
      return Promise.resolve({ data: {
        lote: { ...LOTE, status: 'validado', linhas_validas: 1, linhas_erro: 1 },
        totais: { total: 2, validas: 1, com_erro: 1, com_aviso: 0, documentos_previstos: 1 },
        linhas: [
          { numero: 2, status: 'valida', dados: { nome: 'Memorial' }, erros: [], avisos: [] },
          { numero: 3, status: 'erro', dados: { nome: '' }, erros: ['título (nome) vazio'], avisos: [] },
        ] } })
    }
    if (url === '/exportacoes') return Promise.resolve({ data: { id: 9, total_documentos: 3 } })
    return Promise.resolve({ data: {} })
  })
})

describe('Importacao', () => {
  it('mostra o mapeamento sugerido e pré-visualiza com os erros por linha', async () => {
    render(<MemoryRouter><Importacao /></MemoryRouter>)
    await userEvent.click(await screen.findByRole('button', { name: 'Abrir' }))
    expect(await screen.findByLabelText('Destino de Código')).toHaveValue('codigo')
    expect(screen.getByText('A-1')).toBeInTheDocument()

    await userEvent.selectOptions(await screen.findByLabelText('Destino de Título'), 'nome')
    await userEvent.click(screen.getByRole('button', { name: '3. Pré-visualizar' }))
    await waitFor(() => expect(api.put).toHaveBeenCalledWith('/importacoes/7/mapeamento',
      expect.objectContaining({ mapeamento: { 'Código': 'codigo', 'Título': 'nome' } })))
    expect(await screen.findByText('título (nome) vazio')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '4. Executar' })).toBeEnabled()
  })

  it('converte as traduções de valores nos dois sentidos', () => {
    const mapa = textoParaTraducoes('status_documental: Aprovado = VIG\ndisciplina: Tubulação = TUB\nlixo')
    expect(mapa).toEqual({ status_documental: { Aprovado: 'VIG' }, disciplina: { 'Tubulação': 'TUB' } })
    expect(textoParaTraducoes(traducoesParaTexto(mapa))).toEqual(mapa)
  })
})

describe('Exportacoes', () => {
  it('lista o que ficou de fora e pede exportação de projeto', async () => {
    render(<MemoryRouter><Exportacoes /></MemoryRouter>)
    expect(await screen.findByText(/1 arquivo\(s\) ficaram de fora/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Baixar' })).toBeInTheDocument()
    await userEvent.selectOptions(await screen.findByLabelText('Projeto inteiro'), '3')
    await userEvent.click(screen.getByRole('button', { name: 'Exportar' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/exportacoes',
      { origem: 'projeto', revisoes: 'atual', arquivos: true, projeto_id: 3 }))
  })
})
