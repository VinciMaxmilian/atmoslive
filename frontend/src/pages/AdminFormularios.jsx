import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import GlassTabs from '../components/GlassTabs'
import api, { mensagemErro } from '../api'

const ABAS = [
  { key: 'campos', label: 'Campos', icon: '🧩' },
  { key: 'tela', label: 'Tela (campos sistêmicos)', icon: '🖥️' },
  { key: 'regras', label: 'Regras de negócio', icon: '⚖️' },
]

const ROTULO_TIPO = {
  text: 'Texto', textarea: 'Texto longo', number: 'Número', moeda: 'Moeda', date: 'Data',
  datetime: 'Data e hora', select: 'Lista', multiselect: 'Lista múltipla', checkbox: 'Sim/Não',
  usuario: 'Usuário', grupo: 'Grupo', taxonomia: 'Taxonomia', documento: 'Documento relacionado',
}

function erroApi(err, padrao) {
  const d = err?.response?.data?.detail
  return typeof d === 'string' ? d : mensagemErro(err, padrao)
}

/**
 * Form builder (FASES 46–48): campos dinâmicos com validação, tela dos
 * campos sistêmicos por tipo e regras de negócio. Toda regra é aplicada no
 * servidor ao salvar o documento — esta tela só configura.
 */
export default function AdminFormularios() {
  const [tipos, setTipos] = useState([])
  const [tipoId, setTipoId] = useState('')
  const [aba, setAba] = useState('campos')
  const [def, setDef] = useState(null)
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  useEffect(() => {
    api.get('/hierarquia/tipos-documento').then(r => {
      setTipos(r.data)
      if (r.data.length) setTipoId(String(r.data[0].id))
    }).catch(() => {})
  }, [])

  async function carregar() {
    if (!tipoId) return
    try {
      setDef((await api.get(`/formularios/tipos/${tipoId}`)).data)
    } catch (err) {
      setMsg({ tipo: 'error', texto: erroApi(err, 'Erro ao carregar o formulário') })
    }
  }

  useEffect(() => { carregar() }, [tipoId])

  const flash = (tipo, texto) => setMsg({ tipo, texto })

  return (
    <Layout>
      <h1 className="page-title">Formulários</h1>
      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}
      <label className="form-label">Tipo de documento
        <select className="input" value={tipoId} onChange={e => setTipoId(e.target.value)}
                aria-label="Tipo de documento">
          {tipos.map(t => <option key={t.id} value={t.id}>{t.nome}</option>)}
        </select>
      </label>
      <div className="card" style={{ marginTop: 12 }}>
        <GlassTabs tabs={ABAS} active={aba} onChange={setAba} />
        {aba === 'campos' && def && <Campos tipoId={tipoId} def={def} onMudou={carregar} flash={flash} />}
        {aba === 'tela' && def && <Tela tipoId={tipoId} def={def} onMudou={carregar} flash={flash} />}
        {aba === 'regras' && <Regras tipos={tipos} flash={flash} />}
      </div>
    </Layout>
  )
}

const VAZIO = {
  nome: '', tipo: 'text', opcoes: '', obrigatorio: false, regex: '', minimo: '', maximo: '',
  valor_padrao: '', secao: '', ajuda: '', visivel_se: '', taxonomia_slug: '', ordem: 0,
}

function Campos({ tipoId, def, onMudou, flash }) {
  const [editando, setEditando] = useState(null)   // null | 'novo' | id
  const [form, setForm] = useState(VAZIO)

  function abrir(c) {
    if (!c) { setForm(VAZIO); setEditando('novo'); return }
    setForm({
      ...VAZIO, ...Object.fromEntries(Object.entries(c).map(([k, v]) => [k, v ?? ''])),
      opcoes: (c.opcoes || []).join('\n'),
      visivel_se: c.visivel_se ? JSON.stringify(c.visivel_se) : '',
    })
    setEditando(c.id)
  }

  async function salvar(e) {
    e.preventDefault()
    let visivel_se = null
    if (form.visivel_se.trim()) {
      try { visivel_se = JSON.parse(form.visivel_se) } catch {
        flash('error', 'Condição de visibilidade não é JSON válido'); return
      }
    }
    const num = v => (v === '' || v === null ? null : Number(v))
    const corpo = {
      nome: form.nome, tipo: form.tipo, ordem: Number(form.ordem) || 0,
      opcoes: form.opcoes ? form.opcoes.split('\n').map(s => s.trim()).filter(Boolean) : null,
      obrigatorio: form.obrigatorio, regex: form.regex || null,
      minimo: num(form.minimo), maximo: num(form.maximo),
      valor_padrao: form.valor_padrao || null, secao: form.secao || null,
      ajuda: form.ajuda || null, visivel_se, taxonomia_slug: form.taxonomia_slug || null,
    }
    try {
      if (editando === 'novo') await api.post(`/formularios/tipos/${tipoId}/campos`, corpo)
      else await api.put(`/formularios/campos/${editando}`, corpo)
      setEditando(null)
      flash('success', 'Campo salvo.')
      onMudou()
    } catch (err) {
      flash('error', erroApi(err, 'Erro ao salvar o campo'))
    }
  }

  async function remover(c) {
    try {
      const r = await api.delete(`/formularios/campos/${c.id}`)
      flash('success', r.data.desativado
        ? `"${c.nome}" tem valores gravados e foi desativado, não apagado.`
        : `"${c.nome}" removido.`)
      onMudou()
    } catch (err) {
      flash('error', erroApi(err, 'Erro ao remover'))
    }
  }

  const set = k => e => setForm({ ...form, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })

  return (
    <div>
      <button className="btn btn-primary btn-sm" onClick={() => abrir(null)} style={{ margin: '10px 0' }}>+ Campo</button>
      <table className="table">
        <thead><tr><th>Ordem</th><th>Nome</th><th>Tipo</th><th>Seção</th><th>Regras</th><th></th></tr></thead>
        <tbody>
          {def.campos.map(c => (
            <tr key={c.id} style={c.ativo ? undefined : { opacity: 0.5 }}>
              <td>{c.ordem}</td>
              <td><strong>{c.nome}</strong>{!c.ativo && <span className="muted"> (inativo)</span>}</td>
              <td>{ROTULO_TIPO[c.tipo] || c.tipo}</td>
              <td className="muted">{c.secao || '—'}</td>
              <td className="muted" style={{ fontSize: 12 }}>
                {[c.obrigatorio && 'obrigatório', c.regex && 'formato', (c.minimo !== null || c.maximo !== null) && 'limites',
                  c.visivel_se && 'condicional'].filter(Boolean).join(', ') || '—'}
              </td>
              <td style={{ whiteSpace: 'nowrap' }}>
                <button className="btn btn-secondary btn-sm" onClick={() => abrir(c)}>Editar</button>{' '}
                {c.ativo && <button className="btn btn-danger btn-sm" onClick={() => remover(c)}
                                    aria-label={`Remover ${c.nome}`}>Remover</button>}
              </td>
            </tr>
          ))}
          {def.campos.length === 0 && <tr><td colSpan={6} className="muted">Nenhum campo.</td></tr>}
        </tbody>
      </table>

      {editando && (
        <form onSubmit={salvar} className="card" aria-label="Editar campo" style={{ marginTop: 12 }}>
          <div className="grid-2">
            <label className="form-label">Nome<input className="input" required value={form.nome} onChange={set('nome')} /></label>
            <label className="form-label">Tipo
              <select className="input" value={form.tipo} onChange={set('tipo')}>
                {def.tipos_de_campo?.map(t => <option key={t} value={t}>{ROTULO_TIPO[t] || t}</option>)}
              </select>
            </label>
            {['select', 'multiselect'].includes(form.tipo) && (
              <label className="form-label">Opções (uma por linha)
                <textarea className="input" rows={3} value={form.opcoes} onChange={set('opcoes')} />
              </label>
            )}
            {form.tipo === 'taxonomia' && (
              <label className="form-label">Taxonomia (slug)
                <input className="input" value={form.taxonomia_slug} onChange={set('taxonomia_slug')} placeholder="disciplina" />
              </label>
            )}
            <label className="form-label">Seção<input className="input" value={form.secao} onChange={set('secao')} /></label>
            <label className="form-label">Ordem<input className="input" type="number" value={form.ordem} onChange={set('ordem')} /></label>
            <label className="form-label">Mínimo<input className="input" type="number" value={form.minimo} onChange={set('minimo')} /></label>
            <label className="form-label">Máximo<input className="input" type="number" value={form.maximo} onChange={set('maximo')} /></label>
            <label className="form-label">Formato (regex)<input className="input" value={form.regex} onChange={set('regex')} /></label>
            <label className="form-label">Valor padrão<input className="input" value={form.valor_padrao} onChange={set('valor_padrao')} /></label>
            <label className="form-label">Ajuda<input className="input" value={form.ajuda} onChange={set('ajuda')} /></label>
            <label className="form-label">Visível se (JSON)
              <input className="input" value={form.visivel_se} onChange={set('visivel_se')}
                     placeholder='{"campo": "campo:Crítico", "op": "==", "valor": "true"}' />
            </label>
            <label className="perm-check"><input type="checkbox" checked={form.obrigatorio} onChange={set('obrigatorio')} /> Obrigatório</label>
          </div>
          <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
            <button className="btn btn-primary" type="submit">Salvar campo</button>
            <button className="btn btn-secondary" type="button" onClick={() => setEditando(null)}>Cancelar</button>
          </div>
        </form>
      )}
    </div>
  )
}

function Tela({ tipoId, def, onMudou, flash }) {
  const [linhas, setLinhas] = useState(def.sistemicos)
  useEffect(() => setLinhas(def.sistemicos), [def])

  const set = (i, k, v) => setLinhas(ls => ls.map((l, j) => (j === i ? { ...l, [k]: v } : l)))

  async function salvar() {
    try {
      await api.put(`/formularios/tipos/${tipoId}/layout`, linhas.map(l => ({
        campo: l.campo, rotulo: l.rotulo !== l.rotulo_padrao ? l.rotulo : null,
        visivel: l.visivel, obrigatorio: l.obrigatorio, secao: l.secao || null, ordem: Number(l.ordem) || 0,
      })))
      flash('success', 'Tela salva.')
      onMudou()
    } catch (err) {
      flash('error', erroApi(err, 'Erro ao salvar a tela'))
    }
  }

  return (
    <div>
      <table className="table">
        <thead><tr><th>Campo</th><th>Rótulo</th><th>Visível</th><th>Obrigatório</th><th>Seção</th><th>Ordem</th></tr></thead>
        <tbody>
          {linhas.map((l, i) => (
            <tr key={l.campo}>
              <td className="muted"><code>{l.campo}</code></td>
              <td><input className="input" aria-label={`Rótulo de ${l.campo}`} value={l.rotulo}
                         onChange={e => set(i, 'rotulo', e.target.value)} /></td>
              <td><input type="checkbox" aria-label={`Visível ${l.campo}`} checked={l.visivel} disabled={l.fixo}
                         onChange={e => set(i, 'visivel', e.target.checked)} /></td>
              <td><input type="checkbox" aria-label={`Obrigatório ${l.campo}`} checked={l.obrigatorio}
                         onChange={e => set(i, 'obrigatorio', e.target.checked)} /></td>
              <td><input className="input" value={l.secao || ''} onChange={e => set(i, 'secao', e.target.value)} /></td>
              <td><input className="input" type="number" style={{ width: 70 }} value={l.ordem}
                         onChange={e => set(i, 'ordem', e.target.value)} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      <button className="btn btn-primary" onClick={salvar}>Salvar tela</button>
    </div>
  )
}

const EXEMPLO_REGRA = {
  nome: '', tipo_documento_id: '',
  condicao: '{"campo": "tipo_documental", "op": "==", "valor": "DWG"}',
  efeito: '{"tipo": "exigir", "campo": "disciplina_id"}',
}

function Regras({ tipos, flash }) {
  const [regras, setRegras] = useState([])
  const [form, setForm] = useState(EXEMPLO_REGRA)

  async function carregar() {
    try { setRegras((await api.get('/formularios/regras')).data) } catch (err) {
      flash('error', erroApi(err, 'Erro ao carregar regras'))
    }
  }
  useEffect(() => { carregar() }, [])

  async function criar(e) {
    e.preventDefault()
    let condicao_json, efeito_json
    try {
      condicao_json = form.condicao.trim() ? JSON.parse(form.condicao) : null
      efeito_json = JSON.parse(form.efeito)
    } catch { flash('error', 'Condição ou efeito não é JSON válido'); return }
    try {
      await api.post('/formularios/regras', {
        nome: form.nome, condicao_json, efeito_json,
        tipo_documento_id: form.tipo_documento_id ? Number(form.tipo_documento_id) : null,
      })
      setForm(EXEMPLO_REGRA)
      flash('success', 'Regra criada.')
      carregar()
    } catch (err) {
      flash('error', erroApi(err, 'Erro ao criar a regra'))
    }
  }

  async function remover(r) {
    await api.delete(`/formularios/regras/${r.id}`).catch(() => {})
    carregar()
  }

  return (
    <div>
      <p className="muted" style={{ fontSize: 13 }}>
        Avaliadas ao salvar metadados e campos do documento. Efeitos: <code>exigir</code> (campo
        obrigatório), <code>bloquear</code> e <code>avisar</code> (com mensagem). Condição na mesma
        linguagem das transições do workflow.
      </p>
      <form onSubmit={criar} aria-label="Nova regra" style={{ display: 'grid', gap: 8, margin: '10px 0' }}>
        <input className="input" aria-label="Nome da regra" required minLength={2} placeholder="Nome"
               value={form.nome} onChange={e => setForm({ ...form, nome: e.target.value })} />
        <select className="input" aria-label="Tipo de documento da regra" value={form.tipo_documento_id}
                onChange={e => setForm({ ...form, tipo_documento_id: e.target.value })}>
          <option value="">Qualquer tipo</option>
          {tipos.map(t => <option key={t.id} value={t.id}>{t.nome}</option>)}
        </select>
        <input className="input" aria-label="Condição" value={form.condicao}
               onChange={e => setForm({ ...form, condicao: e.target.value })} style={{ fontFamily: 'monospace' }} />
        <input className="input" aria-label="Efeito" value={form.efeito}
               onChange={e => setForm({ ...form, efeito: e.target.value })} style={{ fontFamily: 'monospace' }} />
        <button className="btn btn-primary" type="submit">Criar regra</button>
      </form>
      <table className="table">
        <thead><tr><th>Nome</th><th>Quando</th><th>Efeito</th><th></th></tr></thead>
        <tbody>
          {regras.map(r => (
            <tr key={r.id}>
              <td>{r.nome}</td>
              <td className="muted">{r.condicao_descrita}</td>
              <td><code style={{ fontSize: 12 }}>{JSON.stringify(r.efeito_json)}</code></td>
              <td><button className="btn btn-danger btn-sm" onClick={() => remover(r)}>Remover</button></td>
            </tr>
          ))}
          {regras.length === 0 && <tr><td colSpan={4} className="muted">Nenhuma regra.</td></tr>}
        </tbody>
      </table>
    </div>
  )
}
