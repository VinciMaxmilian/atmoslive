import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Assinaturas from './Assinaturas'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn() } }
})

const LISTA = [
  { id: 1, revisao: 'B', signatario: 'bia', papel: 'aprovacao', assinado_em: '2026-09-30T12:00:00',
    ip: '10.0.0.5', status: 'valida', arquivos: [] },
  { id: 2, revisao: 'A', signatario: 'caio', papel: 'verificacao', assinado_em: '2026-09-01T12:00:00',
    status: 'revogada', revogada_por: 'caio', motivo_revogacao: 'errei', arquivos: [] },
]

beforeEach(() => {
  vi.clearAllMocks()
  api.get.mockImplementation(url => {
    if (url === '/assinaturas/provedores') {
      return Promise.resolve({ data: [{ nome: 'interna', disponivel: true,
        descricao: 'Não é assinatura digital ICP-Brasil' }] })
    }
    if (url.endsWith('/verificar')) {
      return Promise.resolve({ data: { valida: false, registro_integro: true, revogada: false,
        arquivos: [{ id: 5, nome: 'm.pdf', situacao: 'corrompido' }] } })
    }
    return Promise.resolve({ data: LISTA })
  })
  api.post.mockResolvedValue({ data: {} })
})

describe('Assinaturas', () => {
  it('avisa o que a assinatura interna não é', async () => {
    render(<Assinaturas documentoId={9} />)
    expect(await screen.findByRole('note')).toHaveTextContent('Não é assinatura digital ICP-Brasil')
  })

  it('lista válidas e revogadas, sem botão de revogar na revogada', async () => {
    render(<Assinaturas documentoId={9} />)
    const revogada = (await screen.findByText(/revogada por caio/)).closest('tr')
    expect(within(revogada).queryByRole('button', { name: 'Revogar' })).not.toBeInTheDocument()
    const valida = screen.getByText('bia').closest('tr')
    expect(within(valida).getByRole('button', { name: 'Revogar' })).toBeInTheDocument()
  })

  it('assinar envia papel e senha e limpa a senha', async () => {
    render(<Assinaturas documentoId={9} />)
    await screen.findByText('bia')
    await userEvent.selectOptions(screen.getByLabelText('Papel'), 'emissao')
    await userEvent.type(screen.getByLabelText('Confirme sua senha'), 'segredo')
    await userEvent.click(screen.getByRole('button', { name: 'Assinar revisão atual' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/documentos/9/assinaturas',
      { papel: 'emissao', comentario: null, senha: 'segredo' }))
    expect(screen.getByLabelText('Confirme sua senha')).toHaveValue('')
  })

  it('verificação mostra o arquivo que mudou', async () => {
    render(<Assinaturas documentoId={9} />)
    const linha = (await screen.findByText('bia')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Verificar' }))
    const status = await within(linha).findByRole('status')
    expect(status).toHaveTextContent('arquivos diferentes do assinado')
    expect(status).toHaveTextContent('m.pdf: corrompido')
  })

  it('revogar exige motivo', async () => {
    render(<Assinaturas documentoId={9} />)
    const linha = (await screen.findByText('bia')).closest('tr')
    await userEvent.click(within(linha).getByRole('button', { name: 'Revogar' }))
    await userEvent.type(screen.getByLabelText('Motivo da revogação'), 'revisão errada')
    await userEvent.click(screen.getByRole('button', { name: 'Confirmar revogação' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/assinaturas/1/revogar',
      { motivo: 'revisão errada' }))
  })

  it('erro de senha aparece', async () => {
    api.post.mockRejectedValue({ response: { data: { detail: 'Senha incorreta' } } })
    render(<Assinaturas documentoId={9} />)
    await screen.findByText('bia')
    await userEvent.type(screen.getByLabelText('Confirme sua senha'), 'x')
    await userEvent.click(screen.getByRole('button', { name: 'Assinar revisão atual' }))
    expect(await screen.findByText('Senha incorreta')).toBeInTheDocument()
  })
})
