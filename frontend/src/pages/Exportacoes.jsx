import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import api, { baixarDe, mensagemErro } from '../api'

const STATUS_BADGE = {
  pendente: 'badge-gray', processando: 'badge-orange', concluido: 'badge-green',
  erro: 'badge-red', expirado: 'badge-gray',
}
const ORIGENS = {
  projeto: 'Projeto inteiro',
  ld: 'Lista de documentos',
  grd: 'GRD',
  pacote: 'Pacote documental',
  selecao: 'Seleção (códigos)',
}
const EM_ANDAMENTO = ['pendente', 'processando']

function quando(iso) {
  return iso ? new Date(iso).toLocaleString('pt-BR') : '—'
}

function tamanho(bytes) {
  if (bytes == null) return '—'
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} kB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

const lista = r => (Array.isArray(r.data) ? r.data : r.data?.itens || [])

/**
 * Exportação em massa (FASE 58).
 *
 * O ZIP é montado em segundo plano: metadados.csv (no mesmo layout que a
 * importação aceita), manifesto.json com o SHA-256 de cada arquivo e os
 * arquivos por código e revisão. Entra só o que você pode ler; arquivo sem
 * permissão de download ou retido pelo antivírus fica de fora — o manifesto
 * diz por quê.
 */
export default function Exportacoes() {
  const [exportacoes, setExportacoes] = useState([])
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  function flash(t, texto) {
    setMsg({ tipo: t, texto })
    setTimeout(() => setMsg({ tipo: '', texto: '' }), 7000)
  }

  async function carregar() {
    try {
      const r = await api.get('/exportacoes', { params: { limit: 50 } })
      setExportacoes(r.data.itens || [])
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao carregar as exportações'))
    }
  }

  useEffect(() => { carregar() }, [])

  const andamento = exportacoes.some(e => EM_ANDAMENTO.includes(e.status))
  useEffect(() => {
    if (!andamento) return undefined
    const t = setInterval(carregar, 2000)
    return () => clearInterval(t)
  }, [andamento])

  async function remover(id) {
    try {
      await api.delete(`/exportacoes/${id}`)
      await carregar()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao remover'))
    }
  }

  async function baixar(e) {
    try {
      await baixarDe(`/exportacoes/${e.id}/download`, e.nome_arquivo || `exportacao-${e.id}.zip`)
    } catch (err) {
      flash('error', mensagemErro(err, 'Não foi possível baixar'))
    }
  }

  return (
    <Layout>
      <p className="kicker">Documentos</p>
      <h1 className="page-title">Exportação em massa</h1>
      <p className="muted">
        Gere um ZIP de um projeto, de uma lista de documentos, de uma GRD, de um pacote
        ou de documentos escolhidos. O pacote é montado em segundo plano e fica disponível
        para download por alguns dias.
      </p>
      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      <NovaExportacao flash={flash} onCriada={carregar} />

      <h2 className="section-title" style={{ marginTop: 24 }}>Minhas exportações</h2>
      <table className="table">
        <thead>
          <tr><th>#</th><th>Origem</th><th>Status</th><th>Documentos</th><th>Arquivos</th><th>Tamanho</th><th>Pedida em</th><th></th></tr>
        </thead>
        <tbody>
          {exportacoes.map(e => (
            <tr key={e.id}>
              <td>{e.id}</td>
              <td>{ORIGENS[e.origem] || e.origem}</td>
              <td>
                <span className={`badge ${STATUS_BADGE[e.status] || 'badge-gray'}`}>{e.status}</span>
                {e.erro && <div className="muted">{e.erro}</div>}
                {e.omitidos?.length > 0 && (
                  <details>
                    <summary className="muted">{e.omitidos.length} arquivo(s) ficaram de fora</summary>
                    {e.omitidos.map((o, i) => (
                      <div key={i} className="muted">{o.codigo} · {o.arquivo}: {o.motivo}</div>
                    ))}
                  </details>
                )}
              </td>
              <td>{e.total_documentos}</td>
              <td>{e.total_arquivos}</td>
              <td>{tamanho(e.tamanho_bytes)}</td>
              <td>{quando(e.criado_em)}</td>
              <td style={{ whiteSpace: 'nowrap' }}>
                {e.pode_baixar && <button className="btn btn-primary btn-sm" onClick={() => baixar(e)}>Baixar</button>}
                {!EM_ANDAMENTO.includes(e.status) && (
                  <button className="btn btn-ghost btn-sm" onClick={() => remover(e.id)}>Remover</button>
                )}
              </td>
            </tr>
          ))}
          {exportacoes.length === 0 && <tr><td colSpan={8} className="muted">Nenhuma exportação ainda.</td></tr>}
        </tbody>
      </table>
    </Layout>
  )
}

function NovaExportacao({ flash, onCriada }) {
  const [origem, setOrigem] = useState('projeto')
  const [alvo, setAlvo] = useState('')
  const [codigos, setCodigos] = useState('')
  const [revisoes, setRevisoes] = useState('atual')
  const [arquivos, setArquivos] = useState(true)
  const [opcoes, setOpcoes] = useState([])
  const [enviando, setEnviando] = useState(false)

  useEffect(() => {
    setAlvo('')
    const fontes = {
      projeto: ['/hierarquia/projetos', x => x.nome],
      ld: ['/ld/listas', x => `${x.nome} · v${x.versao}${x.congelada ? ' (congelada)' : ''}`],
      grd: ['/grds', x => `${x.numero || `GRD ${x.id}`}${x.assunto ? ` — ${x.assunto}` : ''}`],
      pacote: ['/engenharia/pacotes', x => `${x.codigo ? `${x.codigo} — ` : ''}${x.nome}`],
    }
    if (!fontes[origem]) { setOpcoes([]); return }
    const [url, rotulo] = fontes[origem]
    api.get(url).then(r => setOpcoes(lista(r).map(x => ({ id: x.id, rotulo: rotulo(x) }))))
      .catch(() => setOpcoes([]))
  }, [origem])

  async function exportar(e) {
    e.preventDefault()
    const corpo = { origem, revisoes, arquivos }
    if (origem === 'selecao') {
      corpo.codigos = codigos.split(/[\s,;]+/).map(c => c.trim()).filter(Boolean)
    } else {
      corpo[{ projeto: 'projeto_id', ld: 'lista_id', grd: 'grd_id', pacote: 'pacote_id' }[origem]] = Number(alvo)
    }
    setEnviando(true)
    try {
      const r = await api.post('/exportacoes', corpo)
      flash('success', `Exportação #${r.data.id} pedida: ${r.data.total_documentos} documento(s).`)
      setCodigos('')
      await onCriada()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao pedir a exportação'))
    } finally {
      setEnviando(false)
    }
  }

  const pronto = origem === 'selecao' ? codigos.trim() : alvo

  return (
    <form className="card" onSubmit={exportar} style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'flex-end' }}>
      <label className="form-label" style={{ flex: '1 1 180px' }}>
        Origem
        <select className="input" value={origem} onChange={e => setOrigem(e.target.value)}>
          {Object.entries(ORIGENS).map(([v, r]) => <option key={v} value={v}>{r}</option>)}
        </select>
      </label>
      {origem === 'selecao' ? (
        <label className="form-label" style={{ flex: '2 1 280px' }}>
          Códigos (um por linha, ou separados por vírgula)
          <textarea className="input" rows={3} value={codigos} onChange={e => setCodigos(e.target.value)} />
        </label>
      ) : (
        <label className="form-label" style={{ flex: '2 1 280px' }}>
          {ORIGENS[origem]}
          <select className="input" value={alvo} onChange={e => setAlvo(e.target.value)}>
            <option value="">—</option>
            {opcoes.map(o => <option key={o.id} value={o.id}>{o.rotulo}</option>)}
          </select>
        </label>
      )}
      <label className="form-label" style={{ flex: '1 1 160px' }}>
        Revisões
        <select className="input" value={revisoes} onChange={e => setRevisoes(e.target.value)}>
          <option value="atual">Só a atual</option>
          <option value="todas">Todas</option>
        </select>
      </label>
      <label style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
        <input type="checkbox" checked={arquivos} onChange={e => setArquivos(e.target.checked)} />
        Incluir arquivos
      </label>
      <button className="btn btn-primary" type="submit" disabled={!pronto || enviando}>
        {enviando ? 'Pedindo…' : 'Exportar'}
      </button>
    </form>
  )
}
