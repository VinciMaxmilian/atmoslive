import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AdminFormularios from './AdminFormularios'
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

const DEF = {
  tipo_documento_id: 1, tipos_de_campo: ['text', 'number', 'select'],
  sistemicos: [{ campo: 'codigo', rotulo: 'Código documental', rotulo_padrao: 'Código documental',
                 visivel: true, obrigatorio: false, ordem: 0, fixo: true },
               { campo: 'data_prevista', rotulo: 'Data prevista', rotulo_padrao: 'Data prevista',
                 visivel: true, obrigatorio: false, ordem: 1, fixo: false }],
  campos: [{ id: 5, nome: 'Vazão', tipo: 'number', ordem: 1, obrigatorio: true, minimo: 0, maximo: null,
             regex: null, ativo: true, visivel_se: null }],
}

beforeEach(() => {
  vi.clearAllMocks()
  api.get.mockImplementation(url => {
    if (url === '/hierarquia/tipos-documento') return Promise.resolve({ data: [{ id: 1, nome: 'Memorial' }] })
    if (url === '/formularios/tipos/1') return Promise.resolve({ data: DEF })
    if (url === '/formularios/regras') return Promise.resolve({ data: [] })
    return Promise.resolve({ data: [] })
  })
  api.post.mockResolvedValue({ data: {} })
  api.put.mockResolvedValue({ data: DEF })
})

const montar = () => render(<MemoryRouter><AdminFormularios /></MemoryRouter>)

describe('AdminFormularios', () => {
  it('lista o campo com o resumo das regras', async () => {
    montar()
    expect(await screen.findByText('Vazão')).toBeInTheDocument()
    expect(screen.getByText('obrigatório, limites')).toBeInTheDocument()
  })

  it('select sem opções é bloqueado pelo servidor e o erro aparece', async () => {
    api.post.mockRejectedValue({ response: { data: { detail: "'select' exige opções" } } })
    montar()
    await userEvent.click(await screen.findByRole('button', { name: '+ Campo' }))
    const form = screen.getByLabelText('Editar campo')
    await userEvent.type(form.querySelector('input'), 'Classe')
    await userEvent.click(screen.getByRole('button', { name: 'Salvar campo' }))
    expect(await screen.findByText("'select' exige opções")).toBeInTheDocument()
  })

  it('código não pode ser ocultado na tela', async () => {
    montar()
    await userEvent.click(await screen.findByRole('button', { name: /Tela/ }))
    expect(screen.getByLabelText('Visível codigo')).toBeDisabled()
    await userEvent.click(screen.getByLabelText('Obrigatório data_prevista'))
    await userEvent.click(screen.getByRole('button', { name: 'Salvar tela' }))
    await waitFor(() => expect(api.put).toHaveBeenCalledWith('/formularios/tipos/1/layout',
      expect.arrayContaining([expect.objectContaining({ campo: 'data_prevista', obrigatorio: true })])))
  })

  it('cria regra de negócio com o exemplo do plano', async () => {
    montar()
    await userEvent.click(await screen.findByRole('button', { name: /Regras/ }))
    await userEvent.type(screen.getByLabelText('Nome da regra'), 'Desenho exige disciplina')
    await userEvent.click(screen.getByRole('button', { name: 'Criar regra' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/formularios/regras', expect.objectContaining({
      condicao_json: { campo: 'tipo_documental', op: '==', valor: 'DWG' },
      efeito_json: { tipo: 'exigir', campo: 'disciplina_id' },
    })))
  })
})
