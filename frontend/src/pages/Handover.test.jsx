import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Handover, { descreverCriterio } from './Handover'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } }
})

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { username: 'ana', role: 'user' }, logout: vi.fn(), isAdmin: false }),
}))

vi.mock('../contexts/PortalContext', () => ({
  usePortal: () => ({ portal: null, externo: false, carregando: false }),
  PortalProvider: ({ children }) => children,
}))

const RESUMO = {
  id: 3, projeto_id: 7, projeto: 'Ponte', nome: 'Entrega ao cliente', status: 'aberto',
  pacote_id: null, criado_em: '2026-09-01T10:00:00', concluido_em: null,
  total_requisitos: 2, pendencias_abertas: 1,
}

function detalhe(extra = {}) {
  return {
    ...RESUMO,
    descricao: null,
    requisitos: [
      { id: 21, descricao: 'Memorial final', documento_id: 5,
        documento: { id: 5, codigo: 'MD-001', titulo: 'Memorial' }, secao: 'Memoriais',
        tipo_documental: null, disciplina: null, ativo: null, papel: null, quantidade_minima: 1,
        exige_vigente: true, exige_revisao_aprovada: true, exige_as_built: false },
      { id: 22, descricao: 'Datasheets', documento_id: null, documento: null, secao: null,
        tipo_documental: null, disciplina: null, ativo: { id: 9, tag: 'P-101' }, papel: 'datasheet',
        quantidade_minima: 1, exige_vigente: true, exige_revisao_aprovada: true, exige_as_built: false },
    ],
    pendencias: [
      { id: 31, descricao: 'Conferir carimbo', documento_id: 5, documento_codigo: 'MD-001',
        responsavel: 'ana', responsavel_id: 1, prazo: null, resolvida: false, resolucao: null },
    ],
    situacao: {
      handover_id: 3, status: 'aberto', requisitos_total: 2, requisitos_atendidos: 1,
      pendencias_manuais_abertas: 1, pronto: false,
      requisitos: [
        { requisito_id: 21, atendido: true, encontrados: 1, conformes: 1, quantidade_minima: 1,
          pendencias: [], documentos: [], entrega: [] },
        { requisito_id: 22, atendido: false, encontrados: 2, conformes: 0, quantidade_minima: 1,
          pendencias: [
            { documento: { id: 6, codigo: 'DS-101' }, motivos: ["revisão 0 está 'em_revisao', exige 'aprovada'"] },
            { documento: null, motivos: ['1 documento(s) sem acesso não atendem'] },
          ],
          documentos: [], entrega: [] },
      ],
    },
    pode_editar: true,
    pode_concluir: true,
    ...extra,
  }
}

function respostas(det = detalhe()) {
  api.get.mockImplementation(url => {
    if (url === '/engenharia/handovers') return Promise.resolve({ data: [RESUMO] })
    if (url === '/engenharia/handovers/3') return Promise.resolve({ data: det })
    if (url === '/hierarquia/projetos') return Promise.resolve({ data: [{ id: 7, nome: 'Ponte' }] })
    if (url === '/engenharia/ativos/catalogo') {
      return Promise.resolve({ data: { papeis: [{ valor: 'datasheet', rotulo: 'Folha de dados' }], status: [] } })
    }
    return Promise.resolve({ data: [] })
  })
}

function montar(rota = '/handover') {
  return render(<MemoryRouter initialEntries={[rota]}><Handover /></MemoryRouter>)
}

describe('descreverCriterio', () => {
  it('descreve documento, filtro e documento sem acesso', () => {
    expect(descreverCriterio({ documento_id: 5, documento: { codigo: 'MD-001' } })).toBe('documento MD-001')
    expect(descreverCriterio({ documento_id: 5, documento: null })).toBe('documento sem acesso')
    expect(descreverCriterio({ ativo: { tag: 'P-101' }, papel: 'datasheet', quantidade_minima: 2 }))
      .toBe('ativo P-101 (datasheet) · mín. 2')
    expect(descreverCriterio({ quantidade_minima: 1 })).toBe('todos os documentos do projeto · mín. 1')
  })
})

describe('Handover', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    respostas()
  })

  it('lista os handovers', async () => {
    montar()
    expect(await screen.findByText('Entrega ao cliente')).toBeInTheDocument()
    expect(api.get).toHaveBeenCalledWith('/engenharia/handovers', { params: {} })
  })

  it('mostra a situação, as pendências calculadas e esconde o documento sem acesso', async () => {
    montar('/handover?handover=3')
    const secao = await screen.findByRole('region', { name: 'Handover Entrega ao cliente' })
    expect(within(secao).getByText('1 de 2')).toBeInTheDocument()
    expect(within(secao).getByText(/Faltam 1 requisito/)).toBeInTheDocument()
    expect(within(secao).getByText('DS-101')).toHaveAttribute('href', '/documentos/6')
    expect(within(secao).getByText('1 documento(s) sem acesso não atendem')).toBeInTheDocument()
    expect(within(secao).getByText('ativo P-101 (datasheet) · mín. 1')).toBeInTheDocument()
    // Com pendências, concluir fica desabilitado.
    expect(within(secao).getByRole('button', { name: /Concluir e gerar/ })).toBeDisabled()
  })

  it('pronto: concluir pede confirmação e chama a API', async () => {
    const pronto = detalhe({
      situacao: { ...detalhe().situacao, pronto: true, requisitos_atendidos: 2, pendencias_manuais_abertas: 0 },
    })
    respostas(pronto)
    api.post.mockResolvedValue({ data: { ...pronto, status: 'concluido', pacote_id: 40 } })
    montar('/handover?handover=3')
    const botao = await screen.findByRole('button', { name: /Concluir e gerar/ })
    expect(botao).toBeEnabled()
    await userEvent.click(botao)
    await userEvent.click(screen.getByRole('button', { name: 'Concluir' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/engenharia/handovers/3/concluir'))
    expect(await screen.findByText('Abrir o pacote de entrega')).toHaveAttribute('href', '/databooks?pacote=40')
  })

  it('inclui requisito por ativo e papel', async () => {
    api.post.mockResolvedValue({ data: detalhe() })
    api.get.mockImplementation(url => {
      if (url === '/engenharia/handovers/3') return Promise.resolve({ data: detalhe() })
      if (url === '/engenharia/ativos') return Promise.resolve({ data: [{ id: 9, tag: 'P-101' }] })
      if (url === '/engenharia/ativos/catalogo') {
        return Promise.resolve({ data: { papeis: [{ valor: 'datasheet', rotulo: 'Folha de dados' }] } })
      }
      return Promise.resolve({ data: [] })
    })
    montar('/handover?handover=3')
    await userEvent.click(await screen.findByRole('button', { name: 'Novo requisito' }))
    const form = screen.getByRole('form', { name: 'Novo requisito' })
    await userEvent.type(within(form).getByLabelText('Descrição do requisito'), 'Datasheets da bomba')
    await within(form).findByRole('option', { name: 'P-101' })
    await userEvent.selectOptions(within(form).getByLabelText('Ativo do requisito'), '9')
    await userEvent.selectOptions(within(form).getByLabelText('Papel do documento'), 'datasheet')
    await userEvent.click(within(form).getByLabelText('As-built vigente e aprovado'))
    await userEvent.click(within(form).getByRole('button', { name: 'Incluir' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/engenharia/handovers/3/requisitos',
      expect.objectContaining({
        descricao: 'Datasheets da bomba', ativo_id: 9, papel: 'datasheet', documento_id: null,
        exige_as_built: true, exige_vigente: true, quantidade_minima: 1,
      })))
  })

  it('resolve uma pendência com a resolução informada', async () => {
    api.post.mockResolvedValue({ data: detalhe() })
    montar('/handover?handover=3')
    expect(await screen.findByText('MD-001', { selector: 'td a' })).toHaveAttribute('href', '/documentos/5')
    await userEvent.click(screen.getByRole('button', { name: 'Resolver' }))
    await userEvent.type(screen.getByLabelText('Resolução'), 'Carimbo conferido')
    await userEvent.click(screen.getByRole('button', { name: 'Confirmar' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith(
      '/engenharia/handovers/3/pendencias/31/resolver', { resolucao: 'Carimbo conferido' }))
  })
})
