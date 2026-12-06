import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Databooks from './Databooks'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, baixarDe: vi.fn(), default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } }
})

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { username: 'ana', role: 'user' }, logout: vi.fn(), isAdmin: false }),
}))

vi.mock('../contexts/PortalContext', () => ({
  usePortal: () => ({ portal: null, externo: false, carregando: false }),
  PortalProvider: ({ children }) => children,
}))

const RESUMO = {
  id: 4, projeto_id: 7, projeto: 'Ponte', codigo: 'DB-P101', nome: 'Databook Bomba P-101',
  tipo: 'databook', ativo_id: 9, ativo: 'P-101', status: 'rascunho', total_itens: 2,
}

function detalhe(extra = {}) {
  return {
    ...RESUMO,
    itens: [
      { id: 1, documento_id: 5, codigo: 'CE-001', titulo: 'Certificado', secao: 'Certificados',
        ordem: 0, revisao: 'A', revisao_fixada: false },
      { id: 2, documento_id: 6, codigo: 'DE-001', titulo: 'Desenho', secao: 'Desenhos',
        ordem: 1, revisao: '0', revisao_fixada: false },
    ],
    itens_ocultos: 1,
    geracoes: [
      { id: 50, status: 'concluido', solicitado_por: 'ana', solicitado_em: '2026-09-02T10:00:00',
        nome_arquivo: 'DB-P101.zip', tamanho_bytes: 2048, checksum_sha256: 'a'.repeat(64),
        total_arquivos: 1,
        omitidos: [
          { documento_id: 6, codigo: 'DE-001', motivo: 'retido pelo antivírus' },
          { documento_id: null, codigo: null, motivo: '1 item(ns) sem acesso omitido(s)' },
        ] },
    ],
    pode_editar: true,
    pode_gerar: true,
    ...extra,
  }
}

function respostas(det = detalhe()) {
  api.get.mockImplementation(url => {
    if (url === '/engenharia/pacotes') return Promise.resolve({ data: [RESUMO] })
    if (url === '/engenharia/pacotes/4') return Promise.resolve({ data: det })
    if (url === '/hierarquia/projetos') return Promise.resolve({ data: [{ id: 7, nome: 'Ponte' }] })
    return Promise.resolve({ data: [] })
  })
}

function montar(rota = '/databooks') {
  return render(<MemoryRouter initialEntries={[rota]}><Databooks /></MemoryRouter>)
}

describe('Databooks', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    respostas()
  })

  it('lista os pacotes', async () => {
    montar()
    expect(await screen.findByText('Databook Bomba P-101')).toBeInTheDocument()
    expect(screen.getByText('DB-P101')).toBeInTheDocument()
  })

  it('detalhe numera as seções, avisa itens ocultos e lista os omitidos sem nomear o restrito', async () => {
    montar('/databooks?pacote=4')
    const secao = await screen.findByRole('region', { name: 'Pacote Databook Bomba P-101' })
    expect(within(secao).getByText('01 Certificados')).toBeInTheDocument()
    expect(within(secao).getByText('02 Desenhos')).toBeInTheDocument()
    expect(within(secao).getByRole('note')).toHaveTextContent('1 documento(s)')
    expect(within(secao).getByText('DE-001: retido pelo antivírus')).toBeInTheDocument()
    expect(within(secao).getByText('1 item(ns) sem acesso omitido(s)')).toBeInTheDocument()
  })

  it('gera o ZIP', async () => {
    api.post.mockResolvedValue({ data: { id: 51, status: 'pendente' } })
    montar('/databooks?pacote=4')
    await userEvent.click(await screen.findByRole('button', { name: 'Gerar ZIP' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/engenharia/pacotes/4/gerar'))
  })

  it('emitido: sem edição e sem incluir documentos', async () => {
    respostas(detalhe({ status: 'emitido', pode_editar: false }))
    montar('/databooks?pacote=4')
    await screen.findByRole('region', { name: 'Pacote Databook Bomba P-101' })
    expect(screen.queryByRole('button', { name: 'Emitir' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Incluir' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Remover/ })).not.toBeInTheDocument()
  })
})
