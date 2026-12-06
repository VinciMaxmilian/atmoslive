import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Processos from './Processos'
import AdminIntegracoes from './AdminIntegracoes'
import AdminHub from './AdminHub'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), delete: vi.fn() }, baixarDe: vi.fn() }
})
vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { username: 'ana', role: 'admin' }, logout: vi.fn(), isAdmin: true }),
}))
vi.mock('../contexts/PortalContext', () => ({
  usePortal: () => ({ portal: null, externo: false, carregando: false }),
  PortalProvider: ({ children }) => children,
}))

const DEF = { id: 1, codigo: 'MOC', nome: 'Gestão de mudança',
              campos: [{ chave: 'valor', nome: 'Valor estimado', tipo: 'moeda', obrigatorio: true }] }
const PROC = {
  id: 7, numero: 'MOC-2026-0001', titulo: 'Trocar XV-200', status: 'aberto', definicao: 'Gestão de mudança',
  atividade: 'Aprovação gerencial', minha_vez: true, acoes: ['aprovado', 'reprovado'],
  detentores: ['gerente'], campos: DEF.campos, valores: { valor: '250000.00' },
  anexos: [], tarefas: [{ id: 1, atividade: 'Solicitação', acao: 'enviar', executada_por: 'ana' }],
  originador: 'ana', criado_em: '2026-10-01T10:00:00',
}

beforeEach(() => {
  vi.clearAllMocks()
  api.get.mockImplementation(url => {
    if (url === '/processos/definicoes') return Promise.resolve({ data: [DEF] })
    if (url === '/processos') return Promise.resolve({ data: [PROC] })
    if (url === '/processos/7') return Promise.resolve({ data: PROC })
    if (url === '/integracoes/provedores') {
      return Promise.resolve({ data: [{ nome: 'email', rotulo: 'E-mail (SMTP)', configurado: false, eventos: [] }] })
    }
    if (url === '/integracoes/eventos') return Promise.resolve({ data: ['aprovado', 'grd_emitida'] })
    if (url === '/integracoes/webhooks') return Promise.resolve({ data: [] })
    return Promise.resolve({ data: [] })
  })
})

function montar(rota = '/processos') {
  return render(
    <MemoryRouter initialEntries={[rota]}>
      <Routes>
        <Route path="/processos" element={<Processos />} />
        <Route path="/processos/:id" element={<Processos />} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('Processos', () => {
  it('lista com "sua vez" e oferece abrir pelas definições', async () => {
    montar()
    const linha = (await screen.findByText('MOC-2026-0001')).closest('tr')
    expect(within(linha).getByText('sua vez')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '+ Gestão de mudança' })).toBeInTheDocument()
  })

  it('erros de campo voltam marcados no formulário de abertura', async () => {
    api.post.mockRejectedValue({ response: { data: { detail: {
      mensagem: 'Formulário com erros', erros: { valor: 'Valor estimado: obrigatório' } } } } })
    montar()
    await userEvent.click(await screen.findByRole('button', { name: '+ Gestão de mudança' }))
    const form = screen.getByLabelText('Novo processo')
    await userEvent.type(within(form).getByLabelText('Título'), 'Nova bomba')
    await userEvent.click(within(form).getByRole('button', { name: 'Abrir processo' }))
    expect(await within(form).findByText('Valor estimado: obrigatório')).toBeInTheDocument()
  })

  it('no detalhe, quem detém a etapa vê as ações e age', async () => {
    api.post.mockResolvedValue({ data: { ...PROC, atividade: 'Execução', acoes: ['concluir'] } })
    montar('/processos/7')
    const etapa = await screen.findByLabelText('Etapa atual')
    expect(etapa).toHaveTextContent('Com: gerente')
    await userEvent.click(within(etapa).getByRole('button', { name: 'aprovado' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/processos/7/acoes',
      { acao: 'aprovado', observacao: null }))
    expect(await screen.findByText('Etapa: Execução')).toBeInTheDocument()
  })
})

describe('AdminIntegracoes', () => {
  it('mostra o segredo do webhook uma vez', async () => {
    api.post.mockResolvedValue({ data: { id: 1, segredo: 'SEGREDO-HMAC' } })
    render(<MemoryRouter><AdminIntegracoes /></MemoryRouter>)
    await userEvent.type(await screen.findByLabelText('Nome do webhook'), 'ERP')
    await userEvent.type(screen.getByLabelText('URL do webhook'), 'https://erp.exemplo.com/thoth')
    await userEvent.click(screen.getByLabelText('aprovado'))
    await userEvent.click(screen.getByRole('button', { name: 'Criar webhook' }))
    expect(await screen.findByLabelText('Segredo do webhook')).toHaveTextContent('SEGREDO-HMAC')
    expect(screen.getByText('não configurado')).toBeInTheDocument()
  })
})

describe('AdminHub', () => {
  it('agrupa a configuração e linka as telas', () => {
    render(<MemoryRouter><AdminHub /></MemoryRouter>)
    expect(screen.getByRole('link', { name: /Formulários e regras/ })).toHaveAttribute('href', '/admin/formularios')
    expect(screen.getByRole('link', { name: /Webhooks e integrações/ })).toHaveAttribute('href', '/admin/integracoes')
  })
})
