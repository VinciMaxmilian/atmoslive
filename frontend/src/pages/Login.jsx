import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../contexts/AuthContext'
import api, { mensagemErro } from '../api'

export default function Login() {
  const { login } = useAuth()
  const navigate = useNavigate()
  const { state } = useLocation()
  // Vindo de "senha criada", o usuário já chega preenchido.
  const [form, setForm] = useState({ username: state?.username || '', password: '' })
  const [erro, setErro] = useState('')
  const [loading, setLoading] = useState(false)

  async function handleSubmit(e) {
    e.preventDefault()
    setErro(''); setLoading(true)
    try {
      const params = new URLSearchParams()
      params.append('username', form.username)
      params.append('password', form.password)
      const res = await api.post('/auth/login', params, {
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      })
      login(res.data.user)
      navigate('/painel')
    } catch (err) {
      setErro(mensagemErro(err, 'Credenciais inválidas'))
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="login-wrapper">
      <div className="login-card">
        <div className="login-brand">Atmos Live</div>
        <p className="login-sub">Pessoas, Documentos, Atendimento e Comercial</p>
        {import.meta.env.VITE_DEMO === 'true' && (
          <div className="alert alert-info">Demonstração com dados de exemplo: entre com qualquer usuário e senha.</div>
        )}

        {erro && <div className="alert alert-error">{erro}</div>}

        <form onSubmit={handleSubmit}>
          <div className="form-group">
            <label className="form-label" htmlFor="login-usuario">Usuário</label>
            <input
              id="login-usuario"
              className="form-control"
              autoFocus={!form.username}
              autoComplete="username"
              value={form.username}
              onChange={e => setForm(p => ({ ...p, username: e.target.value }))}
              required
            />
          </div>
          <div className="form-group" style={{ marginBottom: 24 }}>
            <div className="login-senha-rotulo">
              <label className="form-label" htmlFor="login-senha">Senha</label>
              <Link to="/esqueci-senha" className="login-esqueci">Esqueci minha senha</Link>
            </div>
            <input
              id="login-senha"
              className="form-control"
              type="password"
              autoFocus={Boolean(form.username)}
              autoComplete="current-password"
              value={form.password}
              onChange={e => setForm(p => ({ ...p, password: e.target.value }))}
              required
            />
          </div>
          <button
            className="btn btn-primary w-full"
            style={{ justifyContent: 'center', padding: '12px', fontSize: 15 }}
            type="submit"
            disabled={loading}
          >
            {loading ? '⏳ Entrando...' : 'Entrar'}
          </button>
        </form>

        <p style={{ textAlign: 'center', marginTop: 20, fontSize: 12, color: 'var(--muted)' }}>
          Atmos Live · Pessoas, Documentos, Atendimento e Comercial
        </p>
      </div>
    </div>
  )
}
