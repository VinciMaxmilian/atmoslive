import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import Layout from '../components/Layout'
import api, { mensagemErro } from '../api'
import { useAuth } from '../contexts/AuthContext'
import { formatarDataHora } from '../components/atmos/ui'

const MINIMO = 8

/** Casca das telas públicas (mesmo cartão do login). */
function Cartao({ titulo, sub, children }) {
  return (
    <div className="login-wrapper">
      <div className="login-card">
        <div className="login-brand">Atmos Live</div>
        <h1 className="login-titulo">{titulo}</h1>
        {sub && <p className="login-sub">{sub}</p>}
        {children}
        <p className="login-rodape"><Link to="/login">Voltar ao login</Link></p>
      </div>
    </div>
  )
}

/** Nova senha + confirmação, com as regras visíveis antes do envio. */
function CamposSenha({ senha, confirma, setSenha, setConfirma, rotulo = 'Nova senha', autoFocus = true }) {
  return (
    <>
      <div className="form-group">
        <label className="form-label" htmlFor="senha-nova">{rotulo}</label>
        <input id="senha-nova" className="form-control" type="password" autoComplete="new-password" autoFocus={autoFocus}
               minLength={MINIMO} required value={senha} onChange={e => setSenha(e.target.value)} />
        <small className="muted">Pelo menos {MINIMO} caracteres. Não use seu usuário nem seu e-mail.</small>
      </div>
      <div className="form-group">
        <label className="form-label" htmlFor="senha-confirma">Repita a nova senha</label>
        <input id="senha-confirma" className="form-control" type="password" autoComplete="new-password"
               minLength={MINIMO} required value={confirma} onChange={e => setConfirma(e.target.value)} />
      </div>
    </>
  )
}

function conferir(senha, confirma) {
  if (senha.length < MINIMO) return `A senha precisa ter pelo menos ${MINIMO} caracteres.`
  if (senha !== confirma) return 'As duas senhas não são iguais.'
  return ''
}

/** "Esqueci minha senha": pede o link por e-mail. A resposta é sempre a mesma. */
export function EsqueciSenha() {
  const [login, setLogin] = useState('')
  const [opcoes, setOpcoes] = useState(null)
  const [mensagem, setMensagem] = useState('')
  const [erro, setErro] = useState('')
  const [enviando, setEnviando] = useState(false)

  useEffect(() => {
    api.get('/auth/senha/opcoes').then(r => setOpcoes(r.data)).catch(() => setOpcoes({ email_disponivel: false }))
  }, [])

  async function enviar(e) {
    e.preventDefault()
    setErro(''); setEnviando(true)
    try {
      const r = await api.post('/auth/senha/esqueci', { login: login.trim() })
      setMensagem(r.data.mensagem)
    } catch (err) {
      setErro(mensagemErro(err, 'Não foi possível enviar agora. Tente de novo.'))
    } finally {
      setEnviando(false)
    }
  }

  if (opcoes && !opcoes.email_disponivel) {
    return (
      <Cartao titulo="Esqueci minha senha">
        <div className="alert alert-info">
          Este servidor não envia e-mails. Peça ao administrador da sua empresa um link para criar uma nova senha:
          ele gera o link em Administração → Usuários.
        </div>
      </Cartao>
    )
  }
  return (
    <Cartao titulo="Esqueci minha senha" sub="Informe seu usuário ou e-mail. Se a conta existir, enviamos um link para criar uma nova senha.">
      {mensagem ? <div className="alert alert-success">{mensagem}</div> : (
        <form onSubmit={enviar}>
          {erro && <div className="alert alert-error">{erro}</div>}
          <div className="form-group">
            <label className="form-label" htmlFor="esqueci-login">Usuário ou e-mail</label>
            <input id="esqueci-login" className="form-control" autoFocus autoComplete="username" required
                   value={login} onChange={e => setLogin(e.target.value)} />
          </div>
          <button className="btn btn-primary w-full login-botao" type="submit" disabled={enviando || !opcoes}>
            {enviando ? 'Enviando…' : 'Enviar link'}
          </button>
        </form>
      )}
    </Cartao>
  )
}

/** Página do link (convite de primeiro acesso ou redefinição). */
export function DefinirSenha() {
  const [params] = useSearchParams()
  const token = params.get('token') || ''
  const navigate = useNavigate()
  const [info, setInfo] = useState(null)
  const [invalido, setInvalido] = useState('')
  const [senha, setSenha] = useState('')
  const [confirma, setConfirma] = useState('')
  const [erro, setErro] = useState('')
  const [enviando, setEnviando] = useState(false)
  const [pronto, setPronto] = useState(null)

  useEffect(() => {
    if (!token) { setInvalido('Link incompleto. Abra o link exatamente como recebeu.'); return }
    api.get('/auth/senha/token', { params: { token } })
      .then(r => setInfo(r.data))
      .catch(err => setInvalido(mensagemErro(err, 'Link inválido ou expirado. Peça um novo.')))
  }, [token])

  async function enviar(e) {
    e.preventDefault()
    const problema = conferir(senha, confirma)
    if (problema) { setErro(problema); return }
    setErro(''); setEnviando(true)
    try {
      const r = await api.post('/auth/senha/definir', { token, senha })
      setPronto(r.data.username)
    } catch (err) {
      setErro(mensagemErro(err, 'Não foi possível salvar a senha.'))
    } finally {
      setEnviando(false)
    }
  }

  if (invalido) {
    return (
      <Cartao titulo="Link indisponível">
        <div className="alert alert-error">{invalido}</div>
        <p className="muted text-sm">Os links valem uma vez só e por tempo limitado. <Link to="/esqueci-senha">Pedir um novo link</Link> ou fale com o administrador.</p>
      </Cartao>
    )
  }
  if (pronto) {
    return (
      <Cartao titulo="Senha criada">
        <div className="alert alert-success">Tudo certo, <strong>{pronto}</strong>. Agora entre com seu usuário e a nova senha.</div>
        <button className="btn btn-primary w-full login-botao" type="button" onClick={() => navigate('/login', { state: { username: pronto } })}>Ir para o login</button>
      </Cartao>
    )
  }
  if (!info) return <Cartao titulo="Carregando…" />
  const convite = info.tipo === 'convite'
  return (
    <Cartao titulo={convite ? 'Bem-vindo ao Atmos Live' : 'Criar nova senha'}
            sub={convite ? 'Crie sua senha para o primeiro acesso.' : 'Escolha uma nova senha para sua conta.'}>
      <form onSubmit={enviar}>
        {erro && <div className="alert alert-error">{erro}</div>}
        <div className="form-group">
          <label className="form-label" htmlFor="definir-usuario">Seu usuário</label>
          <input id="definir-usuario" className="form-control" readOnly value={info.username} autoComplete="username" />
        </div>
        <CamposSenha senha={senha} confirma={confirma} setSenha={setSenha} setConfirma={setConfirma} />
        <button className="btn btn-primary w-full login-botao" type="submit" disabled={enviando}>
          {enviando ? 'Salvando…' : convite ? 'Criar senha' : 'Salvar nova senha'}
        </button>
        <p className="muted text-sm" style={{ marginTop: 10 }}>Este link vale até {formatarDataHora(info.expira_em)}.</p>
      </form>
    </Cartao>
  )
}

/** Trocar a própria senha, logado. Encerra as outras sessões. */
export function TrocarSenha() {
  const { user } = useAuth()
  const [atual, setAtual] = useState('')
  const [senha, setSenha] = useState('')
  const [confirma, setConfirma] = useState('')
  const [erro, setErro] = useState('')
  const [ok, setOk] = useState('')
  const [enviando, setEnviando] = useState(false)

  async function enviar(e) {
    e.preventDefault()
    const problema = conferir(senha, confirma) || (senha === atual ? 'A nova senha precisa ser diferente da atual.' : '')
    if (problema) { setErro(problema); return }
    setErro(''); setOk(''); setEnviando(true)
    try {
      const r = await api.post('/auth/senha/trocar', { senha_atual: atual, nova_senha: senha })
      const n = r.data.sessoes_encerradas
      setOk(`Senha trocada.${n ? ` ${n} sessão(ões) em outros aparelhos foram encerradas.` : ''}`)
      setAtual(''); setSenha(''); setConfirma('')
    } catch (err) {
      setErro(mensagemErro(err, 'Não foi possível trocar a senha.'))
    } finally {
      setEnviando(false)
    }
  }

  return (
    <Layout>
      <h1 className="page-title">Trocar senha</h1>
      <p className="muted">Conta <strong>{user?.username}</strong>. Ao trocar, as sessões abertas em outros aparelhos são encerradas; esta continua.</p>
      <form className="card" style={{ maxWidth: 480 }} onSubmit={enviar}>
        {erro && <div className="alert alert-error">{erro}</div>}
        {ok && <div className="alert alert-success">{ok}</div>}
        <div className="form-group">
          <label className="form-label" htmlFor="senha-atual">Senha atual</label>
          <input id="senha-atual" className="form-control" type="password" autoComplete="current-password" required autoFocus
                 value={atual} onChange={e => setAtual(e.target.value)} />
        </div>
        <CamposSenha senha={senha} confirma={confirma} setSenha={setSenha} setConfirma={setConfirma} autoFocus={false} />
        <button className="btn btn-primary" type="submit" disabled={enviando}>{enviando ? 'Salvando…' : 'Trocar senha'}</button>
      </form>
    </Layout>
  )
}
