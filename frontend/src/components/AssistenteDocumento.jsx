import { useEffect, useState } from 'react'
import RespostaIA from './RespostaIA'
import Markdown from '../lib/markdown'
import api, { mensagemErro } from '../api'

const ROTULO_CAMPO = {
  titulo: 'Título', disciplina: 'Disciplina', tipo_documental: 'Tipo documental',
  tags: 'Tags', equipamento: 'Equipamentos', fornecedor: 'Fornecedor',
}

function pct(c) {
  return c === null || c === undefined ? '—' : `${Math.round(c * 100)}%`
}

/**
 * IA no detalhe do documento: resumo, pergunta sobre o documento, o que mudou
 * entre revisões (FASE 76) e sugestões de metadados/classificação (FASES 77
 * e 78). Sugestão nunca grava sozinha: aceitar é uma ação explícita, e só
 * disciplina e tipo documental vão para o documento.
 */
export default function AssistenteDocumento({ documentoId, podeDecidir }) {
  const [status, setStatus] = useState(null)
  const [revisoes, setRevisoes] = useState([])
  const [a, setA] = useState('')
  const [b, setB] = useState('')
  const [pergunta, setPergunta] = useState('')
  const [resultado, setResultado] = useState(null)
  const [comparacao, setComparacao] = useState(null)
  const [sugestoes, setSugestoes] = useState([])
  const [ocupado, setOcupado] = useState('')
  const [erro, setErro] = useState('')

  useEffect(() => {
    api.get('/ia/status').then(r => setStatus(r.data)).catch(() => setStatus({ disponivel: false }))
    api.get(`/documentos/${documentoId}/revisoes`).then(r => {
      setRevisoes(r.data)
      if (r.data.length > 1) {
        setA(String(r.data[r.data.length - 2].indice))
        setB(String(r.data[r.data.length - 1].indice))
      }
    }).catch(() => {})
    api.get(`/ia/documentos/${documentoId}/sugestoes`).then(r => setSugestoes(r.data)).catch(() => {})
  }, [documentoId])

  async function executar(nome, fn) {
    setOcupado(nome)
    setErro('')
    try {
      await fn()
    } catch (err) {
      setErro(mensagemErro(err, 'A IA não conseguiu concluir'))
    } finally {
      setOcupado('')
    }
  }

  const resumir = () => executar('resumo', async () => {
    const r = await api.post(`/ia/documentos/${documentoId}/resumo`)
    setResultado({ ...r.data, tipo: 'documental' })
  })

  const perguntar = e => {
    e.preventDefault()
    if (!pergunta.trim()) return
    executar('pergunta', async () => {
      const r = await api.post('/ia/chat', { pergunta, documento_id: documentoId })
      setResultado(r.data)
    })
  }

  const comparar = () => executar('comparar', async () => {
    const r = await api.post(`/ia/documentos/${documentoId}/comparar`,
      { revisao_a: Number(a), revisao_b: Number(b) })
    setComparacao(r.data)
  })

  const sugerir = () => executar('sugerir', async () => {
    const r = await api.post(`/ia/documentos/${documentoId}/sugestoes`)
    setSugestoes(r.data)
  })

  const decidir = (s, aceitar) => executar(`decidir-${s.id}`, async () => {
    await api.post(`/ia/sugestoes/${s.id}/decisao`, { aceitar })
    const r = await api.get(`/ia/documentos/${documentoId}/sugestoes`)
    setSugestoes(r.data)
  })

  if (status && !status.disponivel) {
    return (
      <div className="alert alert-info" role="status">
        IA indisponível nesta instalação. {status.motivo || ''}
      </div>
    )
  }

  return (
    <div>
      {erro && <div className="alert alert-error" role="alert">{erro}</div>}

      <section className="card" style={{ marginBottom: 16 }}>
        <h2 className="section-title">Resumo e perguntas</h2>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'flex-start' }}>
          <button className="btn btn-secondary" onClick={resumir} disabled={!!ocupado}>
            {ocupado === 'resumo' ? 'Resumindo…' : 'Resumir documento'}
          </button>
          <form onSubmit={perguntar} style={{ display: 'flex', gap: 8, flex: 1, minWidth: 260 }}>
            <input className="input" aria-label="Pergunta sobre este documento" value={pergunta}
                   placeholder="Pergunte sobre este documento" onChange={e => setPergunta(e.target.value)} />
            <button className="btn btn-primary" type="submit" disabled={!!ocupado || !pergunta.trim()}>
              {ocupado === 'pergunta' ? 'Consultando…' : 'Perguntar'}
            </button>
          </form>
        </div>
        {resultado && <div style={{ marginTop: 12 }}><RespostaIA resposta={resultado} /></div>}
      </section>

      {revisoes.length > 1 && (
        <section className="card" style={{ marginBottom: 16 }}>
          <h2 className="section-title">O que mudou entre revisões</h2>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
            <select className="input" style={{ width: 'auto' }} aria-label="Revisão base"
                    value={a} onChange={e => setA(e.target.value)}>
              {revisoes.map(r => <option key={r.id} value={r.indice}>Rev {r.rotulo}</option>)}
            </select>
            <span className="muted">para</span>
            <select className="input" style={{ width: 'auto' }} aria-label="Revisão nova"
                    value={b} onChange={e => setB(e.target.value)}>
              {revisoes.map(r => <option key={r.id} value={r.indice}>Rev {r.rotulo}</option>)}
            </select>
            <button className="btn btn-secondary" onClick={comparar} disabled={!!ocupado || a === b}>
              {ocupado === 'comparar' ? 'Comparando…' : 'Resumir mudanças'}
            </button>
          </div>
          {comparacao && (
            <div style={{ marginTop: 12 }}>
              <div className="kicker">
                Rev {comparacao.revisao_a} → Rev {comparacao.revisao_b} ·{' '}
                {comparacao.totais.adicionado} adicionado(s), {comparacao.totais.removido} removido(s),{' '}
                {comparacao.totais.alterado} alterado(s)
              </div>
              <div style={{ margin: '8px 0' }}><Markdown texto={comparacao.resposta} /></div>
              {comparacao.itens.length > 0 && (
                <details>
                  <summary className="kicker">Referências das mudanças</summary>
                  <table className="table">
                    <thead><tr><th>Ref</th><th>Tipo</th><th>Arquivo / linha</th><th>Antes</th><th>Depois</th></tr></thead>
                    <tbody>
                      {comparacao.itens.map(i => (
                        <tr key={i.ref}>
                          <td><code>{i.ref}</code></td>
                          <td>{i.tipo}</td>
                          <td className="muted">{i.arquivo_b || i.arquivo_a}{(i.linha_b || i.linha_a) ? `:${i.linha_b || i.linha_a}` : ''}</td>
                          <td style={{ whiteSpace: 'pre-wrap' }}>{i.de}</td>
                          <td style={{ whiteSpace: 'pre-wrap' }}>{i.para}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </details>
              )}
            </div>
          )}
        </section>
      )}

      <section className="card">
        <h2 className="section-title">Sugestões de metadados</h2>
        <p className="muted" style={{ fontSize: 13 }}>
          Sugestões revisáveis: nada é gravado sem confirmação. Aceitar disciplina ou tipo
          documental atualiza o documento; os demais campos ficam só registrados.
        </p>
        <button className="btn btn-secondary" onClick={sugerir} disabled={!!ocupado}>
          {ocupado === 'sugerir' ? 'Analisando…' : 'Gerar sugestões'}
        </button>
        {sugestoes.length > 0 && (
          <table className="table" style={{ marginTop: 10 }}>
            <thead><tr><th>Campo</th><th>Sugestão</th><th>Confiança</th><th>Motivo</th><th></th></tr></thead>
            <tbody>
              {sugestoes.map(s => (
                <tr key={s.id}>
                  <td>{ROTULO_CAMPO[s.campo] || s.campo}</td>
                  <td>{s.rotulo}</td>
                  <td><span className="badge badge-gray">{pct(s.confianca)}</span></td>
                  <td className="muted" style={{ fontSize: 13 }}>{s.justificativa}</td>
                  <td style={{ whiteSpace: 'nowrap' }}>
                    {s.status !== 'pendente' ? <span className="badge badge-gray">{s.status}</span> :
                      podeDecidir ? (
                        <>
                          <button className="btn btn-primary btn-sm" disabled={!!ocupado}
                                  onClick={() => decidir(s, true)}>
                            {s.aplicavel ? 'Aplicar' : 'Aceitar'}
                          </button>{' '}
                          <button className="btn btn-ghost btn-sm" disabled={!!ocupado}
                                  onClick={() => decidir(s, false)}>Rejeitar</button>
                        </>
                      ) : <span className="muted">pendente</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  )
}

