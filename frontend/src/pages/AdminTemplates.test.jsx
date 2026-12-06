import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AdminTemplates from './AdminTemplates'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }
})

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { id: 1, username: 'admin', role: 'admin' }, logout: vi.fn(), isAdmin: true }),
}))

vi.mock('../contexts/PortalContext', () => ({
  usePortal: () => ({ portal: null, externo: false, carregando: false }),
  PortalProvider: ({ children }) => children,
}))

const EPC = { id: 4, nome: 'Projeto EPC', descricao: null, ativo: true, origem_projeto_id: 1,
              origem_projeto: 'Ponte', aplicacoes: 0, criado_em: '2026-10-01T10:00:00',
              resumo: { escopos: { distribuicao: 2 }, acl: 1, handover: 0, listas: 0, fluxos: ['Padrão'] } }

beforeEach(() => {
  vi.clearAllMocks()
  api.get.mockImplementation(url => {
    if (url === '/templates-projeto') return Promise.resolve({ data: [EPC] })
    if (url === '/hierarquia/areas') return Promise.resolve({ data: [{ id: 9, nome: 'Civil' }] })
    if (url === '/hierarquia/projetos') return Promise.resolve({ data: [{ id: 1, nome: 'Ponte' }] })
    if (url === '/workflow/fluxos') return Promise.resolve({ data: [{ id: 2, numero: 0, nome: 'Padrão' }] })
    return Promise.resolve({ data: {} })
  })
})

describe('AdminTemplates', () => {
  it('lista o template com o resumo do conteúdo', async () => {
    render(<MemoryRouter><AdminTemplates /></MemoryRouter>)
    const linha = (await screen.findByText('Projeto EPC')).closest('tr')
    expect(within(linha).getByText(/distribuição \(2\)/)).toBeInTheDocument()
    expect(within(linha).getByText(/fluxos: Padrão/)).toBeInTheDocument()
  })

  it('aplica num projeto novo e mostra o que foi feito', async () => {
    api.post.mockResolvedValue({ data: {
      template_id: 4, projeto_id: 7, projeto: 'Ponte 2', ja_aplicado: false,
      resumo: { escopos: { distribuicao: 2, codificacao: 'mantido' },
                fluxos: [{ nome: 'Padrão', id: 2, situacao: 'reaproveitado' }], acl: 1,
                handover: 0, listas: 0, taxonomia_criados: [], avisos: [] } } })
    render(<MemoryRouter><AdminTemplates /></MemoryRouter>)
    await userEvent.click(await screen.findByRole('button', { name: 'Aplicar Projeto EPC' }))
    const form = screen.getByRole('form', { name: 'Aplicar template' })
    await userEvent.type(within(form).getByLabelText('Nome do projeto'), 'Ponte 2')
    await userEvent.selectOptions(await within(form).findByLabelText('Área'), '9')
    await userEvent.click(within(form).getByRole('button', { name: 'Aplicar' }))

    expect(api.post).toHaveBeenCalledWith('/templates-projeto/4/aplicar',
      { nome: 'Ponte 2', codigo: null, area_id: 9 })
    expect(await screen.findByText('Template aplicado em Ponte 2.')).toBeInTheDocument()
    const res = screen.getByLabelText('Resultado da aplicação')
    expect(within(res).getByText(/codificação: mantida a do projeto/)).toBeInTheDocument()
    expect(within(res).getByText(/fluxo Padrão: reaproveitado/)).toBeInTheDocument()
  })
})
