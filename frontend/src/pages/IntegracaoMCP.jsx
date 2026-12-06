import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import ConfirmModal from '../components/ConfirmModal'
import api, { mensagemErro } from '../api'

function quando(iso) {
  return iso ? new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) : '—'
}

function situacao(t) {
  if (t.revogado_em) return 'revogado'
  if (t.expira_em && new Date(t.expira_em) < new Date()) return 'expirado'
  return null
}

/** Os três jeitos de ligar um cliente, com a URL desta instalação. */
function exemplos(url, token) {
  const valor = token || 'indoc_mcp_SEU_TOKEN'
  return [
    {
      titulo: 'Claude Code (HTTP)',
      texto: `claude mcp add --transport http thoth ${url} \\\n  --header "Authorization: Bearer ${valor}"`,
    },
    {
      titulo: 'Claude Desktop (claude_desktop_config.json, via mcp-remote)',
      texto: JSON.stringify({
        mcpServers: {
          thoth: {
            command: 'npx',
            args: ['-y', 'mcp-remote', url, '--header', 'Authorization:${INDOC_AUTH}'],
            env: { INDOC_AUTH: `Bearer ${valor}` },
          },
        },
      }, null, 2),
    },
    {
      titulo: 'stdio (na máquina com o backend e acesso ao banco)',
      texto: JSON.stringify({
        mcpServers: {
          thoth: {
            command: 'C:/thoth/backend/venv/Scripts/python.exe',
            args: ['C:/thoth/backend/mcp_server.py'],
            env: { INDOC_MCP_TOKEN: valor },
          },
        },
      }, null, 2),
    },
  ]
}

/**
 * Integração MCP (P6): tokens para clientes de IA externos (Claude Desktop,
 * Claude Code, agentes de outros sistemas). O token vale só em /mcp, só lê, vê
 * exatamente o que o dono vê e aparece uma única vez — depois só o prefixo.
 */
export default function IntegracaoMCP() {
  const [info, setInfo] = useState(null)
  const [tokens, setTokens] = useState([])
  const [nome, setNome] = useState('')
  const [validade, setValidade] = useState(90)
  const [novo, setNovo] = useState(null)
  const [revogando, setRevogando] = useState(null)
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  async function carregar() {
    try {
      const [i, t] = await Promise.all([api.get('/mcp/info'), api.get('/mcp/tokens')])
      setInfo(i.data)
      setTokens(t.data)
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Erro ao carregar') })
    }
  }

  useEffect(() => { carregar() }, [])

  async function criar(e) {
    e.preventDefault()
    setMsg({ tipo: '', texto: '' })
    try {
      const r = await api.post('/mcp/tokens', { nome, validade_dias: Number(validade) })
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
      await api.delete(`/mcp/tokens/${t.id}`)
      await carregar()
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Erro ao revogar') })
    }
  }

  const url = `${window.location.origin}/api/v1${info?.caminho || '/mcp'}`
  const desabilitado = info && !info.habilitado

  return (
    <Layout>
      <h1 className="page-title">Integração MCP</h1>
      <p className="muted">
        Clientes de IA compatíveis com MCP (Claude Desktop, Claude Code, agentes de outros
        sistemas) consultam o GED com um token seu. O token só serve em <code>/mcp</code>,
        só lê, enxerga exatamente o que você enxerga e cada chamada fica na auditoria.
      </p>
      {msg.texto && <div className={`alert alert-${msg.tipo}`} role="alert">{msg.texto}</div>}
      {desabilitado && (
        <div className="alert alert-info" role="status">
          Servidor MCP desabilitado nesta instalação (MCP_HABILITADO=false).
        </div>
      )}

      {novo && (
        <div className="alert alert-success" role="alert">
          <strong>Token criado — copie agora, ele não aparece de novo:</strong>
          <pre style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-all', margin: '6px 0' }}
               aria-label="Token criado">{novo.token}</pre>
          <button className="btn btn-secondary btn-sm" onClick={() => setNovo(null)}>Já copiei</button>
        </div>
      )}

      <section className="card" style={{ marginBottom: 16 }}>
        <h2 className="section-title">Meus tokens MCP</h2>
        {!desabilitado && (
          <form onSubmit={criar} style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 10 }}>
            <input className="input" aria-label="Nome do token" required minLength={2} maxLength={100}
                   placeholder="Ex.: Claude Desktop do notebook" value={nome}
                   onChange={e => setNome(e.target.value)} />
            <label className="form-label">Validade (dias)
              <input className="input" type="number" min={1} max={365} style={{ width: 90 }}
                     value={validade} onChange={e => setValidade(e.target.value)} />
            </label>
            <button className="btn btn-primary" type="submit">Criar token</button>
          </form>
        )}
        <table className="table">
          <thead><tr><th>Nome</th><th>Prefixo</th><th>Criado</th><th>Expira</th><th>Último uso</th><th></th></tr></thead>
          <tbody>
            {tokens.map(t => {
              const s = situacao(t)
              return (
                <tr key={t.id}>
                  <td>{t.nome}</td>
                  <td><code>{t.prefixo}…</code></td>
                  <td className="muted">{quando(t.criado_em)}</td>
                  <td className="muted">{quando(t.expira_em)}</td>
                  <td className="muted">{quando(t.ultimo_uso_em)}</td>
                  <td>
                    {s
                      ? <span className="badge badge-gray">{s}</span>
                      : <button className="btn btn-danger btn-sm" onClick={() => setRevogando(t)}>Revogar</button>}
                  </td>
                </tr>
              )
            })}
            {tokens.length === 0 && <tr><td colSpan={6} className="muted">Nenhum token.</td></tr>}
          </tbody>
        </table>
      </section>

      <section className="card" style={{ marginBottom: 16 }}>
        <h2 className="section-title">Configurar o cliente</h2>
        <p className="muted" style={{ fontSize: 13 }}>
          Endereço do servidor: <code>{url}</code>
          {info && <> · protocolo {info.versoes?.[0]} · até {info.limite_por_hora || '∞'} chamadas por hora</>}
        </p>
        {exemplos(url, novo?.token).map(ex => (
          <div key={ex.titulo} style={{ marginBottom: 12 }}>
            <div className="kicker">{ex.titulo}</div>
            <pre style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-all', fontSize: 12 }}>{ex.texto}</pre>
          </div>
        ))}
      </section>

      {info?.ferramentas?.length > 0 && (
        <section className="card">
          <h2 className="section-title">Ferramentas expostas</h2>
          <p className="muted" style={{ fontSize: 13 }}>Todas somente leitura, com a sua permissão.</p>
          <ul style={{ margin: 0, paddingLeft: 18 }}>
            {info.ferramentas.map(f => (
              <li key={f.nome}><code>{f.nome}</code> — <span className="muted">{f.descricao}</span></li>
            ))}
          </ul>
        </section>
      )}

      {revogando && (
        <ConfirmModal title="Revogar token"
                      message={`Revogar "${revogando.nome}"? O cliente que o usa perde o acesso na hora.`}
                      confirmLabel="Revogar" onConfirm={revogar} onCancel={() => setRevogando(null)} />
      )}
    </Layout>
  )
}
