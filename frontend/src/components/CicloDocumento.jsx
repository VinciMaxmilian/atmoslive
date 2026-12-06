import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import api, { mensagemErro } from '../api'

const OPCOES = [
  { valor: 'VIG', rotulo: 'Vigente' },
  { valor: 'SUB', rotulo: 'Substituído' },
  { valor: 'OBS', rotulo: 'Obsoleto' },
  { valor: 'CAN', rotulo: 'Cancelado' },
]

/**
 * Faixa de status no topo do documento (FASE 38). Documento fora de uso
 * continua consultável, mas ninguém deve confundi-lo com o vigente — por isso
 * a faixa, o substituto em destaque e o motivo.
 *
 * O formulário de mudança fica recolhido: quem não tem `manage_metadata`
 * recebe 403 do servidor, que é quem decide.
 */
export default function CicloDocumento({ documentoId, onMudou }) {
  const [ciclo, setCiclo] = useState(null)
  const [aberto, setAberto] = useState(false)
  const [form, setForm] = useState({ status: 'OBS', motivo: '', substituido_por_id: '' })
  const [erro, setErro] = useState('')

  const carregar = useCallback(() => {
    api.get(`/documentos/${documentoId}/ciclo`).then(r => setCiclo(r.data)).catch(() => {})
  }, [documentoId])

  useEffect(() => { carregar() }, [carregar])

  async function salvar(e) {
    e.preventDefault()
    try {
      await api.post(`/documentos/${documentoId}/ciclo`, {
        status: form.status, motivo: form.motivo || null,
        substituido_por_id: form.status === 'SUB' ? Number(form.substituido_por_id) : null,
      })
      setAberto(false)
      setErro('')
      carregar()
      onMudou?.()
    } catch (err) {
      setErro(mensagemErro(err, 'Não foi possível mudar o status'))
    }
  }

  if (!ciclo) return null

  return (
    <div style={{ marginBottom: 12 }}>
      {!ciclo.vigente && (
        <div className="alert alert-error" role="alert" aria-label="Status do documento">
          <strong>Documento {ciclo.rotulo.toUpperCase()}.</strong>{' '}
          Não use para construção ou nova emissão.
          {ciclo.substituido_por && (
            <> Substituído por{' '}
              <Link to={`/documentos/${ciclo.substituido_por.id}`}>
                <strong>{ciclo.substituido_por.codigo}</strong> — {ciclo.substituido_por.titulo}
              </Link>.
            </>
          )}
          {ciclo.motivo && <div style={{ fontSize: 13 }}>Motivo: {ciclo.motivo}</div>}
        </div>
      )}
      {ciclo.substitui?.length > 0 && (
        <p className="muted" style={{ fontSize: 13 }}>
          Substitui:{' '}
          {ciclo.substitui.map((d, i) => (
            <span key={d.id}>{i > 0 && ', '}<Link to={`/documentos/${d.id}`}>{d.codigo}</Link></span>
          ))}
        </p>
      )}

      <button className="btn btn-link btn-sm" onClick={() => setAberto(a => !a)}>
        {aberto ? 'Cancelar mudança de status' : 'Alterar status documental'}
      </button>

      {aberto && (
        <form onSubmit={salvar} className="card" aria-label="Alterar status documental"
              style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', marginTop: 8 }}>
          {erro && <div className="alert alert-error" style={{ width: '100%' }}>{erro}</div>}
          <select className="input" aria-label="Novo status" value={form.status}
                  onChange={e => setForm({ ...form, status: e.target.value })}>
            {OPCOES.filter(o => o.valor !== ciclo.status_documental || o.valor === 'SUB')
              .map(o => <option key={o.valor} value={o.valor}>{o.rotulo}</option>)}
          </select>
          {form.status === 'SUB' && (
            <input className="input" type="number" min={1} required aria-label="ID do documento substituto"
                   placeholder="ID do substituto" value={form.substituido_por_id}
                   onChange={e => setForm({ ...form, substituido_por_id: e.target.value })} />
          )}
          <input className="input" aria-label="Motivo" placeholder="Motivo" style={{ flex: 1, minWidth: 200 }}
                 value={form.motivo} onChange={e => setForm({ ...form, motivo: e.target.value })} />
          <button className="btn btn-primary" type="submit">Aplicar</button>
        </form>
      )}
    </div>
  )
}
