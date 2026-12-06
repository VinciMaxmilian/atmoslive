import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../components/Layout'
import api, { mensagemErro } from '../api'

const TIPOS = ['text', 'textarea', 'number', 'moeda', 'date', 'select', 'checkbox', 'usuario']
const LINHA = { chave: '', nome: '', tipo: 'text', obrigatorio: false, opcoes: '' }

/**
 * Definições de processo (FASE 49): código (prefixo do número), formulário e
 * fluxo. O fluxo é desenhado no editor visual de workflow — o mesmo dos
 * documentos.
 */
export default function AdminProcessos() {
  const [definicoes, setDefinicoes] = useState([])
  const [fluxos, setFluxos] = useState([])
  const [form, setForm] = useState({ codigo: '', nome: '', descricao: '', fluxo_id: '' })
  const [campos, setCampos] = useState([{ ...LINHA }])
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  async function carregar() {
    const [d, f] = await Promise.all([
      api.get('/processos/definicoes', { params: { incluir_inativas: true } }),
      api.get('/workflow/fluxos'),
    ])
    setDefinicoes(d.data)
    setFluxos(f.data)
  }
  useEffect(() => { carregar().catch(() => {}) }, [])

  const setCampo = (i, k, v) => setCampos(cs => cs.map((c, j) => (j === i ? { ...c, [k]: v } : c)))

  async function criar(e) {
    e.preventDefault()
    try {
      await api.post('/processos/definicoes', {
        ...form, fluxo_id: Number(form.fluxo_id),
        campos: campos.filter(c => c.chave).map(c => ({
          chave: c.chave, nome: c.nome || c.chave, tipo: c.tipo, obrigatorio: c.obrigatorio,
          ...(c.tipo === 'select' ? { opcoes: c.opcoes.split(';').map(s => s.trim()).filter(Boolean) } : {}),
        })),
      })
      setMsg({ tipo: 'success', texto: `Processo ${form.codigo} criado.` })
      setForm({ codigo: '', nome: '', descricao: '', fluxo_id: '' })
      setCampos([{ ...LINHA }])
      carregar()
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Erro ao criar a definição') })
    }
  }

  return (
    <Layout>
      <h1 className="page-title">Definições de processo</h1>
      <p className="muted">
        Processos além de documento: MOC, não conformidade, solicitações, auditorias. O fluxo é
        desenhado no <Link to="/admin/workflow">editor de workflow</Link>; condições leem os campos como
        <code> campo:&lt;chave&gt;</code>.
      </p>
      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      <form onSubmit={criar} className="card" aria-label="Nova definição" style={{ marginBottom: 16 }}>
        <div className="grid-2">
          <label className="form-label">Código (prefixo)
            <input className="input" required pattern="[A-Z][A-Z0-9]{1,19}" placeholder="MOC"
                   value={form.codigo} onChange={e => setForm({ ...form, codigo: e.target.value.toUpperCase() })} />
          </label>
          <label className="form-label">Nome
            <input className="input" required minLength={2} value={form.nome}
                   onChange={e => setForm({ ...form, nome: e.target.value })} />
          </label>
          <label className="form-label">Fluxo
            <select className="input" required value={form.fluxo_id}
                    onChange={e => setForm({ ...form, fluxo_id: e.target.value })}>
              <option value="">Selecione…</option>
              {fluxos.map(f => <option key={f.id} value={f.id}>Fluxo {f.numero} — {f.nome}</option>)}
            </select>
          </label>
          <label className="form-label">Descrição
            <input className="input" value={form.descricao} onChange={e => setForm({ ...form, descricao: e.target.value })} />
          </label>
        </div>
        <h3 style={{ fontSize: 14, marginTop: 12 }}>Campos</h3>
        {campos.map((c, i) => (
          <div key={i} style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 6 }}>
            <input className="input" aria-label={`Chave ${i + 1}`} placeholder="chave" value={c.chave}
                   onChange={e => setCampo(i, 'chave', e.target.value)} style={{ width: 120 }} />
            <input className="input" aria-label={`Rótulo ${i + 1}`} placeholder="Rótulo" value={c.nome}
                   onChange={e => setCampo(i, 'nome', e.target.value)} />
            <select className="input" aria-label={`Tipo ${i + 1}`} value={c.tipo} onChange={e => setCampo(i, 'tipo', e.target.value)}>
              {TIPOS.map(t => <option key={t} value={t}>{t}</option>)}
            </select>
            {c.tipo === 'select' && (
              <input className="input" placeholder="opções; separadas; por ;" value={c.opcoes}
                     onChange={e => setCampo(i, 'opcoes', e.target.value)} />
            )}
            <label className="perm-check">
              <input type="checkbox" checked={c.obrigatorio} onChange={e => setCampo(i, 'obrigatorio', e.target.checked)} /> obrigatório
            </label>
          </div>
        ))}
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => setCampos(cs => [...cs, { ...LINHA }])}>+ campo</button>
        <div style={{ marginTop: 12 }}><button className="btn btn-primary" type="submit">Criar definição</button></div>
      </form>

      <table className="table">
        <thead><tr><th>Código</th><th>Nome</th><th>Fluxo</th><th>Campos</th><th>Situação</th></tr></thead>
        <tbody>
          {definicoes.map(d => (
            <tr key={d.id}>
              <td><strong>{d.codigo}</strong></td><td>{d.nome}</td>
              <td className="muted">{d.fluxo}</td>
              <td className="muted">{d.campos.map(c => c.nome || c.chave).join(', ') || '—'}</td>
              <td>{d.ativo ? 'ativa' : 'inativa'}</td>
            </tr>
          ))}
          {definicoes.length === 0 && <tr><td colSpan={5} className="muted">Nenhuma definição.</td></tr>}
        </tbody>
      </table>
    </Layout>
  )
}
