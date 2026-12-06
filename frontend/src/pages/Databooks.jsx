import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import Layout from '../components/Layout'
import ConfirmModal from '../components/ConfirmModal'
import SeletorDocumento from '../components/SeletorDocumento'
import api, { baixarDe, mensagemErro } from '../api'

const STATUS_BADGE = { rascunho: 'badge-gray', emitido: 'badge-blue' }
const GERACAO_BADGE = {
  pendente: 'badge-gray', processando: 'badge-orange', concluido: 'badge-green', erro: 'badge-red',
}
const TIPOS = { databook: 'Databook', handover: 'Entrega (handover)', outro: 'Pacote' }

function quando(iso) {
  return iso ? new Date(iso).toLocaleString('pt-BR') : '—'
}

function tamanho(bytes) {
  if (bytes == null) return '—'
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} kB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

/**
 * Pacotes documentais / databooks (FASE 52).
 *
 * O pacote organiza documentos em seções e gera um ZIP com manifesto
 * (revisão e SHA-256 de cada arquivo). Em rascunho segue a revisão atual;
 * emitido, as revisões ficam fixadas. Gerar exige permissão de download em
 * todos os documentos — o ZIP é um download em lote.
 */
export default function Databooks() {
  const [params, setParams] = useSearchParams()
  const [pacotes, setPacotes] = useState([])
  const [projetos, setProjetos] = useState([])
  const [filtros, setFiltros] = useState({ projeto_id: '', tipo: '', status: '' })
  const [criando, setCriando] = useState(false)
  const [msg, setMsg] = useState({ tipo: '', texto: '' })
  const aberto = params.get('pacote') ? Number(params.get('pacote')) : null

  function flash(tipo, texto) {
    setMsg({ tipo, texto })
    setTimeout(() => setMsg({ tipo: '', texto: '' }), 6000)
  }

  function abrir(id) {
    setParams(id ? { pacote: String(id) } : {})
  }

  useEffect(() => {
    api.get('/hierarquia/projetos').then(r => setProjetos(r.data)).catch(() => {})
  }, [])

  useEffect(() => { carregar() }, [filtros.projeto_id, filtros.tipo, filtros.status])

  async function carregar() {
    try {
      const p = Object.fromEntries(Object.entries(filtros).filter(([, v]) => v))
      const r = await api.get('/engenharia/pacotes', { params: p })
      setPacotes(r.data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao carregar os pacotes'))
    }
  }

  return (
    <Layout>
      <p className="kicker">Engenharia</p>
      <h1 className="page-title">Databooks e pacotes</h1>
      <p className="muted">
        Conjunto organizado de documentos — o databook de um equipamento, o pacote
        de entrega de um projeto. A GRD registra o envio; o pacote é o conteúdo, e
        cada geração do ZIP fica guardada com o manifesto do que saiu.
      </p>

      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', margin: '12px 0' }}>
        <select className="input" aria-label="Projeto" value={filtros.projeto_id}
                onChange={e => setFiltros({ ...filtros, projeto_id: e.target.value })}>
          <option value="">Todos os projetos</option>
          {projetos.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
        </select>
        <select className="input" aria-label="Tipo" value={filtros.tipo}
                onChange={e => setFiltros({ ...filtros, tipo: e.target.value })}>
          <option value="">Todos os tipos</option>
          {Object.entries(TIPOS).map(([v, r]) => <option key={v} value={v}>{r}</option>)}
        </select>
        <select className="input" aria-label="Status" value={filtros.status}
                onChange={e => setFiltros({ ...filtros, status: e.target.value })}>
          <option value="">Todos os status</option>
          <option value="rascunho">rascunho</option>
          <option value="emitido">emitido</option>
        </select>
        <button className="btn btn-primary" onClick={() => setCriando(true)}>Novo pacote</button>
      </div>

      {criando && (
        <NovoPacote projetos={projetos} flash={flash} onCancelar={() => setCriando(false)}
                    onCriado={async p => { setCriando(false); await carregar(); abrir(p.id) }} />
      )}

      <table className="table">
        <thead>
          <tr><th>Código</th><th>Nome</th><th>Tipo</th><th>Projeto</th><th>Ativo</th><th>Status</th><th>Docs</th><th></th></tr>
        </thead>
        <tbody>
          {pacotes.map(p => (
            <tr key={p.id}>
              <td><strong>{p.codigo || '—'}</strong></td>
              <td>{p.nome}</td>
              <td>{TIPOS[p.tipo] || p.tipo}</td>
              <td>{p.projeto || '—'}</td>
              <td>{p.ativo || '—'}</td>
              <td><span className={`badge ${STATUS_BADGE[p.status] || 'badge-gray'}`}>{p.status}</span></td>
              <td>{p.total_itens ?? '—'}</td>
              <td>
                <button className="btn btn-secondary btn-sm" onClick={() => abrir(aberto === p.id ? null : p.id)}>
                  {aberto === p.id ? 'Fechar' : 'Abrir'}
                </button>
              </td>
            </tr>
          ))}
          {pacotes.length === 0 && (
            <tr><td colSpan={8} className="muted">Nenhum pacote para estes filtros.</td></tr>
          )}
        </tbody>
      </table>

      {aberto && <DetalhePacote pacoteId={aberto} flash={flash} onMudou={carregar} onAbrir={abrir} />}
    </Layout>
  )
}

function NovoPacote({ projetos, flash, onCriado, onCancelar }) {
  const [form, setForm] = useState({ projeto_id: '', codigo: '', nome: '', ativo_id: '', descricao: '' })
  const [ativos, setAtivos] = useState([])

  useEffect(() => {
    if (!form.projeto_id) { setAtivos([]); return }
    api.get('/engenharia/ativos', { params: { projeto_id: form.projeto_id } })
      .then(r => setAtivos(r.data)).catch(() => setAtivos([]))
  }, [form.projeto_id])

  async function criar(e) {
    e.preventDefault()
    try {
      const r = await api.post('/engenharia/pacotes', {
        projeto_id: Number(form.projeto_id), nome: form.nome, codigo: form.codigo || null,
        descricao: form.descricao || null, tipo: 'databook',
        ativo_id: form.ativo_id ? Number(form.ativo_id) : null,
      })
      flash('success', 'Pacote criado em rascunho.')
      await onCriado(r.data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao criar o pacote'))
    }
  }

  return (
    <form className="card" onSubmit={criar} style={{ marginBottom: 20 }}>
      <h2 className="section-title">Novo databook</h2>
      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', margin: '10px 0' }}>
        <select className="input" required aria-label="Projeto do pacote" value={form.projeto_id}
                onChange={e => setForm({ ...form, projeto_id: e.target.value, ativo_id: '' })}>
          <option value="">Projeto…</option>
          {projetos.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
        </select>
        <input className="input" placeholder="Código (opcional)" aria-label="Código"
               value={form.codigo} onChange={e => setForm({ ...form, codigo: e.target.value })} />
        <input className="input" required placeholder="Nome (ex.: Databook Bomba P-101)" aria-label="Nome"
               value={form.nome} onChange={e => setForm({ ...form, nome: e.target.value })}
               style={{ minWidth: 260 }} />
        <select className="input" aria-label="Ativo do pacote" value={form.ativo_id}
                onChange={e => setForm({ ...form, ativo_id: e.target.value })}>
          <option value="">Sem ativo</option>
          {ativos.map(a => <option key={a.id} value={a.id}>{a.tag}</option>)}
        </select>
      </div>
      <div style={{ display: 'flex', gap: 10 }}>
        <button className="btn btn-primary" type="submit">Criar</button>
        <button className="btn btn-secondary" type="button" onClick={onCancelar}>Cancelar</button>
      </div>
    </form>
  )
}

function DetalhePacote({ pacoteId, flash, onMudou, onAbrir }) {
  const [p, setP] = useState(null)
  const [novo, setNovo] = useState({ documento_id: null, secao: '' })
  const [confirmar, setConfirmar] = useState(null)   // 'emitir' | 'excluir'
  const espera = useRef(null)

  useEffect(() => {
    recarregar()
    return () => clearTimeout(espera.current)
  }, [pacoteId])

  async function recarregar() {
    try {
      const r = await api.get(`/engenharia/pacotes/${pacoteId}`)
      setP(r.data)
      // Geração em andamento (worker): consulta de novo em instantes.
      clearTimeout(espera.current)
      if (r.data.geracoes.some(g => g.status === 'pendente' || g.status === 'processando')) {
        espera.current = setTimeout(recarregar, 3000)
      }
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao abrir o pacote'))
    }
  }

  async function acao(fn, sucesso, falha) {
    try {
      const r = await fn()
      await recarregar()
      await onMudou()
      if (sucesso) flash('success', typeof sucesso === 'function' ? sucesso(r) : sucesso)
      return r
    } catch (err) {
      flash('error', mensagemErro(err, falha))
      return null
    }
  }

  async function incluir(e) {
    e.preventDefault()
    if (!novo.documento_id) return
    await acao(() => api.post(`/engenharia/pacotes/${pacoteId}/itens`, {
      documento_id: novo.documento_id, secao: novo.secao || null,
    }), 'Documento incluído.', 'Erro ao incluir o documento')
    setNovo({ ...novo, documento_id: null })
  }

  async function doAtivo() {
    await acao(() => api.post(`/engenharia/pacotes/${pacoteId}/itens/do-ativo`, {}),
      r => {
        const { adicionados, ignorados } = r.data
        return `${adicionados.length} documento(s) incluído(s)`
          + (ignorados.length ? `; ${ignorados.length} ficaram de fora.` : '.')
      }, 'Erro ao incluir os documentos do ativo')
  }

  async function emitir() {
    setConfirmar(null)
    await acao(() => api.post(`/engenharia/pacotes/${pacoteId}/emitir`),
      'Pacote emitido. As revisões estão fixadas.', 'Erro ao emitir')
  }

  async function excluir() {
    setConfirmar(null)
    try {
      await api.delete(`/engenharia/pacotes/${pacoteId}`)
      await onMudou()
      onAbrir(null)
      flash('success', 'Pacote excluído.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao excluir'))
    }
  }

  async function duplicar() {
    try {
      const r = await api.post(`/engenharia/pacotes/${pacoteId}/duplicar`)
      await onMudou()
      onAbrir(r.data.id)
      flash('success', 'Cópia criada em rascunho, na revisão atual de cada documento.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao duplicar'))
    }
  }

  async function baixar(g) {
    try {
      await baixarDe(`/engenharia/pacotes/${pacoteId}/geracoes/${g.id}/download`, g.nome_arquivo)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao baixar o pacote'))
    }
  }

  if (!p) return null

  const secoes = []
  for (const i of p.itens) {
    let s = secoes.find(x => x.nome === i.secao)
    if (!s) { s = { nome: i.secao, itens: [] }; secoes.push(s) }
    s.itens.push(i)
  }

  return (
    <section className="card" style={{ marginTop: 20 }} aria-label={`Pacote ${p.nome}`}>
      <p className="kicker">
        {TIPOS[p.tipo] || p.tipo} · {p.projeto}{p.ativo ? ` · ${p.ativo}` : ''}
      </p>
      <h2 className="section-title">
        {p.codigo ? `${p.codigo} — ` : ''}{p.nome}{' '}
        <span className={`badge ${STATUS_BADGE[p.status] || 'badge-gray'}`}>{p.status}</span>
      </h2>
      {p.emitido_em && <p className="muted">Emitido em {quando(p.emitido_em)}.</p>}

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', margin: '10px 0' }}>
        {p.pode_gerar && (
          <button className="btn btn-primary btn-sm"
                  onClick={() => acao(() => api.post(`/engenharia/pacotes/${pacoteId}/gerar`),
                    'Geração enfileirada.', 'Erro ao gerar')}>
            Gerar ZIP
          </button>
        )}
        {p.pode_editar && p.itens.length > 0 && (
          <button className="btn btn-secondary btn-sm" onClick={() => setConfirmar('emitir')}>Emitir</button>
        )}
        <button className="btn btn-secondary btn-sm" onClick={duplicar}>Duplicar</button>
        {p.pode_editar && (
          <button className="btn btn-danger btn-sm" onClick={() => setConfirmar('excluir')}>Excluir</button>
        )}
      </div>

      {p.itens_ocultos > 0 && (
        <div className="alert alert-info" role="note">
          {p.itens_ocultos} documento(s) deste pacote não estão acessíveis para você.
        </div>
      )}

      {secoes.map((s, n) => (
        <div key={s.nome} style={{ marginBottom: 12 }}>
          <p className="kicker">{String(n + 1).padStart(2, '0')} {s.nome}</p>
          <table className="table">
            <tbody>
              {s.itens.map(i => (
                <tr key={i.id}>
                  <td><Link to={`/documentos/${i.documento_id}`}>{i.codigo}</Link></td>
                  <td>{i.titulo}</td>
                  <td>
                    Rev {i.revisao || '—'}
                    {i.revisao_fixada && <span className="muted"> (fixada)</span>}
                  </td>
                  <td>
                    {p.pode_editar && (
                      <button className="btn btn-ghost btn-sm" aria-label={`Remover ${i.codigo}`}
                              onClick={() => acao(() => api.delete(`/engenharia/pacotes/${pacoteId}/itens/${i.id}`),
                                null, 'Erro ao remover')}>
                        Remover
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      {p.itens.length === 0 && <p className="muted">Pacote vazio.</p>}

      {p.pode_editar && (
        <form onSubmit={incluir} style={{ display: 'flex', gap: 8, flexWrap: 'wrap', margin: '10px 0' }}>
          <SeletorDocumento valor={novo.documento_id} projetoId={p.projeto_id}
                            excluir={p.itens.map(i => i.documento_id)}
                            onChange={id => setNovo({ ...novo, documento_id: id })} />
          <input className="input" placeholder="Seção (ex.: Certificados)" aria-label="Seção"
                 value={novo.secao} onChange={e => setNovo({ ...novo, secao: e.target.value })} />
          <button className="btn btn-secondary btn-sm" type="submit">Incluir</button>
          {p.ativo_id && (
            <button className="btn btn-ghost btn-sm" type="button" onClick={doAtivo}>
              Incluir documentos de {p.ativo}
            </button>
          )}
        </form>
      )}

      <h3 className="section-title" style={{ marginTop: 16 }}>Gerações</h3>
      <table className="table">
        <thead>
          <tr><th>Solicitada</th><th>Por</th><th>Status</th><th>Arquivos</th><th>Tamanho</th><th>SHA-256</th><th></th></tr>
        </thead>
        <tbody>
          {p.geracoes.map(g => (
            <tr key={g.id}>
              <td>{quando(g.solicitado_em)}</td>
              <td>{g.solicitado_por || '—'}</td>
              <td><span className={`badge ${GERACAO_BADGE[g.status] || 'badge-gray'}`}>{g.status}</span></td>
              <td>
                {g.total_arquivos ?? '—'}
                {g.omitidos.length > 0 && (
                  <details>
                    <summary className="muted">{g.omitidos.length} omitido(s)</summary>
                    <ul style={{ fontSize: 12, margin: 0, paddingLeft: 16 }}>
                      {g.omitidos.map((o, k) => (
                        <li key={k}>{o.codigo ? `${o.codigo}: ` : o.documento_id ? `#${o.documento_id}: ` : ''}{o.motivo}</li>
                      ))}
                    </ul>
                  </details>
                )}
                {g.erro && <div className="muted" style={{ fontSize: 12 }}>{g.erro}</div>}
              </td>
              <td>{tamanho(g.tamanho_bytes)}</td>
              <td><code style={{ fontSize: 11 }}>{g.checksum_sha256 ? `${g.checksum_sha256.slice(0, 12)}…` : '—'}</code></td>
              <td>
                {g.status === 'concluido' && (
                  <button className="btn btn-secondary btn-sm" onClick={() => baixar(g)}>Baixar</button>
                )}
              </td>
            </tr>
          ))}
          {p.geracoes.length === 0 && (
            <tr><td colSpan={7} className="muted">Nenhuma geração ainda.</td></tr>
          )}
        </tbody>
      </table>

      {confirmar === 'emitir' && (
        <ConfirmModal title="Emitir pacote" confirmLabel="Emitir" danger={false}
                      message="A revisão de cada documento fica fixada e a lista não muda mais. Confirmar?"
                      onConfirm={emitir} onCancel={() => setConfirmar(null)} />
      )}
      {confirmar === 'excluir' && (
        <ConfirmModal title="Excluir pacote" message="O rascunho e os ZIPs gerados serão removidos."
                      onConfirm={excluir} onCancel={() => setConfirmar(null)} />
      )}
    </section>
  )
}
