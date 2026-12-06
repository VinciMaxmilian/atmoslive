import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import ConfirmModal from '../components/ConfirmModal'
import api, { mensagemErro } from '../api'

function dia(iso) {
  return iso ? new Date(iso + 'T00:00').toLocaleDateString('pt-BR') : '—'
}

/**
 * Atraso e desvio respondem a perguntas diferentes e nunca são somados:
 * atraso é execução (realizado × previsto atual), desvio é planejamento
 * (previsto atual × baseline). Por isso ficam em colunas separadas, com
 * cores próprias.
 */
function Numero({ valor, sufixo = 'd' }) {
  if (valor === null || valor === undefined) {
    return <span className="muted">—</span>
  }
  if (valor === 0) return <span>0{sufixo}</span>
  const atrasado = valor > 0
  return (
    <strong style={{ color: atrasado ? 'rgb(var(--c-perigo))' : 'rgb(var(--c-ok))' }}>
      {atrasado ? '+' : ''}{valor}{sufixo}
    </strong>
  )
}

export default function Planejamento() {
  const [linhas, setLinhas] = useState([])
  const [baselines, setBaselines] = useState([])
  const [projetos, setProjetos] = useState([])
  const [projetoId, setProjetoId] = useState('')
  const [baselineId, setBaselineId] = useState('')
  const [apenasDesvio, setApenasDesvio] = useState(false)
  const [criando, setCriando] = useState(false)
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  function flash(tipo, texto) {
    setMsg({ tipo, texto })
    setTimeout(() => setMsg({ tipo: '', texto: '' }), 6000)
  }

  useEffect(() => {
    api.get('/hierarquia/projetos').then(r => setProjetos(r.data)).catch(() => {})
  }, [])

  useEffect(() => { carregar() }, [projetoId, baselineId, apenasDesvio])

  async function carregar() {
    try {
      const params = {}
      if (projetoId) params.projeto_id = projetoId
      if (baselineId) params.baseline_id = baselineId
      if (apenasDesvio) params.apenas_com_desvio = true

      const [p, b] = await Promise.all([
        api.get('/planejamento', { params }),
        api.get('/baselines', { params: projetoId ? { projeto_id: projetoId } : {} }),
      ])
      setLinhas(p.data)
      setBaselines(b.data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao carregar o planejamento'))
    }
  }

  const vigente = baselines.find(b => b.vigente)

  return (
    <Layout>
      <h1 className="page-title">Planejamento</h1>
      <p className="muted">
        <strong>Atraso</strong> compara o realizado com a previsão atual —
        é execução. <strong>Desvio</strong> compara a previsão atual com a
        baseline — é planejamento. Os dois nunca são somados: um documento pode
        estar em dia e com o plano 60 dias fora do lugar.
      </p>

      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', margin: '12px 0' }}>
        <select
          className="input" value={projetoId} aria-label="Projeto"
          onChange={e => { setProjetoId(e.target.value); setBaselineId('') }}
        >
          <option value="">Todos os projetos</option>
          {projetos.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
        </select>

        <select
          className="input" value={baselineId} aria-label="Baseline de referência"
          onChange={e => setBaselineId(e.target.value)}
        >
          <option value="">
            {vigente ? `Vigente: ${vigente.nome} (v${vigente.versao})` : 'Sem baseline'}
          </option>
          {/* Versões anteriores continuam selecionáveis: a pergunta da obra
              costuma ser "atrasou em relação a qual plano". */}
          {baselines.filter(b => !b.vigente).map(b => (
            <option key={b.id} value={b.id}>Comparar com v{b.versao} — {b.nome}</option>
          ))}
        </select>

        <label className="perm-check">
          <input type="checkbox" checked={apenasDesvio}
                 onChange={e => setApenasDesvio(e.target.checked)} />
          Só com desvio
        </label>

        <button className="btn btn-primary" onClick={() => setCriando(true)}>
          {vigente ? 'Reprogramar' : 'Congelar baseline'}
        </button>
      </div>

      {!vigente && (
        <div className="alert alert-info">
          Sem baseline, “previsto” é a previsão atual — e ela se move toda vez
          que alguém edita uma data. Uma curva que persegue a realidade nunca
          acusa atraso.
        </div>
      )}

      {criando && (
        <NovaBaseline
          projetoId={projetoId} reprogramacao={Boolean(vigente)}
          onCancelar={() => setCriando(false)}
          onCriada={async b => {
            setCriando(false)
            await carregar()
            flash('success', `Baseline v${b.versao} congelada com ${b.total_itens} documento(s). `
              + 'As versões anteriores continuam consultáveis.')
          }}
          flash={flash}
        />
      )}

      <table className="table">
        <thead>
          <tr>
            <th>Código</th>
            <th>Título</th>
            <th>Baseline</th>
            <th>Previsto</th>
            <th>Real</th>
            <th>Atraso</th>
            <th>Desvio</th>
            <th>Aprovação prev.</th>
            <th>Aprovação real</th>
          </tr>
        </thead>
        <tbody>
          {linhas.map(l => (
            <tr key={l.documento_id}>
              <td><strong>{l.codigo}</strong></td>
              <td>{l.titulo}</td>
              <td>
                {l.na_baseline
                  ? dia(l.data_prevista_baseline)
                  : <span className="muted" title="Documento entrou depois da baseline">
                      fora da baseline
                    </span>}
              </td>
              <td>{dia(l.data_prevista)}</td>
              <td>{dia(l.data_real)}</td>
              <td><Numero valor={l.dias_atraso} /></td>
              <td><Numero valor={l.dias_desvio} /></td>
              <td>{dia(l.data_aprovacao_prevista)}</td>
              <td>{dia(l.data_aprovacao_real)}</td>
            </tr>
          ))}
          {linhas.length === 0 && (
            <tr><td colSpan={9} className="muted">Nenhum documento para estes filtros.</td></tr>
          )}
        </tbody>
      </table>

      {baselines.length > 0 && (
        <section style={{ marginTop: 24 }}>
          <h2 className="section-title">Histórico de baselines</h2>
          <table className="table">
            <thead>
              <tr><th>Versão</th><th>Nome</th><th>Tipo</th><th>Documentos</th>
                  <th>Justificativa</th><th>Situação</th></tr>
            </thead>
            <tbody>
              {baselines.map(b => (
                <tr key={b.id}>
                  <td>v{b.versao}</td>
                  <td>{b.nome}</td>
                  <td className="muted">{b.tipo}</td>
                  <td>{b.total_itens}</td>
                  <td className="muted">{b.justificativa || '—'}</td>
                  <td>
                    <span className={`badge ${b.vigente ? 'badge-green' : 'badge-gray'}`}>
                      {b.vigente ? 'vigente' : 'superada'}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </Layout>
  )
}

function NovaBaseline({ projetoId, reprogramacao, onCriada, onCancelar, flash }) {
  const [nome, setNome] = useState('')
  const [justificativa, setJustificativa] = useState('')
  const [confirmando, setConfirmando] = useState(false)

  async function criar() {
    setConfirmando(false)
    try {
      const r = await api.post('/baselines', {
        nome,
        projeto_id: projetoId ? Number(projetoId) : null,
        justificativa: justificativa || null,
      })
      await onCriada(r.data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao congelar a baseline'))
    }
  }

  return (
    <section className="card" style={{ marginBottom: 20 }}>
      <h2 className="section-title">
        {reprogramacao ? 'Reprogramar' : 'Congelar baseline'}
      </h2>
      <p className="muted" style={{ fontSize: 13 }}>
        {reprogramacao
          ? 'Nasce a versão seguinte. A anterior perde a vigência mas continua inteira — nada é sobrescrito.'
          : 'A baseline é uma fotografia do planejamento atual. Não há como editá-la depois; reprogramar cria uma versão nova.'}
      </p>
      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', margin: '10px 0' }}>
        <input
          className="input" required placeholder="Nome da baseline" aria-label="Nome"
          value={nome} onChange={e => setNome(e.target.value)}
        />
        {reprogramacao && (
          <input
            className="input" placeholder="Justificativa (ex.: aditivo 3)"
            aria-label="Justificativa" style={{ flex: 1, minWidth: 220 }}
            value={justificativa} onChange={e => setJustificativa(e.target.value)}
          />
        )}
        <button className="btn btn-primary" disabled={!nome.trim()}
                onClick={() => setConfirmando(true)}>
          Congelar
        </button>
        <button className="btn btn-secondary" onClick={onCancelar}>Cancelar</button>
      </div>

      {confirmando && (
        <ConfirmModal
          title={reprogramacao ? 'Reprogramar planejamento' : 'Congelar baseline'}
          message={
            reprogramacao
              ? `Criar a próxima versão a partir do planejamento atual? A baseline vigente deixa de ser a referência, mas continua consultável.`
              : `Congelar o planejamento atual como "${nome}"? Ela não poderá ser editada — reprogramar cria uma versão nova.`
          }
          confirmLabel="Congelar"
          danger={false}
          onConfirm={criar}
          onCancel={() => setConfirmando(false)}
        />
      )}
    </section>
  )
}
