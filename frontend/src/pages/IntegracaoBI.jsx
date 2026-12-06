import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import ConfirmModal from '../components/ConfirmModal'
import api, { mensagemErro } from '../api'

function quando(iso) {
  return iso ? new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) : '—'
}

/**
 * Integração com BI (FASE 84): tokens de leitura e o catálogo de datasets.
 * O token vale só em /bi/datasets, enxerga o que o dono enxerga e aparece uma
 * única vez — depois só o prefixo.
 */
export default function IntegracaoBI() {
  const [tokens, setTokens] = useState([])
  const [datasets, setDatasets] = useState([])
  const [nome, setNome] = useState('')
  const [validade, setValidade] = useState(90)
  const [novo, setNovo] = useState(null)
  const [revogando, setRevogando] = useState(null)
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  async function carregar() {
    try {
      const [t, d] = await Promise.all([api.get('/bi/tokens'), api.get('/bi/datasets')])
      setTokens(t.data)
      setDatasets(d.data)
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Erro ao carregar') })
    }
  }

  useEffect(() => { carregar() }, [])

  async function criar(e) {
    e.preventDefault()
    try {
      const r = await api.post('/bi/tokens', { nome, validade_dias: Number(validade) })
      setNovo(r.data)
      setNome('')
      await carregar()
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Erro ao criar o token') })
    }
  }

  async function revogar() {
    const t = revogando
    setRevogando(null)
    try {
      await api.delete(`/bi/tokens/${t.id}`)
      await carregar()
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Erro ao revogar') })
    }
  }

  const base = `${window.location.origin}/api/bi/datasets`

  return (
    <Layout>
      <h1 className="page-title">Integração BI</h1>
      <p className="muted">
        Power BI, Metabase ou Grafana leem os datasets com um token de leitura no
        cabeçalho <code>Authorization: Bearer …</code>. O token só serve aqui, vê o que
        você vê e cada exportação fica na auditoria.
      </p>
      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      {novo && (
        <div className="alert alert-success" role="alert">
          <strong>Token criado — copie agora, ele não aparece de novo:</strong>
          <pre style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-all', margin: '6px 0' }}
               aria-label="Token criado">{novo.token}</pre>
          <button className="btn btn-secondary btn-sm" onClick={() => setNovo(null)}>Já copiei</button>
        </div>
      )}

      <section className="card" style={{ marginBottom: 16 }}>
        <h2 className="section-title">Meus tokens</h2>
        <form onSubmit={criar} style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 10 }}>
          <input className="input" aria-label="Nome do token" required minLength={2}
                 placeholder="Ex.: Power BI do controle" value={nome} onChange={e => setNome(e.target.value)} />
          <label className="form-label">Validade (dias)
            <input className="input" type="number" min={1} max={365} style={{ width: 90 }}
                   value={validade} onChange={e => setValidade(e.target.value)} />
          </label>
          <button className="btn btn-primary" type="submit">Criar token</button>
        </form>
        <table className="table">
          <thead><tr><th>Nome</th><th>Prefixo</th><th>Expira</th><th>Último uso</th><th></th></tr></thead>
          <tbody>
            {tokens.map(t => (
              <tr key={t.id}>
                <td>{t.nome}</td>
                <td><code>{t.prefixo}…</code></td>
                <td className="muted">{quando(t.expira_em)}</td>
                <td className="muted">{quando(t.ultimo_uso_em)}</td>
                <td>
                  {t.revogado_em
                    ? <span className="badge badge-gray">revogado</span>
                    : <button className="btn btn-danger btn-sm" onClick={() => setRevogando(t)}>Revogar</button>}
                </td>
              </tr>
            ))}
            {tokens.length === 0 && <tr><td colSpan={5} className="muted">Nenhum token.</td></tr>}
          </tbody>
        </table>
      </section>

      <section className="card">
        <h2 className="section-title">Datasets</h2>
        <p className="muted" style={{ fontSize: 13 }}>
          JSON ou CSV (<code>?formato=csv</code>). Carga incremental com
          <code> ?desde_id=</code> — o próximo cursor vem em <code>proximo_desde_id</code>.
        </p>
        {datasets.map(d => (
          <div key={d.nome} style={{ marginBottom: 12 }}>
            <strong>{d.nome}</strong> — <span className="muted">{d.descricao}</span>
            <div><code style={{ fontSize: 12 }}>{base}/{d.nome}</code></div>
            <div className="muted" style={{ fontSize: 12 }}>{d.colunas.join(', ')}</div>
          </div>
        ))}
      </section>

      {revogando && (
        <ConfirmModal title="Revogar token"
                      message={`Revogar "${revogando.nome}"? Painéis que o usam param de atualizar na hora.`}
                      confirmLabel="Revogar" onConfirm={revogar} onCancel={() => setRevogando(null)} />
      )}
    </Layout>
  )
}
