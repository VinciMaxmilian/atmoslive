import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import api, { mensagemErro } from '../api'

const GATILHOS = [
  { valor: 'status_final', rotulo: 'Desde que saiu de uso (substituído/obsoleto/cancelado)' },
  { valor: 'emissao', rotulo: 'Desde a emissão' },
  { valor: 'criacao', rotulo: 'Desde a criação' },
]
const DESTINOS = [
  { valor: 'revisar', rotulo: 'Revisar' },
  { valor: 'eliminar', rotulo: 'Eliminar (vai à lixeira)' },
  { valor: 'arquivo_permanente', rotulo: 'Arquivo permanente' },
]
const ROTULO_DESTINO = Object.fromEntries(DESTINOS.map(d => [d.valor, d.rotulo]))

function dia(iso) {
  return iso ? new Date(iso + 'T00:00').toLocaleDateString('pt-BR') : '—'
}

/**
 * Retenção documental (FASE 39). A varredura só cria pendências; quem decide
 * é uma pessoa, e "eliminar" manda o documento para a lixeira — reversível.
 */
export default function AdminRetencao() {
  const [politicas, setPoliticas] = useState([])
  const [pendencias, setPendencias] = useState([])
  const [tipos, setTipos] = useState([])
  const [nova, setNova] = useState({ nome: '', prazo_meses: 60, gatilho: 'status_final',
                                     destino: 'revisar', tipo_documental_id: '' })
  const [decidindo, setDecidindo] = useState(null)
  const [decisao, setDecisao] = useState({ decisao: 'arquivar', justificativa: '', nova_avaliacao_em: '' })
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  function flash(tipo, texto) { setMsg({ tipo, texto }) }

  async function carregar() {
    try {
      const [p, d] = await Promise.all([api.get('/retencao/politicas'), api.get('/retencao/pendencias')])
      setPoliticas(p.data)
      setPendencias(d.data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao carregar a retenção'))
    }
  }

  useEffect(() => {
    carregar()
    api.get('/taxonomias/tipo_documental/itens').then(r => setTipos(r.data)).catch(() => {})
  }, [])

  async function criar(e) {
    e.preventDefault()
    try {
      await api.post('/retencao/politicas', {
        ...nova, prazo_meses: Number(nova.prazo_meses),
        tipo_documental_id: nova.tipo_documental_id ? Number(nova.tipo_documental_id) : null,
      })
      setNova(n => ({ ...n, nome: '' }))
      flash('success', 'Política criada.')
      await carregar()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao criar a política'))
    }
  }

  async function varrer() {
    try {
      const r = await api.post('/retencao/varrer')
      flash('success', `${r.data.pendencias_criadas} pendência(s) criada(s). Nada foi eliminado.`)
      await carregar()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro na varredura'))
    }
  }

  async function decidir(e) {
    e.preventDefault()
    try {
      await api.post(`/retencao/pendencias/${decidindo.id}/decidir`, {
        decisao: decisao.decisao, justificativa: decisao.justificativa,
        nova_avaliacao_em: decisao.decisao === 'manter' ? decisao.nova_avaliacao_em : null,
      })
      setDecidindo(null)
      flash('success', 'Decisão registrada.')
      await carregar()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao decidir'))
    }
  }

  return (
    <Layout>
      <h1 className="page-title">Retenção documental</h1>
      <p className="muted">
        A varredura só aponta o que venceu. Nenhum documento é eliminado sem
        decisão de uma pessoa, e “eliminar” manda para a lixeira, de onde ainda
        se restaura.
      </p>
      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      <section className="card" style={{ marginBottom: 16 }}>
        <h2 className="section-title">Políticas</h2>
        <form onSubmit={criar} style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 12 }}>
          <input className="input" aria-label="Nome da política" required minLength={2} placeholder="Nome"
                 value={nova.nome} onChange={e => setNova({ ...nova, nome: e.target.value })} />
          <select className="input" aria-label="Tipo documental da política" value={nova.tipo_documental_id}
                  onChange={e => setNova({ ...nova, tipo_documental_id: e.target.value })}>
            <option value="">Qualquer tipo</option>
            {tipos.map(t => <option key={t.id} value={t.id}>{t.nome}</option>)}
          </select>
          <input className="input" type="number" min={0} aria-label="Prazo em meses" style={{ width: 110 }}
                 value={nova.prazo_meses} onChange={e => setNova({ ...nova, prazo_meses: e.target.value })} />
          <select className="input" aria-label="Contar a partir de" value={nova.gatilho}
                  onChange={e => setNova({ ...nova, gatilho: e.target.value })}>
            {GATILHOS.map(g => <option key={g.valor} value={g.valor}>{g.rotulo}</option>)}
          </select>
          <select className="input" aria-label="Destino" value={nova.destino}
                  onChange={e => setNova({ ...nova, destino: e.target.value })}>
            {DESTINOS.map(d => <option key={d.valor} value={d.valor}>{d.rotulo}</option>)}
          </select>
          <button className="btn btn-primary" type="submit">Criar política</button>
        </form>
        <table className="table">
          <thead><tr><th>Nome</th><th>Tipo</th><th>Prazo</th><th>Destino</th><th>Situação</th></tr></thead>
          <tbody>
            {politicas.map(p => (
              <tr key={p.id}>
                <td>{p.nome}</td>
                <td className="muted">{p.tipo_documental || 'qualquer'}</td>
                <td>{p.prazo_meses} meses</td>
                <td>{ROTULO_DESTINO[p.destino]}</td>
                <td>{p.ativo ? 'ativa' : 'inativa'}</td>
              </tr>
            ))}
            {politicas.length === 0 && <tr><td colSpan={5} className="muted">Nenhuma política.</td></tr>}
          </tbody>
        </table>
      </section>

      <section className="card">
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <h2 className="section-title" style={{ margin: 0 }}>Pendências</h2>
          <button className="btn btn-secondary btn-sm" onClick={varrer}>Varrer agora</button>
        </div>
        <table className="table">
          <thead><tr><th>Documento</th><th>Política</th><th>Venceu em</th><th>Destino sugerido</th><th></th></tr></thead>
          <tbody>
            {pendencias.map(p => (
              <tr key={p.id}>
                <td><strong>{p.codigo}</strong> — {p.titulo}</td>
                <td className="muted">{p.politica}</td>
                <td>{dia(p.vence_em)}</td>
                <td>{ROTULO_DESTINO[p.destino]}</td>
                <td>
                  <button className="btn btn-primary btn-sm"
                          onClick={() => { setDecidindo(p); setDecisao({ decisao: p.destino === 'eliminar' ? 'eliminar' : 'arquivar', justificativa: '', nova_avaliacao_em: '' }) }}>
                    Decidir
                  </button>
                </td>
              </tr>
            ))}
            {pendencias.length === 0 && <tr><td colSpan={5} className="muted">Nenhuma pendência.</td></tr>}
          </tbody>
        </table>

        {decidindo && (
          <form onSubmit={decidir} aria-label="Decidir pendência" className="card"
                style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 12 }}>
            <strong style={{ width: '100%' }}>{decidindo.codigo} — {decidindo.titulo}</strong>
            <select className="input" aria-label="Decisão" value={decisao.decisao}
                    onChange={e => setDecisao({ ...decisao, decisao: e.target.value })}>
              <option value="arquivar">Arquivo permanente</option>
              <option value="manter">Manter e reavaliar</option>
              <option value="eliminar">Eliminar (lixeira)</option>
            </select>
            {decisao.decisao === 'manter' && (
              <input className="input" type="date" aria-label="Nova avaliação em" required
                     value={decisao.nova_avaliacao_em}
                     onChange={e => setDecisao({ ...decisao, nova_avaliacao_em: e.target.value })} />
            )}
            <input className="input" aria-label="Justificativa" required minLength={3} style={{ flex: 1 }}
                   placeholder="Justificativa" value={decisao.justificativa}
                   onChange={e => setDecisao({ ...decisao, justificativa: e.target.value })} />
            <button className="btn btn-primary" type="submit">Registrar decisão</button>
            <button className="btn btn-secondary" type="button" onClick={() => setDecidindo(null)}>Cancelar</button>
          </form>
        )}
      </section>
    </Layout>
  )
}
