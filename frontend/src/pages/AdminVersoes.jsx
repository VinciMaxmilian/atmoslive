import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import api, { mensagemErro } from '../api'

function quando(iso) {
  return iso ? new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) : '—'
}

function valor(v) {
  if (v === null || v === undefined || v === '') return '—'
  if (typeof v === 'object') return JSON.stringify(v)
  return String(v)
}

const ORIGEM = {
  edicao: 'edição',
  restauracao: 'restauração',
  captura: 'captura',
  template: 'template de projeto',
}

/** Diferenças por tabela: incluídas, removidas e campos alterados. */
export function Diferencas({ mudancas }) {
  if (!mudancas || mudancas.length === 0) {
    return <p className="muted">Nenhuma diferença.</p>
  }
  return mudancas.map(m => (
    <section key={m.tabela} style={{ marginBottom: 12 }} aria-label={`Tabela ${m.tabela}`}>
      <div className="kicker">{m.tabela}</div>
      <ul style={{ margin: '4px 0 0', paddingLeft: 18 }}>
        {m.incluidas.map(r => <li key={`i${r.id}`}>incluída: <strong>{r.rotulo}</strong></li>)}
        {m.removidas.map(r => <li key={`r${r.id}`}>removida: <strong>{r.rotulo}</strong></li>)}
        {m.alteradas.map(r => (
          <li key={`a${r.id}`}>
            alterada: <strong>{r.rotulo}</strong>
            <ul style={{ paddingLeft: 18 }}>
              {Object.entries(r.campos).map(([campo, d]) => (
                <li key={campo} className="muted">
                  <code>{campo}</code>: {valor(d.antes)} → {valor(d.depois)}
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
    </section>
  ))
}

/**
 * Versões de configuração (FASE 82). Toda alteração de workflow, taxonomia,
 * formulário, calendário, matrizes por projeto e flags vira uma versão no
 * próprio commit. Restaurar não apaga histórico: cria uma versão nova com o
 * conteúdo da escolhida, e é recusado se apagaria algo em uso.
 */
export default function AdminVersoes() {
  const [escopos, setEscopos] = useState([])
  const [escopo, setEscopo] = useState('fluxo')
  const [entidades, setEntidades] = useState([])
  const [entidade, setEntidade] = useState(null)
  const [versoes, setVersoes] = useState([])
  const [diff, setDiff] = useState(null)
  const [restaurando, setRestaurando] = useState(null)
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  function flash(tipo, texto) { setMsg({ tipo, texto }) }

  async function carregarEntidades(nome = escopo) {
    try {
      setEntidades((await api.get('/config-versoes/entidades', { params: { escopo: nome } })).data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao carregar as configurações'))
    }
  }

  async function abrir(ent) {
    setEntidade(ent)
    setDiff(null)
    setRestaurando(null)
    try {
      const r = await api.get('/config-versoes', { params: { escopo: ent.escopo, chave: ent.chave } })
      setVersoes(r.data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao carregar as versões'))
    }
  }

  useEffect(() => {
    api.get('/config-versoes/escopos').then(r => setEscopos(r.data || [])).catch(() => {})
  }, [])

  useEffect(() => {
    setEntidade(null)
    setVersoes([])
    setDiff(null)
    carregarEntidades(escopo)
  }, [escopo])

  async function verDiff(v) {
    setRestaurando(null)
    try {
      setDiff((await api.get(`/config-versoes/${v.id}/diff`)).data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao comparar'))
    }
  }

  async function prepararRestauracao(v) {
    setDiff(null)
    try {
      const previa = (await api.get(`/config-versoes/${v.id}/previa`)).data
      setRestaurando({ versao: v, previa })
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao preparar a restauração'))
    }
  }

  async function restaurar() {
    const v = restaurando.versao
    try {
      const r = (await api.post(`/config-versoes/${v.id}/restaurar`)).data
      flash('success', r.nova
        ? `Versão ${v.numero} restaurada como versão ${r.nova.numero}.`
        : `A configuração já estava igual à versão ${v.numero}.`)
      setRestaurando(null)
      await abrir(entidade)
      await carregarEntidades()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao restaurar'))
    }
  }

  async function capturar() {
    try {
      const r = (await api.post('/config-versoes/capturar', {})).data
      flash('success', r.criadas
        ? `${r.criadas} configuração(ões) fotografada(s).`
        : 'Tudo já estava versionado.')
      await carregarEntidades()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao fotografar'))
    }
  }

  return (
    <Layout>
      <h1 className="page-title">Versões de configuração</h1>
      <p className="muted">
        Cada alteração de configuração vira uma versão. Compare versões e
        restaure uma anterior — a restauração cria uma versão nova e é
        registrada na auditoria; o histórico nunca é reescrito.
      </p>
      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      <div style={{ display: 'flex', gap: 12, alignItems: 'end', flexWrap: 'wrap', marginBottom: 12 }}>
        <label className="form-label">
          Tipo de configuração
          <select value={escopo} onChange={e => setEscopo(e.target.value)}>
            {escopos.map(e => <option key={e.nome} value={e.nome}>{e.rotulo}</option>)}
          </select>
        </label>
        <button className="btn btn-secondary" onClick={capturar}>Fotografar estado atual</button>
      </div>

      <table className="table" aria-label="Configurações versionadas">
        <thead><tr><th>Configuração</th><th>Versões</th><th>Última</th><th></th></tr></thead>
        <tbody>
          {entidades.map(e => (
            <tr key={`${e.escopo}-${e.chave}`}>
              <td><strong>{e.rotulo || `#${e.chave}`}</strong></td>
              <td>{e.versoes}</td>
              <td className="muted">v{e.ultima_numero} · {quando(e.ultima_em)}</td>
              <td>
                <button className="btn btn-secondary btn-sm" onClick={() => abrir(e)}
                        aria-label={`Histórico de ${e.rotulo || e.chave}`}>
                  Histórico
                </button>
              </td>
            </tr>
          ))}
          {entidades.length === 0 && (
            <tr><td colSpan={4} className="muted">
              Nada versionado ainda. As versões nascem na próxima alteração, ou fotografe o estado atual.
            </td></tr>
          )}
        </tbody>
      </table>

      {entidade && (
        <section aria-label="Versões" style={{ marginTop: 20 }}>
          <h2 className="section-title">{entidade.rotulo || `#${entidade.chave}`}</h2>
          <table className="table">
            <thead><tr><th>Versão</th><th>Quando</th><th>Autor</th><th>Origem</th><th></th></tr></thead>
            <tbody>
              {versoes.map((v, i) => (
                <tr key={v.id}>
                  <td><strong>v{v.numero}</strong>{i === 0 && <span className="badge badge-green" style={{ marginLeft: 6 }}>vigente</span>}</td>
                  <td className="muted">{quando(v.criado_em)}</td>
                  <td>{v.autor || '—'}</td>
                  <td className="muted">
                    {ORIGEM[v.origem] || v.origem}
                    {v.restaurada_de_numero ? ` da v${v.restaurada_de_numero}` : ''}
                  </td>
                  <td style={{ whiteSpace: 'nowrap' }}>
                    <button className="btn btn-secondary btn-sm" onClick={() => verDiff(v)}
                            aria-label={`Diferenças da v${v.numero}`}>
                      Diferenças
                    </button>
                    {i > 0 && (
                      <button className="btn btn-secondary btn-sm" onClick={() => prepararRestauracao(v)}
                              aria-label={`Restaurar v${v.numero}`}>
                        Restaurar
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      {diff && (
        <section className="card" aria-label="Diferenças" style={{ marginTop: 16 }}>
          <h2 className="section-title">
            {diff.de ? `v${diff.de.numero} → v${diff.para.numero}` : `v${diff.para.numero} (primeira versão)`}
          </h2>
          <Diferencas mudancas={diff.mudancas} />
        </section>
      )}

      {restaurando && (
        <section className="card" aria-label="Confirmar restauração" style={{ marginTop: 16 }}>
          <h2 className="section-title">Restaurar a v{restaurando.versao.numero}?</h2>
          <p className="muted">O que muda em relação à configuração atual:</p>
          <Diferencas mudancas={restaurando.previa.mudancas} />
          <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
            <button className="btn btn-primary" onClick={restaurar}>Confirmar restauração</button>
            <button className="btn btn-secondary" onClick={() => setRestaurando(null)}>Cancelar</button>
          </div>
        </section>
      )}
    </Layout>
  )
}
