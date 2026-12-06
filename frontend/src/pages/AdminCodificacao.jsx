import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import ConfirmModal from '../components/ConfirmModal'
import GlassTabs from '../components/GlassTabs'
import api, { mensagemErro } from '../api'

const ABAS = [
  { key: 'templates', label: 'Templates', icon: '🔤' },
  { key: 'contadores', label: 'Contadores', icon: '🔢' },
]

const ESCOPOS = ['global', 'ambiente', 'area', 'projeto']

export default function AdminCodificacao() {
  const [aba, setAba] = useState('templates')
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  function flash(tipo, texto) {
    setMsg({ tipo, texto })
    setTimeout(() => setMsg({ tipo: '', texto: '' }), 5000)
  }

  return (
    <Layout>
      <h1 className="page-title">Codificação documental</h1>
      <p className="muted">
        Monta o código dos documentos a partir de um template configurável.
        Documentos já codificados não são alterados quando o template muda.
      </p>

      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      <GlassTabs tabs={ABAS} active={aba} onChange={setAba} />

      {aba === 'templates' && <Templates flash={flash} />}
      {aba === 'contadores' && <Contadores flash={flash} />}
    </Layout>
  )
}

// ────────────────────────── templates ──────────────────────────

function Templates({ flash }) {
  const [templates, setTemplates] = useState([])
  const [placeholders, setPlaceholders] = useState([])
  const [exemplo, setExemplo] = useState('')
  const [arvore, setArvore] = useState([])
  const [confirmDel, setConfirmDel] = useState(null)
  const [form, setForm] = useState({
    nome: '', template: '', escopo: 'global', escopo_id: '', tamanho_sequencial: 5,
  })

  useEffect(() => {
    carregar()
    api.get('/codificacao/placeholders').then(r => {
      setPlaceholders(r.data.placeholders)
      setExemplo(r.data.exemplo)
      setForm(f => (f.template ? f : { ...f, template: r.data.exemplo }))
    }).catch(() => {})
    api.get('/hierarquia').then(r => setArvore(r.data)).catch(() => {})
  }, [])

  async function carregar() {
    try { setTemplates((await api.get('/codificacao/templates')).data) }
    catch (err) { flash('error', mensagemErro(err, 'Erro ao carregar templates')) }
  }

  async function criar(e) {
    e.preventDefault()
    try {
      await api.post('/codificacao/templates', {
        nome: form.nome,
        template: form.template,
        escopo: form.escopo,
        escopo_id: form.escopo === 'global' ? null : Number(form.escopo_id),
        tamanho_sequencial: Number(form.tamanho_sequencial),
      })
      setForm(f => ({ ...f, nome: '', escopo_id: '' }))
      await carregar()
      flash('success', 'Template criado.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao criar template'))
    }
  }

  async function alternarAtivo(t) {
    try {
      await api.put(`/codificacao/templates/${t.id}`, { ativo: !t.ativo })
      await carregar()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao alterar'))
    }
  }

  // Opções de escopo a partir da árvore Ambiente → Área → Projeto.
  const opcoes = []
  if (form.escopo === 'ambiente') arvore.forEach(a => opcoes.push({ id: a.id, nome: a.nome }))
  if (form.escopo === 'area') arvore.forEach(a => a.areas.forEach(ar => opcoes.push({ id: ar.id, nome: `${a.nome} / ${ar.nome}` })))
  if (form.escopo === 'projeto') arvore.forEach(a => a.areas.forEach(ar => ar.projetos.forEach(p => opcoes.push({ id: p.id, nome: `${a.nome} / ${ar.nome} / ${p.nome}` }))))

  return (
    <>
      <div className="card">
        <strong>Placeholders disponíveis</strong>
        <div className="chips">
          {placeholders.map(p => (
            <button key={p} type="button" className="chip"
                    onClick={() => setForm(f => ({ ...f, template: f.template + `{${p}}` }))}>
              {'{'}{p}{'}'}
            </button>
          ))}
        </div>
        <p className="muted">
          Exemplo: <code>{exemplo}</code> → <code>DEFAULT-MEC-PONTE-DWG-00123</code>
        </p>
      </div>

      <form className="card" onSubmit={criar}>
        <div className="form-inline">
          <input placeholder="Nome do template" value={form.nome} required
                 onChange={e => setForm(f => ({ ...f, nome: e.target.value }))} />
          <select value={form.escopo}
                  onChange={e => setForm(f => ({ ...f, escopo: e.target.value, escopo_id: '' }))}>
            {ESCOPOS.map(x => <option key={x} value={x}>{x}</option>)}
          </select>
          {form.escopo !== 'global' && (
            <select value={form.escopo_id} required
                    onChange={e => setForm(f => ({ ...f, escopo_id: e.target.value }))}>
              <option value="">Selecione…</option>
              {opcoes.map(o => <option key={o.id} value={o.id}>{o.nome}</option>)}
            </select>
          )}
          <label className="form-label">
            Dígitos
            <input type="number" min={1} max={12} style={{ width: 70 }}
                   value={form.tamanho_sequencial}
                   onChange={e => setForm(f => ({ ...f, tamanho_sequencial: e.target.value }))} />
          </label>
        </div>
        <input className="form-control" style={{ fontFamily: 'monospace', marginTop: 10 }}
               value={form.template} required
               onChange={e => setForm(f => ({ ...f, template: e.target.value }))} />
        <button className="btn btn-primary" style={{ marginTop: 10 }}>Criar template</button>
      </form>

      <table className="table">
        <thead>
          <tr><th>Nome</th><th>Template</th><th>Escopo</th><th>Dígitos</th><th>Situação</th><th></th></tr>
        </thead>
        <tbody>
          {templates.length === 0 && (
            <tr><td colSpan={6}>
              <em>Nenhum template. Sem um, os documentos recebem código provisório.</em>
            </td></tr>
          )}
          {templates.map(t => (
            <tr key={t.id} className={t.ativo ? '' : 'linha-inativa'}>
              <td>{t.nome}</td>
              <td><code>{t.template}</code></td>
              <td>{t.escopo}{t.escopo_id ? ` #${t.escopo_id}` : ''}</td>
              <td>{t.tamanho_sequencial}</td>
              <td>
                <span className={`badge ${t.ativo ? 'badge-green' : 'badge-gray'}`}>
                  {t.ativo ? 'ativo' : 'inativo'}
                </span>
              </td>
              <td>
                <button className="btn btn-secondary btn-sm" onClick={() => alternarAtivo(t)}>
                  {t.ativo ? 'Desativar' : 'Reativar'}
                </button>
                <button className="btn btn-danger btn-sm" onClick={() => setConfirmDel(t)}>
                  Excluir
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {confirmDel && (
        <ConfirmModal
          title={`Excluir o template "${confirmDel.nome}"?`}
          message="Os documentos já codificados mantêm o código que receberam."
          onCancel={() => setConfirmDel(null)}
          onConfirm={async () => {
            try {
              await api.delete(`/codificacao/templates/${confirmDel.id}`)
              flash('success', 'Template excluído.')
              await carregar()
            } catch (err) {
              flash('error', mensagemErro(err, 'Erro ao excluir'))
            } finally { setConfirmDel(null) }
          }}
        />
      )}
    </>
  )
}

// ────────────────────────── contadores ──────────────────────────

function Contadores({ flash }) {
  const [contadores, setContadores] = useState([])
  const [editando, setEditando] = useState(null)

  useEffect(() => { carregar() }, [])

  async function carregar() {
    try { setContadores((await api.get('/codificacao/contadores')).data) }
    catch (err) { flash('error', mensagemErro(err, 'Erro ao carregar contadores')) }
  }

  async function salvar() {
    try {
      await api.put(`/codificacao/contadores/${editando.id}`, {
        valor: Number(editando.valor),
        observacao: editando.observacao || null,
      })
      setEditando(null)
      await carregar()
      flash('success', 'Contador ajustado.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao ajustar'))
    }
  }

  return (
    <>
      <p className="muted">
        Um contador por prefixo. Reposicionar é útil ao migrar de outro sistema —
        se lá o último documento era o 847, comece daí para não reemitir códigos.
      </p>

      <table className="table">
        <thead>
          <tr><th>Prefixo</th><th>Último número</th><th>Observação</th><th></th></tr>
        </thead>
        <tbody>
          {contadores.length === 0 && (
            <tr><td colSpan={4}><em>Nenhum contador ainda.</em></td></tr>
          )}
          {contadores.map(c => (
            <tr key={c.id}>
              <td><code>{c.chave}</code></td>
              <td>
                {editando?.id === c.id ? (
                  <input type="number" min={0} style={{ width: 110 }}
                         value={editando.valor}
                         onChange={e => setEditando(x => ({ ...x, valor: e.target.value }))} />
                ) : c.valor}
              </td>
              <td>
                {editando?.id === c.id ? (
                  <input placeholder="Motivo do ajuste"
                         value={editando.observacao || ''}
                         onChange={e => setEditando(x => ({ ...x, observacao: e.target.value }))} />
                ) : (c.observacao || '—')}
              </td>
              <td>
                {editando?.id === c.id ? (
                  <>
                    <button className="btn btn-primary btn-sm" onClick={salvar}>Salvar</button>
                    <button className="btn btn-secondary btn-sm"
                            onClick={() => setEditando(null)}>Cancelar</button>
                  </>
                ) : (
                  <button className="btn btn-secondary btn-sm"
                          onClick={() => setEditando({ id: c.id, valor: c.valor, observacao: c.observacao })}>
                    Ajustar
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  )
}
