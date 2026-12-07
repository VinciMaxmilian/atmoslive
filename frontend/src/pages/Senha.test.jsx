import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { DefinirSenha, EsqueciSenha, TrocarSenha } from './Senha'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } }
})
vi.mock('../contexts/AuthContext', () => ({ useAuth: () => ({ user: { username: 'ana', role: 'user' } }) }))
vi.mock('../components/Layout', () => ({ default: ({ children }) => <main>{children}</main> }))

const erro400 = detail => Promise.reject({ response: { status: 400, data: { detail } } })

function montar(elemento, rota) {
  return render(
    <MemoryRouter initialEntries={[rota]}>
      <Routes>
        <Route path="*" element={elemento} />
        <Route path="/login" element={<p>tela de login</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => { vi.clearAllMocks() })

describe('Esqueci minha senha', () => {
  it('pede o link e mostra a resposta neutra', async () => {
    api.get.mockResolvedValue({ data: { email_disponivel: true } })
    api.post.mockResolvedValue({ data: { mensagem: 'Se houver uma conta, enviamos um link.' } })
    montar(<EsqueciSenha />, '/esqueci-senha')
    await userEvent.type(await screen.findByLabelText('Usuário ou e-mail'), ' ana@empresa.com ')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Enviar link' })).toBeEnabled())
    await userEvent.click(screen.getByRole('button', { name: 'Enviar link' }))
    expect(api.post).toHaveBeenCalledWith('/auth/senha/esqueci', { login: 'ana@empresa.com' })
    expect(await screen.findByText('Se houver uma conta, enviamos um link.')).toBeInTheDocument()
  })

  it('sem e-mail no servidor, orienta a pedir ao administrador', async () => {
    api.get.mockResolvedValue({ data: { email_disponivel: false } })
    montar(<EsqueciSenha />, '/esqueci-senha')
    expect(await screen.findByText(/Peça ao administrador/)).toBeInTheDocument()
    expect(screen.queryByLabelText('Usuário ou e-mail')).not.toBeInTheDocument()
  })
})

describe('Definir senha pelo link', () => {
  it('convite: mostra o usuário, confere a confirmação e cria a senha', async () => {
    api.get.mockResolvedValue({ data: { tipo: 'convite', username: 'bia', expira_em: '2030-01-01T10:00:00' } })
    api.post.mockResolvedValue({ data: { ok: true, username: 'bia' } })
    montar(<DefinirSenha />, '/definir-senha?token=abc123token')
    expect(await screen.findByText('Bem-vindo ao Atmos Live')).toBeInTheDocument()
    expect(api.get).toHaveBeenCalledWith('/auth/senha/token', { params: { token: 'abc123token' } })
    expect(screen.getByLabelText('Seu usuário')).toHaveValue('bia')

    await userEvent.type(screen.getByLabelText('Nova senha'), 'senha-nova-1')
    await userEvent.type(screen.getByLabelText('Repita a nova senha'), 'senha-nova-2')
    await userEvent.click(screen.getByRole('button', { name: 'Criar senha' }))
    expect(await screen.findByText('As duas senhas não são iguais.')).toBeInTheDocument()
    expect(api.post).not.toHaveBeenCalled()

    await userEvent.clear(screen.getByLabelText('Repita a nova senha'))
    await userEvent.type(screen.getByLabelText('Repita a nova senha'), 'senha-nova-1')
    await userEvent.click(screen.getByRole('button', { name: 'Criar senha' }))
    expect(api.post).toHaveBeenCalledWith('/auth/senha/definir', { token: 'abc123token', senha: 'senha-nova-1' })
    expect(await screen.findByText('Senha criada')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Ir para o login' }))
    expect(screen.getByText('tela de login')).toBeInTheDocument()
  })

  it('link vencido explica e oferece pedir outro', async () => {
    api.get.mockImplementation(() => erro400('Link inválido ou expirado. Peça um novo.'))
    montar(<DefinirSenha />, '/definir-senha?token=velho')
    expect(await screen.findByText('Link inválido ou expirado. Peça um novo.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Pedir um novo link' })).toHaveAttribute('href', '/esqueci-senha')
  })
})

describe('Trocar senha', () => {
  it('envia a senha atual e a nova e avisa das sessões encerradas', async () => {
    api.post.mockResolvedValue({ data: { ok: true, sessoes_encerradas: 2 } })
    montar(<TrocarSenha />, '/trocar-senha')
    await userEvent.type(screen.getByLabelText('Senha atual'), 'antiga-123')
    await userEvent.type(screen.getByLabelText('Nova senha'), 'nova-senha-123')
    await userEvent.type(screen.getByLabelText('Repita a nova senha'), 'nova-senha-123')
    await userEvent.click(screen.getByRole('button', { name: 'Trocar senha' }))
    expect(api.post).toHaveBeenCalledWith('/auth/senha/trocar', { senha_atual: 'antiga-123', nova_senha: 'nova-senha-123' })
    expect(await screen.findByText(/2 sessão\(ões\) em outros aparelhos/)).toBeInTheDocument()
  })

  it('mostra o erro do servidor (senha atual errada)', async () => {
    api.post.mockImplementation(() => erro400('Senha atual incorreta'))
    montar(<TrocarSenha />, '/trocar-senha')
    await userEvent.type(screen.getByLabelText('Senha atual'), 'errada-123')
    await userEvent.type(screen.getByLabelText('Nova senha'), 'nova-senha-123')
    await userEvent.type(screen.getByLabelText('Repita a nova senha'), 'nova-senha-123')
    await userEvent.click(screen.getByRole('button', { name: 'Trocar senha' }))
    expect(await screen.findByText('Senha atual incorreta')).toBeInTheDocument()
  })
})
