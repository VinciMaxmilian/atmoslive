import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import FormularioDocumento from './FormularioDocumento'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), put: vi.fn() } }
})

const FORM = {
  documento_id: 4, tipo_documento_id: 1, sistemicos: [],
  campos: [
    { id: 1, nome: 'Vazão', tipo: 'number', secao: 'Processo', obrigatorio: true, valor: '120', visivel: true, opcoes: null },
    { id: 2, nome: 'Crítico', tipo: 'checkbox', secao: 'Processo', obrigatorio: false, valor: 'false', visivel: true },
    { id: 3, nome: 'Motivo', tipo: 'text', secao: 'Processo', obrigatorio: true, valor: null, visivel: false },
    { id: 4, nome: 'Valor', tipo: 'moeda', secao: 'Contrato', obrigatorio: false, valor: '1500.00', visivel: true },
  ],
}

beforeEach(() => {
  vi.clearAllMocks()
  api.get.mockImplementation(url => Promise.resolve({ data: url.startsWith('/formularios') ? FORM : [] }))
})

describe('FormularioDocumento', () => {
  it('agrupa por seção, formata e esconde o invisível em leitura', async () => {
    render(<FormularioDocumento documentoId={4} podeEditar />)
    expect(await screen.findByText('Processo')).toBeInTheDocument()
    expect(screen.getByText('Contrato')).toBeInTheDocument()
    expect(screen.queryByText('Motivo')).not.toBeInTheDocument()
    expect(screen.getByText('Não')).toBeInTheDocument()
    expect(screen.getByText(/R\$\s?1\.500,00/)).toBeInTheDocument()
  })

  it('editando mostra o condicional esmaecido, com explicação', async () => {
    render(<FormularioDocumento documentoId={4} podeEditar />)
    await userEvent.click(await screen.findByRole('button', { name: /Editar campos/ }))
    expect(screen.getByLabelText(/Motivo/)).toBeInTheDocument()
    expect(screen.getByText(/Aparece só quando a condição/)).toBeInTheDocument()
  })

  it('erros do servidor aparecem no campo', async () => {
    api.put.mockRejectedValue({ response: { status: 422, data: { detail: {
      mensagem: 'Formulário com erros', erros: { 'campo:1': 'Vazão: maior que o máximo (500)', 'regra:7': 'Acima do teto' },
    } } } })
    render(<FormularioDocumento documentoId={4} podeEditar />)
    await userEvent.click(await screen.findByRole('button', { name: /Editar campos/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Salvar' }))
    const campo = screen.getByLabelText(/Vazão/).closest('.form-group')
    expect(await within(campo).findByRole('alert')).toHaveTextContent('maior que o máximo')
    expect(screen.getByText('Acima do teto')).toBeInTheDocument()
  })

  it('envia vazio como nulo e mostra avisos das regras', async () => {
    api.put.mockResolvedValue({ data: { ok: true, avisos: ['Valor exige aprovação gerencial'] } })
    render(<FormularioDocumento documentoId={4} podeEditar />)
    await userEvent.click(await screen.findByRole('button', { name: /Editar campos/ }))
    await userEvent.clear(screen.getByLabelText(/Vazão/))
    await userEvent.click(screen.getByRole('button', { name: 'Salvar' }))
    await waitFor(() => expect(api.put).toHaveBeenCalledWith('/documentos/4/campos', expect.objectContaining({
      valores: expect.arrayContaining([{ campo_id: 1, valor: null }]),
    })))
    expect(await screen.findByText('Valor exige aprovação gerencial')).toBeInTheDocument()
  })

  it('sem permissão não oferece edição', async () => {
    render(<FormularioDocumento documentoId={4} podeEditar={false} />)
    await screen.findByText('Processo')
    expect(screen.queryByRole('button', { name: /Editar campos/ })).not.toBeInTheDocument()
  })
})
