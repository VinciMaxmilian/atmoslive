import { useCallback, useEffect, useState } from 'react'
import api, { mensagemErro } from '../api'

const PAPEIS = [
  { valor: 'elaboracao', rotulo: 'Elaboração' },
  { valor: 'verificacao', rotulo: 'Verificação' },
  { valor: 'aprovacao', rotulo: 'Aprovação' },
  { valor: 'emissao', rotulo: 'Emissão' },
  { valor: 'recebimento', rotulo: 'Recebimento' },
]
const ROTULO_PAPEL = Object.fromEntries(PAPEIS.map(p => [p.valor, p.rotulo]))

function quando(iso) {
  return iso ? new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) : '—'
}

/**
 * Assinaturas da revisão (FASE 36). A assinatura interna é eletrônica simples
 * — a tela diz isso com o texto que vem do servidor, sem prometer validade
 * jurídica que ela não tem.
 */
export default function Assinaturas({ documentoId }) {
  const [assinaturas, setAssinaturas] = useState([])
  const [interna, setInterna] = useState(null)
  const [form, setForm] = useState({ papel: 'aprovacao', comentario: '', senha: '' })
  const [verificacoes, setVerificacoes] = useState({})
  const [revogando, setRevogando] = useState(null)
  const [motivo, setMotivo] = useState('')
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  const carregar = useCallback(async () => {
    try {
      const r = await api.get(`/documentos/${documentoId}/assinaturas`)
      setAssinaturas(r.data)
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Erro ao carregar assinaturas') })
    }
  }, [documentoId])

  useEffect(() => {
    carregar()
    api.get('/assinaturas/provedores')
      .then(r => setInterna(r.data.find(p => p.nome === 'interna') || null))
      .catch(() => {})
  }, [carregar])

  async function assinar(e) {
    e.preventDefault()
    try {
      await api.post(`/documentos/${documentoId}/assinaturas`, {
        papel: form.papel, comentario: form.comentario || null, senha: form.senha,
      })
      setForm(f => ({ ...f, comentario: '', senha: '' }))
      setMsg({ tipo: 'success', texto: 'Revisão assinada.' })
      await carregar()
    } catch (err) {
      setForm(f => ({ ...f, senha: '' }))
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Não foi possível assinar') })
    }
  }

  async function verificar(a) {
    try {
      const r = await api.get(`/assinaturas/${a.id}/verificar`)
      setVerificacoes(v => ({ ...v, [a.id]: r.data }))
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Erro ao verificar') })
    }
  }

  async function revogar(e) {
    e.preventDefault()
    try {
      await api.post(`/assinaturas/${revogando.id}/revogar`, { motivo })
      setRevogando(null)
      setMotivo('')
      await carregar()
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Erro ao revogar') })
    }
  }

  return (
    <div>
      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}
      {interna && <p className="muted" style={{ fontSize: 13 }} role="note">{interna.descricao}</p>}

      <form onSubmit={assinar} aria-label="Assinar revisão atual"
            style={{ display: 'flex', gap: 8, flexWrap: 'wrap', margin: '10px 0' }}>
        <select className="input" aria-label="Papel" value={form.papel}
                onChange={e => setForm({ ...form, papel: e.target.value })}>
          {PAPEIS.map(p => <option key={p.valor} value={p.valor}>{p.rotulo}</option>)}
        </select>
        <input className="input" aria-label="Comentário da assinatura" placeholder="Comentário (opcional)"
               value={form.comentario} onChange={e => setForm({ ...form, comentario: e.target.value })} />
        <input className="input" type="password" aria-label="Confirme sua senha" required
               placeholder="Confirme sua senha" autoComplete="current-password"
               value={form.senha} onChange={e => setForm({ ...form, senha: e.target.value })} />
        <button className="btn btn-primary" type="submit">Assinar revisão atual</button>
      </form>

      <table className="table">
        <thead>
          <tr><th>Rev</th><th>Signatário</th><th>Papel</th><th>Quando</th><th>Situação</th><th></th></tr>
        </thead>
        <tbody>
          {assinaturas.map(a => {
            const v = verificacoes[a.id]
            return (
              <tr key={a.id}>
                <td>{a.revisao}</td>
                <td>{a.signatario}{a.comentario && <div className="muted" style={{ fontSize: 12 }}>{a.comentario}</div>}</td>
                <td>{ROTULO_PAPEL[a.papel] || a.papel}</td>
                <td className="muted">{quando(a.assinado_em)}{a.ip && <div style={{ fontSize: 11 }}>{a.ip}</div>}</td>
                <td>
                  {a.status === 'revogada'
                    ? <span className="badge badge-gray" title={a.motivo_revogacao}>revogada por {a.revogada_por}</span>
                    : <span className="badge badge-green">válida</span>}
                  {v && (
                    <div style={{ fontSize: 12, marginTop: 4 }} role="status">
                      {v.valida
                        ? <span style={{ color: 'rgb(var(--c-ok))' }}>✓ registro e arquivos íntegros</span>
                        : <span style={{ color: 'rgb(var(--c-perigo))' }}>
                            ✗ {!v.registro_integro ? 'registro adulterado' : v.revogada ? 'revogada' : 'arquivos diferentes do assinado'}
                          </span>}
                      {v.arquivos.filter(x => x.situacao !== 'integro').map(x => (
                        <div key={x.id} className="muted">{x.nome}: {x.situacao}</div>
                      ))}
                    </div>
                  )}
                </td>
                <td style={{ whiteSpace: 'nowrap' }}>
                  <button className="btn btn-secondary btn-sm" onClick={() => verificar(a)}>Verificar</button>{' '}
                  {a.status !== 'revogada' && (
                    <button className="btn btn-danger btn-sm" onClick={() => setRevogando(a)}>Revogar</button>
                  )}
                </td>
              </tr>
            )
          })}
          {assinaturas.length === 0 && (
            <tr><td colSpan={6} className="muted">Nenhuma assinatura.</td></tr>
          )}
        </tbody>
      </table>

      {revogando && (
        <form onSubmit={revogar} className="card" aria-label="Revogar assinatura" style={{ marginTop: 12 }}>
          <p>Revogar a assinatura de <strong>{revogando.signatario}</strong>? O registro é mantido.</p>
          <input className="input" aria-label="Motivo da revogação" required minLength={3}
                 value={motivo} onChange={e => setMotivo(e.target.value)} />
          <div style={{ display: 'flex', gap: 8, marginTop: 8 }}>
            <button className="btn btn-danger" type="submit">Confirmar revogação</button>
            <button className="btn btn-secondary" type="button" onClick={() => setRevogando(null)}>Voltar</button>
          </div>
        </form>
      )}
    </div>
  )
}
