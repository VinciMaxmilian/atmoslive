import { useState } from 'react'
import { Link } from 'react-router-dom'
import Markdown from '../lib/markdown'

/**
 * Resposta da IA com as fontes (FASE 74: "mostrar sempre fontes").
 *
 * Cada fonte leva ao documento. As citadas no texto ([F1], [D1]) aparecem
 * marcadas; a resposta nunca é mostrada sem a lista do que a sustentou.
 */
export function ListaFontes({ fontes }) {
  if (!fontes?.length) return null
  return (
    <div className="ia-fontes" style={{ marginTop: 12 }}>
      <div className="kicker" style={{ marginBottom: 6 }}>Fontes</div>
      <ol style={{ margin: 0, paddingLeft: 18 }}>
        {fontes.map((f, i) => (
          <li key={`${f.ref || i}-${f.documento_id}`} style={{ marginBottom: 8 }}>
            <div>
              <code>{f.ref || `#${i + 1}`}</code>{' '}
              {f.tipo === 'guia'
                ? <a href={f.url} target="_blank" rel="noopener noreferrer">{f.titulo}</a>
                : <><Link to={`/documentos/${f.documento_id}`}>{f.codigo}</Link>
                  {' — '}<span>{f.titulo}</span></>}
              {f.tipo === 'guia' && <span className="badge badge-blue" style={{ marginLeft: 6 }}>documentação</span>}
              {f.revisao && <span className="muted"> · rev. {f.revisao}</span>}
              {f.arquivo && <span className="muted"> · {f.arquivo}</span>}
              {f.pagina && <span className="muted"> · pág. {f.pagina}</span>}
              {f.citada && <span className="badge badge-gray" style={{ marginLeft: 6 }}>citada</span>}
            </div>
            {f.trecho && <Trecho texto={f.trecho} />}
          </li>
        ))}
      </ol>
    </div>
  )
}

/** Trecho da fonte recolhido em 3 linhas; clicar mostra inteiro. */
function Trecho({ texto }) {
  const [aberto, setAberto] = useState(false)
  const longo = texto.split('\n').length > 3 || texto.length > 260
  return (
    <div className={`ia-trecho${aberto || !longo ? ' aberto' : ''}`}>
      <div className="ia-trecho-texto">{texto}</div>
      {longo && (
        <button type="button" className="btn-link ia-trecho-mais" onClick={() => setAberto(a => !a)}>
          {aberto ? 'Mostrar menos' : 'Mostrar trecho completo'}
        </button>
      )}
    </div>
  )
}

function valor(v) {
  if (v === null || v === undefined) return '—'
  if (Array.isArray(v)) return v.join(', ')
  if (typeof v === 'object') return JSON.stringify(v)
  return String(v)
}

/** Linhas de uma consulta estruturada em tabela (FASE 75). */
export function TabelaConsulta({ consulta }) {
  if (!consulta) return null
  const res = consulta.resultado || {}
  const linhas = res.linhas || res.kpis || res.grupos || []
  const colunas = linhas.length ? Object.keys(linhas[0]).filter(c => !['definicao'].includes(c)) : []
  return (
    <details style={{ marginTop: 12 }}>
      <summary className="kicker">
        Consulta: {consulta.ferramenta}
        {consulta.erro ? ' (erro)' : ''}
      </summary>
      <div className="muted" style={{ fontSize: 12, margin: '6px 0' }}>
        Argumentos: <code>{JSON.stringify(consulta.argumentos || {})}</code>
      </div>
      {linhas.length > 0 && (
        <div style={{ overflowX: 'auto' }}>
          <table className="table">
            <thead><tr>{colunas.map(c => <th key={c}>{c}</th>)}</tr></thead>
            <tbody>
              {linhas.map((l, i) => (
                <tr key={i}>{colunas.map(c => <td key={c}>{valor(l[c])}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </details>
  )
}

/**
 * `embutida`: dentro de uma bolha de chat — sem o cartão próprio, que
 * ficaria uma caixa dentro da outra.
 */
export default function RespostaIA({ resposta, embutida = false }) {
  if (!resposta) return null
  return (
    <div className={embutida ? 'ia-resposta' : 'card'} aria-live={embutida ? undefined : 'polite'}>
      <div className="kicker" style={{ marginBottom: 6 }}>
        {resposta.tipo === 'estruturada' ? 'Consulta ao banco' :
          resposta.tipo === 'sem_referencia' ? 'Sem referência' : 'Resposta'}
        {resposta.provedor && <span className="muted"> · {resposta.provedor}{resposta.modelo ? ` / ${resposta.modelo}` : ''}</span>}
      </div>
      <Markdown texto={resposta.resposta} />
      {resposta.citou === false && (
        <div className="alert alert-warning" style={{ marginTop: 8 }}>
          A resposta não citou as fontes. Confira os trechos abaixo antes de usar a informação.
        </div>
      )}
      <TabelaConsulta consulta={resposta.consulta} />
      <ListaFontes fontes={resposta.fontes} />
    </div>
  )
}
