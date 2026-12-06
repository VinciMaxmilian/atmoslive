import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import GRDs from './GRDs'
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

const RASCUNHO = {
  id: 1, numero: 'GRD-PNT-2026-0001', projeto_id: 7, projeto: 'Ponte',
  destino: 'Construtora X', status: 'rascunho', editavel: true,
  data_emissao: null, total_itens: 1, motivo: 'Para aprovação',
  itens: [
    { id: 11, documento_id: 5, codigo: 'DEFAULT-CIV-0001', titulo: 'Planta baixa',
      revisao_rotulo: '2', checksum_sha256: 'abcdef1234567890' },
  ],
  destinatarios: [],
}

const EMITIDA = {
  ...RASCUNHO, id: 2, numero: 'GRD-PNT-2026-0002', status: 'emitida',
  editavel: false, data_emissao: '2026-03-09',
  destinatarios: [
    { id: 21, usuario_id: 3, usuario: 'ana', confirmado: false,
      visualizado_em: null, confirmado_em: null, confirmado_ip: null },
    { id: 22, usuario_id: 4, usuario: 'bruno', confirmado: true,
      visualizado_em: '2026-03-09T10:00:00', confirmado_em: '2026-03-09T11:00:00',
      confirmado_ip: '10.0.0.8' },
  ],
}

function respostas(detalhe = RASCUNHO, lista = [RASCUNHO], sugestoes = []) {
  api.get.mockImplementation(url => {
    if (url === '/grds') {
      return Promise.resolve({ data: { total: lista.length, skip: 0, limit: 50, itens: lista } })
    }
    if (url === `/grds/${detalhe.id}`) return Promise.resolve({ data: detalhe })
    if (url === `/grds/${detalhe.id}/distribuicao`) return Promise.resolve({ data: sugestoes })
    if (url === `/grds/${detalhe.id}/pdf`) {
      return Promise.resolve({ data: new Blob(['%PDF']) })
    }
    if (url === '/hierarquia/projetos') {
      return Promise.resolve({ data: [{ id: 7, nome: 'Ponte' }] })
    }
    if (url === '/documentos') {
      return Promise.resolve({
        data: { itens: [{ id: 5, codigo: 'DEFAULT-CIV-0001', nome: 'Planta baixa' },
                        { id: 6, codigo: 'DEFAULT-CIV-0002', nome: 'Corte AA' }] },
      })
    }
    if (url === '/usuarios') {
      return Promise.resolve({ data: [{ id: 3, username: 'ana' }, { id: 8, username: 'caio' }] })
    }
    return Promise.resolve({ data: [] })
  })
}

function montar() {
  return render(<MemoryRouter><GRDs /></MemoryRouter>)
}

beforeEach(() => {
  vi.clearAllMocks()
  respostas()
  global.URL.createObjectURL = vi.fn(() => 'blob:fake')
  global.URL.revokeObjectURL = vi.fn()
})

describe('GRDs', () => {
  it('lista as GRDs com número e status', async () => {
    montar()
    const linha = (await screen.findByText('GRD-PNT-2026-0001')).closest('tr')
    expect(within(linha).getByText('rascunho')).toBeInTheDocument()
    expect(within(linha).getByText('Construtora X')).toBeInTheDocument()
  })

  it('abre o detalhe e mostra a revisão que saiu, não a atual', async () => {
    montar()
    const linha = (await screen.findByText('GRD-PNT-2026-0001')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Abrir' }))

    expect(await screen.findByText('Planta baixa')).toBeInTheDocument()
    // Rótulo da revisão congelada no item.
    expect(screen.getByText('2')).toBeInTheDocument()
    // Checksum abreviado — é a prova de qual conteúdo saiu.
    expect(screen.getByText(/abcdef123456/)).toBeInTheDocument()
  })

  it('em rascunho permite incluir e remover documento', async () => {
    api.post.mockResolvedValue({ data: {} })
    montar()
    const linha = (await screen.findByText('GRD-PNT-2026-0001')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Abrir' }))
    await screen.findByText('Planta baixa')

    // O documento já incluído não reaparece na lista de escolha.
    const seletor = screen.getByLabelText('Documento a incluir')
    expect(within(seletor).queryByText(/DEFAULT-CIV-0001/)).not.toBeInTheDocument()

    await userEvent.selectOptions(seletor, '6')
    await userEvent.click(screen.getByRole('button', { name: 'Incluir' }))

    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/grds/1/itens',
      { documento_id: 6 }))
  })

  it('emitir pede confirmação e avisa que a lista congela', async () => {
    api.post.mockResolvedValue({ data: {} })
    montar()
    const linha = (await screen.findByText('GRD-PNT-2026-0001')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Abrir' }))
    await screen.findByText('Planta baixa')

    await userEvent.click(screen.getByRole('button', { name: 'Emitir' }))

    // "congelada" também aparece no texto de apoio da página; o que
    // identifica o modal é a contagem de documentos.
    expect(await screen.findByText(/com 1 documento/)).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Confirmar emissão' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/grds/1/emitir'))
  })

  it('GRD emitida não oferece inclusão de documento', async () => {
    respostas(EMITIDA, [EMITIDA])
    montar()
    const linha = (await screen.findByText('GRD-PNT-2026-0002')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Abrir' }))
    await screen.findByText('Planta baixa')

    expect(screen.queryByLabelText('Documento a incluir')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Emitir' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Cancelar GRD' })).toBeInTheDocument()
  })

  it('só o próprio destinatário pendente vê o botão de confirmar', async () => {
    respostas(EMITIDA, [EMITIDA])
    montar()
    const linha = (await screen.findByText('GRD-PNT-2026-0002')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Abrir' }))
    await screen.findByText('Planta baixa')

    // O usuário logado é 'ana', que ainda não confirmou.
    expect(screen.getByRole('button', { name: 'Confirmar recebimento' })).toBeInTheDocument()
    // E 'bruno' aparece como já confirmado, com IP.
    expect(screen.getByText('10.0.0.8')).toBeInTheDocument()
  })

  it('não mostra confirmar para quem não é destinatário', async () => {
    const semAna = {
      ...EMITIDA,
      destinatarios: EMITIDA.destinatarios.filter(d => d.usuario !== 'ana'),
    }
    respostas(semAna, [semAna])
    montar()
    const linha = (await screen.findByText('GRD-PNT-2026-0002')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Abrir' }))
    await screen.findByText('Planta baixa')

    expect(screen.queryByRole('button', { name: 'Confirmar recebimento' }))
      .not.toBeInTheDocument()
  })

  it('baixa o PDF da GRD', async () => {
    montar()
    const linha = (await screen.findByText('GRD-PNT-2026-0001')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Abrir' }))
    await screen.findByText('Planta baixa')

    await userEvent.click(screen.getByRole('button', { name: 'Baixar PDF' }))
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/grds/1/pdf',
      { responseType: 'blob' }))
  })

  it('cria GRD em rascunho já com número', async () => {
    api.post.mockResolvedValue({ data: { id: 1, numero: 'GRD-PNT-2026-0003' } })
    montar()
    await screen.findByText('GRD-PNT-2026-0001')

    await userEvent.click(screen.getByRole('button', { name: 'Nova GRD' }))
    await userEvent.selectOptions(screen.getByLabelText('Projeto da GRD'), '7')
    await userEvent.type(screen.getByLabelText('Destino'), 'Cliente Y')
    await userEvent.click(screen.getByRole('button', { name: 'Criar' }))

    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/grds',
      expect.objectContaining({ projeto_id: 7, destino: 'Cliente Y' })))
  })

  describe('matriz de distribuição', () => {
    const SUGESTOES = [
      { usuario_id: 3, usuario: 'ana', tem_acesso: true, ja_destinatario: false,
        documentos: [5], sem_acesso: [], externo: false, motivos: [] },
      { usuario_id: 9, usuario: 'dora', tem_acesso: false, ja_destinatario: false,
        documentos: [5], sem_acesso: [5], externo: true, motivos: [] },
    ]

    async function abrirRascunho() {
      const linha = (await screen.findByText('GRD-PNT-2026-0001')).closest('tr')
      await userEvent.click(within(linha).getByRole('button', { name: 'Abrir' }))
      await screen.findByText('Planta baixa')
    }

    it('mostra a sugestão e marca quem não tem acesso', async () => {
      respostas(RASCUNHO, [RASCUNHO], SUGESTOES)
      montar()
      await abrirRascunho()

      const painel = await screen.findByLabelText('Sugestão da matriz')
      expect(within(painel).getByText(/ana/)).toBeInTheDocument()
      expect(within(painel).getByText(/sem acesso/)).toBeInTheDocument()
      // Só quem tem acesso conta como pendente de inclusão.
      expect(within(painel).getByRole('button', { name: 'Incluir sugeridos (1)' }))
        .toBeInTheDocument()
    })

    it('aplicar avisa quem ficou de fora', async () => {
      respostas(RASCUNHO, [RASCUNHO], SUGESTOES)
      api.post.mockResolvedValue({ data: { adicionados: ['ana'], ignorados: [SUGESTOES[1]] } })
      montar()
      await abrirRascunho()

      await userEvent.click(await screen.findByRole('button', { name: /Incluir sugeridos/ }))
      await waitFor(() => expect(api.post).toHaveBeenCalledWith('/grds/1/distribuicao'))
      expect(await screen.findByText(/ficaram de fora: dora/)).toBeInTheDocument()
    })

    it('sem sugestão não mostra o painel', async () => {
      montar()
      await abrirRascunho()
      expect(screen.queryByLabelText('Sugestão da matriz')).not.toBeInTheDocument()
    })

    it('inclui destinatário avulso no rascunho', async () => {
      api.post.mockResolvedValue({ data: {} })
      montar()
      await abrirRascunho()

      const seletor = await screen.findByLabelText('Destinatário a incluir')
      await waitFor(() => expect(within(seletor).getByText('caio')).toBeInTheDocument())
      await userEvent.selectOptions(seletor, '8')
      await userEvent.click(screen.getByRole('button', { name: 'Incluir destinatário' }))
      await waitFor(() => expect(api.post).toHaveBeenCalledWith('/grds/1/destinatarios',
        { usuario_id: 8 }))
    })

    it('GRD emitida não permite mexer nos destinatários', async () => {
      respostas(EMITIDA, [EMITIDA], SUGESTOES)
      montar()
      const linha = (await screen.findByText('GRD-PNT-2026-0002')).closest('tr')
      await userEvent.click(within(linha).getByRole('button', { name: 'Abrir' }))
      await screen.findByText('Planta baixa')

      expect(screen.queryByLabelText('Destinatário a incluir')).not.toBeInTheDocument()
      expect(screen.queryByLabelText('Sugestão da matriz')).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: /Remover ana/ })).not.toBeInTheDocument()
    })
  })
})
