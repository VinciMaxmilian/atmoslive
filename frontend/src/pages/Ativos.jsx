import { Fragment, useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import Layout from '../components/Layout'
import api, { mensagemErro } from '../api'

const STATUS_BADGE = {
  projetado: 'badge-gray', em_fabricacao: 'badge-blue', instalado: 'badge-blue',
  em_operacao: 'badge-green', desativado: 'badge-red',
}

/**
 * Ativos / tags de equipamento (FASE 51).
 *
 * O ativo (P-101, TK-001…) é do projeto e reúne os documentos que o
 * descrevem, cada um com um papel — folha de dados, desenho, manual,
 * relatório. A lista de documentos mostra só o que o usuário lê.
 */
export default function Ativos() {
  const [params, setParams] = useSearchParams()
  const [ativos, setAtivos] = useState([])
  const [projetos, setProjetos] = useState([])
  const [catalogo, setCatalogo] = useState({ papeis: [], status: [] })
  const [filtros, setFiltros] = useState({ projeto_id: '', q: '', status: '' })
  const [criando, setCriando] = useState(false)
  const [msg, setMsg] = useState({ tipo: '', texto: '' })
  const aberto = params.get('ativo') ? Number(params.get('ativo')) : null

  function flash(tipo, texto) {
    setMsg({ tipo, texto })
    setTimeout(() => setMsg({ tipo: '', texto: '' }), 5000)
  }

  function abrir(id) {
    setParams(id ? { ativo: String(id) } : {})
  }

  useEffect(() => {
    api.get('/hierarquia/projetos').then(r => setProjetos(r.data)).catch(() => {})
    api.get('/engenharia/ativos/catalogo').then(r => setCatalogo(r.data)).catch(() => {})
  }, [])

  useEffect(() => { carregar() }, [filtros.projeto_id, filtros.status])

  async function carregar() {
    try {
      const p = {}
      if (filtros.projeto_id) p.projeto_id = filtros.projeto_id
      if (filtros.status) p.status = filtros.status
      if (filtros.q.trim()) p.q = filtros.q.trim()
      const r = await api.get('/engenharia/ativos', { params: p })
      setAtivos(r.data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao carregar os ativos'))
    }
  }

  const rotuloStatus = Object.fromEntries(catalogo.status.map(s => [s.valor, s.rotulo]))

  return (
    <Layout>
      <p className="kicker">Engenharia</p>
      <h1 className="page-title">Ativos</h1>
      <p className="muted">
        Tags de equipamento e os documentos de cada uma — folha de dados, desenho,
        manual, relatório. O ativo continua existindo depois do projeto: status,
        fabricante e série acompanham o equipamento.
      </p>

      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      <form onSubmit={e => { e.preventDefault(); carregar() }}
            style={{ display: 'flex', gap: 10, flexWrap: 'wrap', margin: '12px 0' }}>
        <select className="input" aria-label="Projeto" value={filtros.projeto_id}
                onChange={e => setFiltros({ ...filtros, projeto_id: e.target.value })}>
          <option value="">Todos os projetos</option>
          {projetos.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
        </select>
        <select className="input" aria-label="Status" value={filtros.status}
                onChange={e => setFiltros({ ...filtros, status: e.target.value })}>
          <option value="">Todos os status</option>
          {catalogo.status.map(s => <option key={s.valor} value={s.valor}>{s.rotulo}</option>)}
        </select>
        <input className="input" placeholder="Tag ou descrição" aria-label="Buscar ativo"
               value={filtros.q} onChange={e => setFiltros({ ...filtros, q: e.target.value })} />
        <button className="btn btn-secondary" type="submit">Buscar</button>
        <button className="btn btn-primary" type="button" onClick={() => setCriando(true)}>Novo ativo</button>
      </form>

      {criando && (
        <NovoAtivo projetos={projetos} catalogo={catalogo} ativos={ativos} flash={flash}
                   onCancelar={() => setCriando(false)}
                   onCriado={async a => { setCriando(false); await carregar(); abrir(a.id) }} />
      )}

      <table className="table">
        <thead>
          <tr><th>Tag</th><th>Descrição</th><th>Classe</th><th>Projeto</th><th>Status</th><th>Docs</th><th></th></tr>
        </thead>
        <tbody>
          {ativos.map(a => (
            <tr key={a.id}>
              <td><strong>{a.caminho.join(' / ')}</strong></td>
              <td>{a.descricao || '—'}</td>
              <td>{a.classe || '—'}</td>
              <td>{a.projeto || '—'}</td>
              <td><span className={`badge ${STATUS_BADGE[a.status] || 'badge-gray'}`}>{rotuloStatus[a.status] || a.status}</span></td>
              <td>{a.total_documentos ?? 0}</td>
              <td>
                <button className="btn btn-secondary btn-sm" onClick={() => abrir(aberto === a.id ? null : a.id)}>
                  {aberto === a.id ? 'Fechar' : 'Abrir'}
                </button>
              </td>
            </tr>
          ))}
          {ativos.length === 0 && (
            <tr><td colSpan={7} className="muted">Nenhum ativo para estes filtros.</td></tr>
          )}
        </tbody>
      </table>

      {aberto && (
        <DetalheAtivo ativoId={aberto} catalogo={catalogo} flash={flash}
                      onMudou={carregar} onAbrir={abrir} />
      )}
    </Layout>
  )
}

function NovoAtivo({ projetos, catalogo, ativos, flash, onCriado, onCancelar }) {
  const [form, setForm] = useState({
    projeto_id: '', tag: '', descricao: '', classe: '', pai_id: '', status: 'projetado',
  })

  async function criar(e) {
    e.preventDefault()
    try {
      const r = await api.post('/engenharia/ativos', {
        ...form, projeto_id: Number(form.projeto_id),
        pai_id: form.pai_id ? Number(form.pai_id) : null,
        descricao: form.descricao || null, classe: form.classe || null,
      })
      flash('success', `Ativo ${r.data.tag} cadastrado.`)
      await onCriado(r.data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao cadastrar o ativo'))
    }
  }

  const pais = ativos.filter(a => String(a.projeto_id) === String(form.projeto_id))

  return (
    <form className="card" onSubmit={criar} style={{ marginBottom: 20 }}>
      <h2 className="section-title">Novo ativo</h2>
      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', margin: '10px 0' }}>
        <select className="input" required aria-label="Projeto do ativo" value={form.projeto_id}
                onChange={e => setForm({ ...form, projeto_id: e.target.value, pai_id: '' })}>
          <option value="">Projeto…</option>
          {projetos.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
        </select>
        <input className="input" required placeholder="Tag (ex.: P-101)" aria-label="Tag"
               value={form.tag} onChange={e => setForm({ ...form, tag: e.target.value })} />
        <input className="input" placeholder="Descrição" aria-label="Descrição"
               value={form.descricao} onChange={e => setForm({ ...form, descricao: e.target.value })} />
        <input className="input" placeholder="Classe (bomba, vaso…)" aria-label="Classe"
               value={form.classe} onChange={e => setForm({ ...form, classe: e.target.value })} />
        <select className="input" aria-label="Ativo pai" value={form.pai_id}
                onChange={e => setForm({ ...form, pai_id: e.target.value })}>
          <option value="">Sem ativo pai</option>
          {pais.map(a => <option key={a.id} value={a.id}>{a.tag}</option>)}
        </select>
        <select className="input" aria-label="Status inicial" value={form.status}
                onChange={e => setForm({ ...form, status: e.target.value })}>
          {catalogo.status.map(s => <option key={s.valor} value={s.valor}>{s.rotulo}</option>)}
        </select>
      </div>
      <div style={{ display: 'flex', gap: 10 }}>
        <button className="btn btn-primary" type="submit">Cadastrar</button>
        <button className="btn btn-secondary" type="button" onClick={onCancelar}>Cancelar</button>
      </div>
    </form>
  )
}

function DetalheAtivo({ ativoId, catalogo, flash, onMudou, onAbrir }) {
  const [a, setA] = useState(null)
  const [edicao, setEdicao] = useState(null)

  useEffect(() => { recarregar() }, [ativoId])

  async function recarregar() {
    try {
      const r = await api.get(`/engenharia/ativos/${ativoId}`)
      setA(r.data)
      setEdicao({
        status: r.data.status, fabricante: r.data.fabricante || '',
        modelo: r.data.modelo || '', numero_serie: r.data.numero_serie || '',
      })
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao abrir o ativo'))
    }
  }

  async function salvar(e) {
    e.preventDefault()
    try {
      await api.put(`/engenharia/ativos/${ativoId}`, {
        status: edicao.status, fabricante: edicao.fabricante || null,
        modelo: edicao.modelo || null, numero_serie: edicao.numero_serie || null,
      })
      await recarregar()
      await onMudou()
      flash('success', 'Ativo atualizado.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao salvar'))
    }
  }

  async function arquivar() {
    try {
      await api.delete(`/engenharia/ativos/${ativoId}`)
      await onMudou()
      onAbrir(null)
      flash('success', 'Ativo arquivado. Vínculos e histórico continuam preservados.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao arquivar'))
    }
  }

  if (!a || !edicao) return null

  return (
    <section className="card" style={{ marginTop: 20 }} aria-label={`Ativo ${a.tag}`}>
      <p className="kicker">{a.projeto}{a.classe ? ` · ${a.classe}` : ''}</p>
      <h2 className="section-title">{a.caminho.join(' / ')}</h2>
      {a.descricao && <p>{a.descricao}</p>}

      <form onSubmit={salvar} style={{ display: 'flex', gap: 8, flexWrap: 'wrap', margin: '10px 0' }}>
        <select className="input" aria-label="Status do ativo" value={edicao.status}
                onChange={e => setEdicao({ ...edicao, status: e.target.value })}>
          {catalogo.status.map(s => <option key={s.valor} value={s.valor}>{s.rotulo}</option>)}
        </select>
        <input className="input" placeholder="Fabricante" aria-label="Fabricante" value={edicao.fabricante}
               onChange={e => setEdicao({ ...edicao, fabricante: e.target.value })} />
        <input className="input" placeholder="Modelo" aria-label="Modelo" value={edicao.modelo}
               onChange={e => setEdicao({ ...edicao, modelo: e.target.value })} />
        <input className="input" placeholder="Nº de série" aria-label="Número de série" value={edicao.numero_serie}
               onChange={e => setEdicao({ ...edicao, numero_serie: e.target.value })} />
        <button className="btn btn-secondary btn-sm" type="submit">Salvar</button>
        {a.ativo && <button className="btn btn-danger btn-sm" type="button" onClick={arquivar}>Arquivar</button>}
      </form>

      {a.atributos && Object.keys(a.atributos).length > 0 && (
        <dl style={{ display: 'grid', gridTemplateColumns: 'max-content 1fr', gap: '4px 16px' }}>
          {Object.entries(a.atributos).map(([k, v]) => (
            <Fragment key={k}><dt className="label">{k}</dt><dd>{String(v)}</dd></Fragment>
          ))}
        </dl>
      )}

      {a.filhos.length > 0 && (
        <p>
          <span className="label">Componentes: </span>
          {a.filhos.map((f, i) => (
            <span key={f.id}>
              {i > 0 && ', '}
              <button className="btn btn-ghost btn-sm" onClick={() => onAbrir(f.id)}>{f.tag}</button>
            </span>
          ))}
        </p>
      )}

      <h3 className="section-title">Documentos ({a.total_documentos})</h3>
      {a.documentos.length === 0 && (
        <p className="muted">
          Nenhum documento vinculado. Vincule pela aba "Relações e ativos" do documento.
        </p>
      )}
      {a.documentos.map(grupo => (
        <div key={grupo.papel} style={{ marginBottom: 12 }}>
          <p className="kicker">{grupo.rotulo}</p>
          <ul style={{ margin: 0, paddingLeft: 18 }}>
            {grupo.itens.map(v => (
              <li key={v.id}>
                <Link to={`/documentos/${v.documento.id}`}>{v.documento.codigo}</Link>
                {' — '}{v.documento.titulo}
                {v.documento.revisao && <span className="muted"> · Rev {v.documento.revisao}</span>}
              </li>
            ))}
          </ul>
        </div>
      ))}
      <p className="muted" style={{ fontSize: 13 }}>
        Para montar o databook deste equipamento, crie um pacote em{' '}
        <Link to="/databooks">Databooks</Link> ligado a {a.tag}.
      </p>
    </section>
  )
}
