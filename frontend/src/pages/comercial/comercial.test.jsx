import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import api from '../../api'
import Prospeccao from './Prospeccao'
import { formatarCnae, formatarCnpj } from './comum'

vi.mock('../../api', async () => {
  const real = await vi.importActual('../../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } }
})
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ user: { id: 1, username: 'rep', role: 'user' }, logout: vi.fn(), isAdmin: false }) }))
vi.mock('../../contexts/PortalContext', () => ({ usePortal: () => ({ portal: null, externo: false }), PortalProvider: ({ children }) => children }))
vi.mock('../../components/SinoNotificacoes', () => ({ default: () => null }))
const estado = { ia: false }
vi.mock('../../lib/plataforma', async orig => ({
  ...(await orig()),
  usePlataforma: () => ({ modulos: [{ chave: 'comercial', ativo: true }], recursos: { ia: estado.ia }, integracoes: [], rotulos: {},
    usuario: { admin: false, permissoes: ['comercial:usar'] } }),
}))

const ITEM = { cnpj: '11111111000101', nome: 'MERCADO BOM PRECO', razao_social: 'BOM PRECO LTDA', cnae: '4711302',
  cnae_descricao: 'Supermercados', endereco: 'RUA DAS FLORES', numero: '10', bairro: 'CENTRO', municipio: 'CAMPINAS',
  telefone1: '1932221111', email: 'a@b.com', na_carteira: false }

beforeEach(() => {
  vi.clearAllMocks()
  estado.ia = false
  api.get.mockImplementation(url => Promise.resolve({ data: {
    '/comercial/base': { total: 9698, por_uf: { SP: 9698 }, cnaes: 1359 },
    '/comercial/municipios': [{ codigo: '6291', nome: 'CAMPINAS', uf: 'SP' }],
    '/comercial/cnaes': [{ codigo: '4711302', descricao: 'Supermercados' }],
    '/comercial/prospeccao': { total: 1, itens: [ITEM] },
  }[url] }))
  api.post.mockResolvedValue({ data: { adicionados: 1, ja_na_carteira: 0 } })
})

describe('Comercial', () => {
  it('formata CNPJ e CNAE', () => {
    expect(formatarCnpj('11111111000101')).toBe('11.111.111/0001-01')
    expect(formatarCnae('4711302')).toBe('4711-3/02')
  })

  it('prospecta por cidade e CNAE e adiciona à carteira', async () => {
    render(<MemoryRouter><Prospeccao /></MemoryRouter>)
    expect(await screen.findByText('9.698')).toBeInTheDocument()
    await userEvent.selectOptions(await screen.findByLabelText('Cidade'), '6291')
    await userEvent.type(screen.getByLabelText('Atividade (CNAE)'), 'super')
    await userEvent.click(await screen.findByRole('button', { name: /4711-3\/02 — Supermercados/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Buscar empresas' }))
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/comercial/prospeccao', expect.objectContaining({
      params: expect.objectContaining({ uf: 'SP', municipio: '6291', cnaes: '4711302' }) })))
    expect(await screen.findByText('MERCADO BOM PRECO')).toBeInTheDocument()
    expect(screen.getByText('(19) 3222-1111')).toBeInTheDocument()
    await userEvent.click(screen.getByLabelText('Marcar MERCADO BOM PRECO'))
    await userEvent.click(screen.getByRole('button', { name: 'Adicionar 1 à carteira' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/comercial/prospeccao/adicionar', { cnpjs: ['11111111000101'] }))
  })

  it('a sugestão de CNAE por IA só aparece no plano com IA', async () => {
    render(<MemoryRouter><Prospeccao /></MemoryRouter>)
    await screen.findByText('9.698')
    expect(screen.queryByRole('button', { name: 'Sugerir atividades' })).not.toBeInTheDocument()
  })
})
