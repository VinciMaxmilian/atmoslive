import { useCallback, useEffect, useState } from 'react'
import Layout from '../components/Layout'
import ConfirmModal from '../components/ConfirmModal'
import api, { mensagemErro } from '../api'
import { useAuth } from '../contexts/AuthContext'

function quando(iso) {
  return iso ? new Date(iso).toLocaleDateString('pt-BR') : '—'
}

export default function Delegacoes() {
  const { user } = useAuth()
  const [delegacoes, setDelegacoes] = useState([])
  const [usuarios, setUsuarios] = useState([])
  const [carregando, setCarregando] = useState(true)
  const [incluirEncerradas, setIncluirEncerradas] = useState(false)
  const [msg, setMsg] = useState({ tipo: '', texto: '' })
  const [confirmRevogar, setConfirmRevogar] = useState(null)
  const [form, setForm] = useState({ delegado_id: '', fim: '', motivo: '' })

  const carregar = useCallback(async () => {
    setCarregando(true)
    try {
      const r = await api.get('/delegacoes', {
        params: { incluir_encerradas: incluirEncerradas },
      })
      setDelegacoes(r.data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao carregar delegações'))
    } finally {
      setCarregando(false)
    }
  }, [incluirEncerradas])

  useEffect(() => { carregar() }, [carregar])
  useEffect(() => {
    api.get('/usuarios').then(r => setUsuarios(r.data)).catch(() => {})
  }, [])

  function flash(tipo, texto) {
    setMsg({ tipo, texto })
    setTimeout(() => setMsg({ tipo: '', texto: '' }), 5000)
  }

  async function delegar(e) {
    e.preventDefault()
    try {
      await api.post('/delegacoes', {
        delegado_id: Number(form.delegado_id),
        fim: form.fim ? new Date(form.fim).toISOString() : null,
        motivo: form.motivo || null,
      })
      setForm({ delegado_id: '', fim: '', motivo: '' })
      await carregar()
      flash('success', 'Delegação criada.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao delegar'))
    }
  }

  async function revogar() {
    try {
      await api.delete(`/delegacoes/${confirmRevogar.id}`)
      flash('success', 'Delegação encerrada.')
      await carregar()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao revogar'))
    } finally {
      setConfirmRevogar(null)
    }
  }

  const concedidas = delegacoes.filter(d => d.titular_id === user?.id)
  const recebidas = delegacoes.filter(d => d.delegado_id === user?.id)

  function Tabela({ lista, mostrarTitular }) {
    if (lista.length === 0) return <p className="muted">Nenhuma.</p>
    return (
      <table className="table">
        <thead>
          <tr>
            <th>{mostrarTitular ? 'De' : 'Para'}</th>
            <th>Escopo</th><th>Início</th><th>Fim</th>
            <th>Motivo</th><th>Situação</th><th></th>
          </tr>
        </thead>
        <tbody>
          {lista.map(d => (
            <tr key={d.id} className={d.vigente ? '' : 'linha-inativa'}>
              <td>{mostrarTitular ? d.titular : d.delegado}</td>
              <td>
                {d.documento_id
                  ? `Documento #${d.documento_id}`
                  : d.atividade_id
                    ? `Atividade #${d.atividade_id}`
                    : 'Tudo'}
              </td>
              <td>{quando(d.inicio)}</td>
              <td>{d.fim ? quando(d.fim) : 'sem prazo'}</td>
              <td>{d.motivo || '—'}</td>
              <td>
                <span className={`badge ${d.vigente ? 'badge-green' : 'badge-gray'}`}>
                  {d.vigente ? 'vigente' : d.revogada_em ? 'revogada' : 'encerrada'}
                </span>
              </td>
              <td>
                {d.vigente && d.titular_id === user?.id && (
                  <button className="btn btn-danger btn-sm"
                          onClick={() => setConfirmRevogar(d)}>
                    Revogar
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    )
  }

  return (
    <Layout>
      <h1 className="page-title">Delegações</h1>
      <p className="muted">
        Delegar não transfere a responsabilidade: você continua respondendo pelo
        que é seu. O delegado ganha a capacidade de agir em seu nome.
      </p>

      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      <form className="card form-inline" onSubmit={delegar}>
        <select value={form.delegado_id} required
                onChange={e => setForm(f => ({ ...f, delegado_id: e.target.value }))}>
          <option value="">Delegar para…</option>
          {usuarios.filter(u => u.id !== user?.id).map(u => (
            <option key={u.id} value={u.id}>{u.username}</option>
          ))}
        </select>
        <label className="form-label">
          Até
          <input type="date" value={form.fim}
                 onChange={e => setForm(f => ({ ...f, fim: e.target.value }))} />
        </label>
        <input placeholder="Motivo (ex.: férias)" value={form.motivo}
               onChange={e => setForm(f => ({ ...f, motivo: e.target.value }))} />
        <button className="btn btn-primary" disabled={!form.delegado_id}>
          Delegar
        </button>
      </form>

      <label className="perm-check">
        <input type="checkbox" checked={incluirEncerradas}
               onChange={e => setIncluirEncerradas(e.target.checked)} />
        Mostrar encerradas
      </label>

      {carregando ? <p>Carregando…</p> : (
        <>
          <h3>Que eu concedi</h3>
          <Tabela lista={concedidas} mostrarTitular={false} />

          <h3>Que eu recebi</h3>
          <Tabela lista={recebidas} mostrarTitular />
        </>
      )}

      {confirmRevogar && (
        <ConfirmModal
          title="Encerrar esta delegação?"
          message="O registro é preservado — é evidência de quem podia agir. Só a vigência termina."
          confirmLabel="Encerrar"
          danger={false}
          onCancel={() => setConfirmRevogar(null)}
          onConfirm={revogar}
        />
      )}
    </Layout>
  )
}
