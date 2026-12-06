import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import api, { mensagemErro } from '../api'
import { invalidarFlags } from '../lib/flags'

function quando(iso) {
  return iso ? new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) : '—'
}

function situacao(f) {
  if (!f.habilitada) return { rotulo: 'desligada', classe: 'badge-red' }
  if (f.perfis.length || f.grupos.length || f.usuarios.length) {
    return { rotulo: 'público restrito', classe: 'badge-orange' }
  }
  return { rotulo: 'ligada', classe: 'badge-green' }
}

const numeros = sel => Array.from(sel.selectedOptions).map(o => Number(o.value))

/**
 * Feature flags (FASE 96). Liga e desliga funcionalidades da instalação e,
 * para habilitar aos poucos, restringe a grupos, perfis ou usuários. Sem
 * público, vale para todos. Quem barra é o servidor: a rota desligada
 * responde 404.
 */
export default function AdminFlags() {
  const [flags, setFlags] = useState([])
  const [grupos, setGrupos] = useState([])
  const [perfis, setPerfis] = useState([])
  const [usuarios, setUsuarios] = useState([])
  const [editando, setEditando] = useState(null)
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  async function carregar() {
    try {
      setFlags((await api.get('/flags/catalogo')).data)
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Erro ao carregar as flags') })
    }
  }

  useEffect(() => {
    carregar()
    api.get('/permissoes/grupos').then(r => setGrupos(r.data || [])).catch(() => {})
    api.get('/permissoes/perfis').then(r => setPerfis(r.data || [])).catch(() => {})
    api.get('/usuarios').then(r => setUsuarios(r.data || [])).catch(() => {})
  }, [])

  function editar(f) {
    setEditando({ chave: f.chave, nome: f.nome, habilitada: f.habilitada, perfis: f.perfis,
                  grupos: f.grupos, usuarios: f.usuarios, observacao: f.observacao || '' })
  }

  async function salvar(e) {
    e.preventDefault()
    const { chave, nome, ...corpo } = editando
    try {
      await api.put(`/flags/${chave}`, { ...corpo, observacao: corpo.observacao || null })
      setMsg({ tipo: 'success', texto: `${nome}: configuração salva.` })
      setEditando(null)
      invalidarFlags()
      await carregar()
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Erro ao salvar') })
    }
  }

  const nomes = (lista, ids, campo = 'nome') =>
    ids.map(id => lista.find(x => x.id === id)?.[campo] || `#${id}`).join(', ')

  return (
    <Layout>
      <h1 className="page-title">Funcionalidades</h1>
      <p className="muted">
        Liga e desliga funcionalidades nesta instalação. Sem configuração, tudo
        fica ligado como sempre esteve. Para habilitar aos poucos, ligue e
        restrinja a um grupo piloto.
      </p>
      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      {editando && (
        <form className="card" onSubmit={salvar} aria-label={`Configurar ${editando.nome}`}
              style={{ marginBottom: 16 }}>
          <h2 className="section-title">{editando.nome}</h2>
          <label style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
            <input type="checkbox" checked={editando.habilitada}
                   onChange={e => setEditando(d => ({ ...d, habilitada: e.target.checked }))} />
            Habilitada
          </label>
          <p className="muted" style={{ fontSize: 13 }}>
            Público vazio = todos. Com algum público, só quem estiver em um deles.
          </p>
          <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
            <label className="form-label">
              Grupos
              <select multiple value={editando.grupos.map(String)} size={5}
                      onChange={e => setEditando(d => ({ ...d, grupos: numeros(e.target) }))}>
                {grupos.map(g => <option key={g.id} value={g.id}>{g.nome}</option>)}
              </select>
            </label>
            <label className="form-label">
              Perfis
              <select multiple value={editando.perfis.map(String)} size={5}
                      onChange={e => setEditando(d => ({ ...d, perfis: numeros(e.target) }))}>
                {perfis.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
              </select>
            </label>
            <label className="form-label">
              Usuários
              <select multiple value={editando.usuarios.map(String)} size={5}
                      onChange={e => setEditando(d => ({ ...d, usuarios: numeros(e.target) }))}>
                {usuarios.map(u => <option key={u.id} value={u.id}>{u.username}</option>)}
              </select>
            </label>
          </div>
          <label className="form-label" style={{ display: 'block', marginTop: 10 }}>
            Observação
            <input className="form-control" value={editando.observacao}
                   onChange={e => setEditando(d => ({ ...d, observacao: e.target.value }))} />
          </label>
          <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
            <button className="btn btn-primary">Salvar</button>
            <button type="button" className="btn btn-secondary" onClick={() => setEditando(null)}>
              Cancelar
            </button>
          </div>
        </form>
      )}

      <table className="table">
        <thead>
          <tr><th>Funcionalidade</th><th>Ao desligar</th><th>Situação</th><th>Público</th><th>Alterada</th><th></th></tr>
        </thead>
        <tbody>
          {flags.map(f => {
            const s = situacao(f)
            const publico = [
              f.grupos.length ? `grupos: ${nomes(grupos, f.grupos)}` : '',
              f.perfis.length ? `perfis: ${nomes(perfis, f.perfis)}` : '',
              f.usuarios.length ? `usuários: ${nomes(usuarios, f.usuarios, 'username')}` : '',
            ].filter(Boolean).join('; ')
            return (
              <tr key={f.chave}>
                <td><strong>{f.nome}</strong><div className="muted" style={{ fontSize: 13 }}>{f.descricao}</div></td>
                <td className="muted" style={{ fontSize: 13 }}>{f.efeito}</td>
                <td><span className={`badge ${s.classe}`}>{s.rotulo}</span></td>
                <td className="muted">{publico || 'todos'}</td>
                <td className="muted">
                  {f.configurada ? `${quando(f.atualizado_em)} · ${f.atualizado_por || '—'}` : 'padrão'}
                </td>
                <td>
                  <button className="btn btn-secondary btn-sm" onClick={() => editar(f)}
                          aria-label={`Configurar ${f.nome}`}>
                    Configurar
                  </button>
                </td>
              </tr>
            )
          })}
          {flags.length === 0 && <tr><td colSpan={6} className="muted">Carregando…</td></tr>}
        </tbody>
      </table>
    </Layout>
  )
}
