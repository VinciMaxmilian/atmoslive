import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import Layout from '../components/Layout'
import GlassTabs from '../components/GlassTabs'
import api, { baixarDe, mensagemErro } from '../api'

const ABAS = [
  { key: 'tarefas', label: 'Comigo agora', icon: '📥' },
  { key: 'meus', label: 'Que abri', icon: '🗂️' },
  { key: 'todos', label: 'Todos que vejo', icon: '🔎' },
]

const STATUS = { aberto: 'badge-blue', concluido: 'badge-green', cancelado: 'badge-gray' }

function erroApi(err, padrao) {
  const d = err?.response?.data?.detail
  if (d && typeof d === 'object' && d.erros) return { texto: d.mensagem, erros: d.erros }
  return { texto: typeof d === 'string' ? d : mensagemErro(err, padrao), erros: {} }
}

function quando(iso) {
  return iso ? new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) : '—'
}

/** Processos genéricos (FASE 49): MOC, não conformidade, solicitações... */
export default function Processos() {
  const { id } = useParams()
  return id ? <DetalheProcesso id={id} /> : <ListaProcessos />
}

function ListaProcessos() {
  const [aba, setAba] = useState('tarefas')
  const [itens, setItens] = useState([])
  const [definicoes, setDefinicoes] = useState([])
  const [novo, setNovo] = useState(null)
  const [erro, setErro] = useState('')

  useEffect(() => {
    api.get('/processos/definicoes').then(r => setDefinicoes(r.data)).catch(() => {})
  }, [])

  useEffect(() => {
    api.get('/processos', { params: { escopo: aba } })
      .then(r => setItens(r.data)).catch(err => setErro(mensagemErro(err, 'Erro ao listar')))
  }, [aba])

  return (
    <Layout>
      <h1 className="page-title">Processos</h1>
      {erro && <div className="alert alert-error">{erro}</div>}
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', margin: '10px 0' }}>
        {definicoes.map(d => (
          <button key={d.id} className="btn btn-primary btn-sm" onClick={() => setNovo(d)}>
            + {d.nome}
          </button>
        ))}
      </div>
      {novo && <NovoProcesso definicao={novo} onCancelar={() => setNovo(null)} />}
      <div className="card">
        <GlassTabs tabs={ABAS} active={aba} onChange={setAba} />
        <table className="table">
          <thead><tr><th>Número</th><th>Título</th><th>Tipo</th><th>Etapa</th><th>Situação</th><th>Aberto em</th></tr></thead>
          <tbody>
            {itens.map(p => (
              <tr key={p.id}>
                <td><Link to={`/processos/${p.id}`}><strong>{p.numero}</strong></Link></td>
                <td>{p.titulo}</td>
                <td className="muted">{p.definicao}</td>
                <td>{p.atividade || '—'}{p.minha_vez && <span className="badge badge-orange" style={{ marginLeft: 6 }}>sua vez</span>}</td>
                <td><span className={`badge ${STATUS[p.status]}`}>{p.status}</span></td>
                <td className="muted">{quando(p.criado_em)}</td>
              </tr>
            ))}
            {itens.length === 0 && <tr><td colSpan={6} className="muted">Nada por aqui.</td></tr>}
          </tbody>
        </table>
      </div>
    </Layout>
  )
}

function CamposProcesso({ campos, valores, onChange, erros = {}, leitura = false }) {
  return (
    <div className="grid-2">
      {campos.map(c => (
        <label key={c.chave} className="form-label">
          {c.nome || c.chave}{c.obrigatorio && <span style={{ color: 'rgb(var(--c-perigo))' }}> *</span>}
          {leitura
            ? <div className="form-control" style={{ background: 'transparent' }}>{valores[c.chave] ?? '—'}</div>
            : c.tipo === 'select'
              ? <select className="input" value={valores[c.chave] ?? ''} onChange={e => onChange(c.chave, e.target.value)}>
                  <option value="">Selecione…</option>
                  {(c.opcoes || []).map(o => <option key={o} value={o}>{o}</option>)}
                </select>
              : <input className="input" type={c.tipo === 'date' ? 'date' : 'text'}
                       value={valores[c.chave] ?? ''} onChange={e => onChange(c.chave, e.target.value)} />}
          {erros[c.chave] && <small role="alert" style={{ color: 'rgb(var(--c-perigo))' }}>{erros[c.chave]}</small>}
        </label>
      ))}
    </div>
  )
}

function NovoProcesso({ definicao, onCancelar }) {
  const [titulo, setTitulo] = useState('')
  const [valores, setValores] = useState({})
  const [erro, setErro] = useState({ texto: '', erros: {} })
  const nav = useNavigate()

  async function iniciar(e) {
    e.preventDefault()
    try {
      const r = await api.post('/processos', { definicao_id: definicao.id, titulo, valores })
      nav(`/processos/${r.data.id}`)
    } catch (err) {
      setErro(erroApi(err, 'Não foi possível abrir o processo'))
    }
  }

  return (
    <form onSubmit={iniciar} className="card" aria-label="Novo processo" style={{ marginBottom: 16 }}>
      <h2 className="section-title">{definicao.nome}</h2>
      {erro.texto && <div className="alert alert-error">{erro.texto}</div>}
      <label className="form-label">Título
        <input className="input" required minLength={3} value={titulo} onChange={e => setTitulo(e.target.value)} />
      </label>
      <CamposProcesso campos={definicao.campos} valores={valores} erros={erro.erros}
                      onChange={(k, v) => setValores(p => ({ ...p, [k]: v }))} />
      <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
        <button className="btn btn-primary" type="submit">Abrir processo</button>
        <button className="btn btn-secondary" type="button" onClick={onCancelar}>Cancelar</button>
      </div>
    </form>
  )
}

function DetalheProcesso({ id }) {
  const [p, setP] = useState(null)
  const [obs, setObs] = useState('')
  const [erro, setErro] = useState('')

  async function carregar() {
    try { setP((await api.get(`/processos/${id}`)).data) } catch (err) {
      setErro(mensagemErro(err, 'Processo não encontrado'))
    }
  }
  useEffect(() => { carregar() }, [id])

  async function agir(acao) {
    try {
      setP((await api.post(`/processos/${id}/acoes`, { acao, observacao: obs || null })).data)
      setObs('')
      setErro('')
    } catch (err) {
      setErro(erroApi(err, 'Ação não executada').texto)
    }
  }

  async function anexar(e) {
    const arquivo = e.target.files?.[0]
    if (!arquivo) return
    const corpo = new FormData()
    corpo.append('arquivo', arquivo)
    try {
      await api.post(`/processos/${id}/anexos`, corpo)
      carregar()
    } catch (err) {
      setErro(mensagemErro(err, 'Erro ao anexar'))
    }
  }

  if (!p) return <Layout>{erro ? <div className="alert alert-error">{erro}</div> : <p className="muted">Carregando…</p>}</Layout>

  return (
    <Layout>
      <Link to="/processos" className="muted">← Processos</Link>
      <h1 className="page-title">{p.numero} — {p.titulo}</h1>
      <p className="muted">
        {p.definicao} · aberto por {p.originador} em {quando(p.criado_em)} ·{' '}
        <span className={`badge ${STATUS[p.status]}`}>{p.status}</span>
      </p>
      {erro && <div className="alert alert-error">{erro}</div>}

      {p.status === 'aberto' && (
        <section className="card" aria-label="Etapa atual" style={{ marginBottom: 16 }}>
          <strong>Etapa: {p.atividade}</strong>
          {p.vence_em && <span className="muted"> · vence {quando(p.vence_em)}</span>}
          <div className="muted" style={{ fontSize: 13 }}>Com: {p.detentores.join(', ') || 'qualquer pessoa com acesso'}</div>
          {p.minha_vez && (
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 10 }}>
              <input className="input" aria-label="Observação" placeholder="Observação (opcional)"
                     value={obs} onChange={e => setObs(e.target.value)} style={{ flex: 1, minWidth: 200 }} />
              {p.acoes.map(a => (
                <button key={a} className="btn btn-primary" onClick={() => agir(a)}>{a}</button>
              ))}
            </div>
          )}
        </section>
      )}

      <section className="card" style={{ marginBottom: 16 }}>
        <h2 className="section-title">Dados</h2>
        <CamposProcesso campos={p.campos} valores={p.valores} leitura />
      </section>

      <section className="card" style={{ marginBottom: 16 }}>
        <h2 className="section-title">Anexos</h2>
        <ul>
          {p.anexos.map(a => (
            <li key={a.id}>
              <button className="btn btn-link" onClick={() => baixarDe(`/processos/${p.id}/anexos/${a.id}`, a.nome)}>{a.nome}</button>
              <span className="muted"> · {a.enviado_por} · {quando(a.enviado_em)}</span>
            </li>
          ))}
          {p.anexos.length === 0 && <li className="muted">Nenhum anexo.</li>}
        </ul>
        {p.status === 'aberto' && <input type="file" aria-label="Anexar arquivo" onChange={anexar} />}
      </section>

      <section className="card">
        <h2 className="section-title">Histórico</h2>
        <table className="table">
          <thead><tr><th>Etapa</th><th>Aberta</th><th>Concluída</th><th>Ação</th><th>Por</th><th>Observação</th></tr></thead>
          <tbody>
            {p.tarefas.map(t => (
              <tr key={t.id}>
                <td>{t.atividade}</td><td className="muted">{quando(t.aberta_em)}</td>
                <td className="muted">{quando(t.concluida_em)}</td><td>{t.acao || '—'}</td>
                <td>{t.executada_por || '—'}</td><td className="muted">{t.observacao || ''}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </Layout>
  )
}
