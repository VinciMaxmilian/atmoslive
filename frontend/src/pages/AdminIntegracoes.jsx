import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import api, { mensagemErro } from '../api'

function quando(iso) {
  return iso ? new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) : '—'
}

const COR = { entregue: 'badge-green', pendente: 'badge-orange', morta: 'badge-red' }

/**
 * Webhooks e provedores de integração (FASES 55 e 56). Cada entrega é
 * assinada com HMAC; falha volta em 1, 2, 4, 8, 16 min e, esgotada, vai para
 * a dead-letter, de onde se reenvia daqui.
 */
export default function AdminIntegracoes() {
  const [provedores, setProvedores] = useState([])
  const [eventos, setEventos] = useState([])
  const [webhooks, setWebhooks] = useState([])
  const [form, setForm] = useState({ nome: '', url: '', eventos: [] })
  const [segredo, setSegredo] = useState(null)
  const [aberto, setAberto] = useState(null)
  const [entregas, setEntregas] = useState([])
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  async function carregar() {
    try {
      const [p, e, w] = await Promise.all([
        api.get('/integracoes/provedores'), api.get('/integracoes/eventos'), api.get('/integracoes/webhooks'),
      ])
      setProvedores(p.data); setEventos(e.data); setWebhooks(w.data)
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Erro ao carregar integrações') })
    }
  }
  useEffect(() => { carregar() }, [])

  async function verEntregas(w) {
    setAberto(w)
    setEntregas((await api.get(`/integracoes/webhooks/${w.id}/entregas`)).data)
  }

  async function criar(e) {
    e.preventDefault()
    try {
      const r = await api.post('/integracoes/webhooks', form)
      setSegredo(r.data.segredo)
      setForm({ nome: '', url: '', eventos: [] })
      carregar()
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Erro ao criar o webhook') })
    }
  }

  async function acao(fn, texto) {
    try {
      await fn()
      if (texto) setMsg({ tipo: 'success', texto })
      await carregar()
      if (aberto) await verEntregas(aberto)
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Operação não realizada') })
    }
  }

  const alternar = ev => setForm(f => ({
    ...f, eventos: f.eventos.includes(ev) ? f.eventos.filter(x => x !== ev) : [...f.eventos, ev],
  }))

  return (
    <Layout>
      <h1 className="page-title">Integrações</h1>
      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      <section className="card" style={{ marginBottom: 16 }}>
        <h2 className="section-title">Provedores</h2>
        <table className="table">
          <thead><tr><th>Provedor</th><th>Situação</th><th>Eventos</th></tr></thead>
          <tbody>
            {provedores.map(p => (
              <tr key={p.nome}>
                <td>{p.rotulo}</td>
                <td>{p.configurado
                  ? <span className="badge badge-green">configurado</span>
                  : <span className="badge badge-gray">não configurado</span>}</td>
                <td className="muted">{p.eventos.join(', ') || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="muted" style={{ fontSize: 12 }}>
          Provedores são configurados por variável de ambiente (SMTP_*, TEAMS_WEBHOOK_URL) — segredo
          não passa por esta tela.
        </p>
      </section>

      <section className="card">
        <h2 className="section-title">Webhooks</h2>
        {segredo && (
          <div className="alert alert-success" role="alert">
            Segredo do HMAC — copie agora, não aparece de novo:
            <pre aria-label="Segredo do webhook" style={{ wordBreak: 'break-all', whiteSpace: 'pre-wrap' }}>{segredo}</pre>
            <button className="btn btn-secondary btn-sm" onClick={() => setSegredo(null)}>Já copiei</button>
          </div>
        )}
        <form onSubmit={criar} aria-label="Novo webhook" style={{ display: 'grid', gap: 8, marginBottom: 12 }}>
          <input className="input" aria-label="Nome do webhook" required minLength={2} placeholder="Nome"
                 value={form.nome} onChange={e => setForm({ ...form, nome: e.target.value })} />
          <input className="input" aria-label="URL do webhook" required type="url" placeholder="https://…"
                 value={form.url} onChange={e => setForm({ ...form, url: e.target.value })} />
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
            {eventos.map(ev => (
              <label key={ev} className="perm-check">
                <input type="checkbox" checked={form.eventos.includes(ev)} onChange={() => alternar(ev)} /> {ev}
              </label>
            ))}
          </div>
          <button className="btn btn-primary" type="submit" disabled={!form.eventos.length}>Criar webhook</button>
        </form>

        <table className="table">
          <thead><tr><th>Nome</th><th>URL</th><th>Eventos</th><th>Situação</th><th></th></tr></thead>
          <tbody>
            {webhooks.map(w => (
              <tr key={w.id}>
                <td>{w.nome}</td><td className="muted" style={{ wordBreak: 'break-all' }}>{w.url}</td>
                <td className="muted">{w.eventos.join(', ')}</td>
                <td>{w.ativo ? 'ativo' : 'inativo'}</td>
                <td style={{ whiteSpace: 'nowrap' }}>
                  <button className="btn btn-secondary btn-sm" onClick={() => verEntregas(w)}>Entregas</button>{' '}
                  <button className="btn btn-secondary btn-sm"
                          onClick={() => acao(() => api.post(`/integracoes/webhooks/${w.id}/testar`), 'Ping enviado.')}>
                    Testar
                  </button>{' '}
                  {w.ativo && (
                    <button className="btn btn-danger btn-sm"
                            onClick={() => acao(() => api.delete(`/integracoes/webhooks/${w.id}`), 'Webhook desativado.')}>
                      Desativar
                    </button>
                  )}
                </td>
              </tr>
            ))}
            {webhooks.length === 0 && <tr><td colSpan={5} className="muted">Nenhum webhook.</td></tr>}
          </tbody>
        </table>

        {aberto && (
          <div aria-label="Entregas" style={{ marginTop: 12 }}>
            <h3 style={{ fontSize: 14 }}>Entregas de {aberto.nome}</h3>
            <table className="table">
              <thead><tr><th>Evento</th><th>Situação</th><th>Tentativas</th><th>HTTP</th><th>Erro</th><th>Quando</th><th></th></tr></thead>
              <tbody>
                {entregas.map(e => (
                  <tr key={e.id}>
                    <td>{e.evento}</td>
                    <td><span className={`badge ${COR[e.status]}`}>{e.status}</span></td>
                    <td>{e.tentativas}</td><td>{e.ultimo_status_http ?? '—'}</td>
                    <td className="muted" style={{ fontSize: 12 }}>{e.ultimo_erro || ''}</td>
                    <td className="muted">{quando(e.criada_em)}</td>
                    <td>{e.status !== 'entregue' && (
                      <button className="btn btn-secondary btn-sm"
                              onClick={() => acao(() => api.post(`/integracoes/entregas/${e.id}/reenviar`))}>
                        Reenviar
                      </button>
                    )}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </Layout>
  )
}
