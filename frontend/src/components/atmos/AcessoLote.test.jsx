import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AcessoLote from './AcessoLote'
import api from '../../api'

vi.mock('../../api', async () => {
  const real = await vi.importActual('../../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn() } }
})

const ITENS = [
  { pessoa_id: 1, nome: 'Ana', email: 'ana@x.com' },
  { pessoa_id: 2, nome: 'Bruno', email: null },
]

beforeEach(() => {
  vi.clearAllMocks()
  api.get.mockResolvedValue({ data: [{ id: 1, nome: 'consulta_pessoas', ativo: true }] })
  api.post.mockImplementation((_, corpo) => Promise.resolve({ data: corpo.simular
    ? { criados: 0, ignorados: 1, itens: [{ ...ITENS[0], situacao: 'previsto', username: 'ana' }, { ...ITENS[1], situacao: 'sem_email' }] }
    : { criados: 1, ignorados: 1, itens: [{ ...ITENS[0], situacao: 'criado', username: 'ana', link: '/definir-senha?token=t1', enviado: false }, { ...ITENS[1], situacao: 'sem_email' }] } }))
})

describe('AcessoLote', () => {
  it('mostra quem recebe antes de criar e depois entrega os links', async () => {
    const onPronto = vi.fn()
    render(<AcessoLote categorias={[{ id: 3, nome: 'CLT' }]} unidades={[]} rotuloPessoas="colaboradores"
                       onClose={vi.fn()} onPronto={onPronto} />)
    expect(screen.getByRole('button', { name: 'Ver quem recebe' })).toBeDisabled()
    await userEvent.selectOptions(screen.getByLabelText('Vínculo'), '3')
    await userEvent.click(await screen.findByLabelText('consulta_pessoas'))
    await userEvent.click(screen.getByRole('button', { name: 'Ver quem recebe' }))
    expect(api.post).toHaveBeenLastCalledWith('/pessoas/acesso/lote',
      { categoria_id: 3, unidade_id: null, perfis: ['consulta_pessoas'], simular: true })
    const tabela = await screen.findByRole('table')
    expect(within(tabela).getByText('vai receber convite')).toBeInTheDocument()
    expect(within(tabela).getByText('sem e-mail no cadastro')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Criar 1 acesso(s)' }))
    expect(api.post).toHaveBeenLastCalledWith('/pessoas/acesso/lote',
      { categoria_id: 3, unidade_id: null, perfis: ['consulta_pessoas'], simular: false })
    expect(onPronto).toHaveBeenCalledWith(1)
    expect(await screen.findByText(/1 acesso\(s\) criado\(s\), 1 ignorado/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Copiar nomes, usuários e links' })).toBeInTheDocument()
  })
})
