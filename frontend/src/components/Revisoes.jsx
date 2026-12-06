import { useCallback, useEffect, useState } from 'react'
import api, { mensagemErro } from '../api'

const STATUS = ['rascunho', 'emitida', 'em_analise', 'aprovada', 'reprovada', 'obsoleta']

const STATUS_BADGE = {
  rascunho: 'badge-gray',
  emitida: 'badge-blue',
  em_analise: 'badge-orange',
  aprovada: 'badge-green',
  reprovada: 'badge-red',
  obsoleta: 'badge-gray',
}

function data(iso) {
  return iso ? new Date(iso).toLocaleDateString('pt-BR') : '—'
}

export default function Revisoes({ documentoId, onMudou }) {
  const [revisoes, setRevisoes] = useState([])
  const [carregando, setCarregando] = useState(true)
  const [erro, setErro] = useState('')
  const [editando, setEditando] = useState(null)
  const [comparar, setComparar] = useState({ a: '', b: '' })
  const [comparacao, setComparacao] = useState(null)
  const [conteudo, setConteudo] = useState(null)

  const carregar = useCallback(async () => {
    setCarregando(true)
    try {
      const r = await api.get(`/documentos/${documentoId}/revisoes`)
      setRevisoes(r.data)
      setErro('')
    } catch (err) {
      setErro(mensagemErro(err, 'Erro ao carregar revisões'))
    } finally {
      setCarregando(false)
    }
  }, [documentoId])

  useEffect(() => { carregar() }, [carregar])

  async function salvar() {
    try {
      await api.put(`/revisoes/${editando.id}`, {
        descricao: editando.descricao || null,
        motivo: editando.motivo || null,
        status: editando.status,
      })
      setEditando(null)
      await carregar()
      onMudou?.()
    } catch (err) {
      setErro(mensagemErro(err, 'Erro ao salvar a revisão'))
    }
  }

  async function executarComparacao() {
    if (!comparar.a || !comparar.b) return
    try {
      const params = { a: Number(comparar.a), b: Number(comparar.b) }
      const r = await api.get(`/documentos/${documentoId}/revisoes/comparar`, { params })
      setComparacao(r.data)
      setErro('')
      // FASE 35: o diff do texto é complemento — se falhar, os metadados
      // continuam valendo.
      setConteudo(null)
      api.get(`/documentos/${documentoId}/revisoes/comparar/conteudo`, { params })
        .then(c => setConteudo(c.data)).catch(() => setConteudo(null))
    } catch (err) {
      setErro(mensagemErro(err, 'Erro ao comparar'))
    }
  }

  if (carregando) return <p>Carregando…</p>

  return (
    <div>
      {erro && <div className="alert alert-error">{erro}</div>}

      {revisoes.length > 1 && (
        <div className="card form-inline">
          <strong>Comparar</strong>
          <select value={comparar.a}
                  onChange={e => setComparar(c => ({ ...c, a: e.target.value }))}>
            <option value="">De…</option>
            {revisoes.map(r => (
              <option key={r.id} value={r.indice}>Rev {r.rotulo}</option>
            ))}
          </select>
          <select value={comparar.b}
                  onChange={e => setComparar(c => ({ ...c, b: e.target.value }))}>
            <option value="">Para…</option>
            {revisoes.map(r => (
              <option key={r.id} value={r.indice}>Rev {r.rotulo}</option>
            ))}
          </select>
          <button className="btn btn-primary" onClick={executarComparacao}
                  disabled={!comparar.a || !comparar.b}>
            Comparar
          </button>
        </div>
      )}

      {comparacao && (
        <div className="card">
          <div className="card-head">
            <strong>
              Rev {comparacao.revisao_a.rotulo} → Rev {comparacao.revisao_b.rotulo}
            </strong>
            <div className="spacer" />
            <button className="btn btn-link" onClick={() => { setComparacao(null); setConteudo(null) }}>
              Fechar
            </button>
          </div>

          {comparacao.diferencas.length > 0 && (
            <>
              <h4>Metadados alterados</h4>
              <ul className="lista-simples">
                {comparacao.diferencas.map(d => (
                  <li key={d.campo}>
                    <strong>{d.campo}</strong>: <em>{d.de || '—'}</em> → {d.para || '—'}
                  </li>
                ))}
              </ul>
            </>
          )}

          <div className="grid-2">
            <div>
              <h4>Arquivos adicionados</h4>
              <ul className="lista-simples">
                {comparacao.arquivos_adicionados.length === 0 && <li className="muted">—</li>}
                {comparacao.arquivos_adicionados.map(a => <li key={a}>+ {a}</li>)}
              </ul>
              <h4>Removidos</h4>
              <ul className="lista-simples">
                {comparacao.arquivos_removidos.length === 0 && <li className="muted">—</li>}
                {comparacao.arquivos_removidos.map(a => <li key={a}>− {a}</li>)}
              </ul>
            </div>
            <div>
              <h4>Alterados</h4>
              <ul className="lista-simples">
                {comparacao.arquivos_alterados.length === 0 && <li className="muted">—</li>}
                {comparacao.arquivos_alterados.map(a => <li key={a}>~ {a}</li>)}
              </ul>
              <h4>Inalterados</h4>
              <ul className="lista-simples">
                {comparacao.arquivos_inalterados.length === 0 && <li className="muted">—</li>}
                {/* Mesmo checksum entre as revisões: o arquivo não mudou. */}
                {comparacao.arquivos_inalterados.map(a => <li key={a}>= {a}</li>)}
              </ul>
            </div>
          </div>

          {conteudo && <DiffConteudo conteudo={conteudo} />}
        </div>
      )}

      <table className="table">
        <thead>
          <tr>
            <th>Rev</th><th>Status</th><th>Descrição</th><th>Motivo</th>
            <th>Criada</th><th>Arquivos</th><th></th>
          </tr>
        </thead>
        <tbody>
          {revisoes.map(r => (
            <tr key={r.id} className={r.status === 'obsoleta' ? 'linha-inativa' : ''}>
              <td><strong>{r.rotulo}</strong></td>
              <td>
                {editando?.id === r.id ? (
                  <select value={editando.status}
                          onChange={e => setEditando(x => ({ ...x, status: e.target.value }))}>
                    {STATUS.map(s => <option key={s} value={s}>{s}</option>)}
                  </select>
                ) : (
                  <span className={`badge ${STATUS_BADGE[r.status] || 'badge-gray'}`}>
                    {r.status}
                  </span>
                )}
              </td>
              <td>
                {editando?.id === r.id ? (
                  <input value={editando.descricao || ''}
                         onChange={e => setEditando(x => ({ ...x, descricao: e.target.value }))} />
                ) : (r.descricao || '—')}
              </td>
              <td>
                {editando?.id === r.id ? (
                  <input value={editando.motivo || ''}
                         onChange={e => setEditando(x => ({ ...x, motivo: e.target.value }))} />
                ) : (r.motivo || '—')}
              </td>
              <td>
                {data(r.criada_em)}
                {r.criada_por && <div className="muted">{r.criada_por.username}</div>}
              </td>
              <td>{r.arquivos?.length ?? 0}</td>
              <td>
                {editando?.id === r.id ? (
                  <>
                    <button className="btn btn-primary btn-sm" onClick={salvar}>Salvar</button>
                    <button className="btn btn-secondary btn-sm"
                            onClick={() => setEditando(null)}>Cancelar</button>
                  </>
                ) : (
                  <button className="btn btn-secondary btn-sm"
                          onClick={() => setEditando({
                            id: r.id, descricao: r.descricao,
                            motivo: r.motivo, status: r.status,
                          })}>
                    Editar
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}


const COR = { adicionado: 'rgb(var(--c-ok))', removido: 'rgb(var(--c-perigo))' }

/** O que mudou no TEXTO dos arquivos (FASE 35), par a par. */
function DiffConteudo({ conteudo }) {
  return (
    <section aria-label="Diferenças no conteúdo" style={{ marginTop: 16 }}>
      <h4>Conteúdo</h4>
      {conteudo.pares.length === 0 && <p className="muted">Nenhum arquivo para comparar.</p>}
      {conteudo.pares.map(p => (
        <div key={`${p.arquivo_a_id}-${p.arquivo_b_id}`} style={{ marginBottom: 14 }}>
          <div>
            <strong>{p.arquivo_a}</strong> → <strong>{p.arquivo_b}</strong>{' '}
            {p.situacao === 'identico' && <span className="badge badge-gray">texto idêntico</span>}
            {p.situacao === 'sem_texto' && (
              <span className="badge badge-orange" title={(p.sem_texto || []).join(', ')}>
                sem texto para comparar
              </span>
            )}
            {p.situacao === 'alterado' && (
              <span className="muted">
                +{p.linhas_adicionadas} / −{p.linhas_removidas} linha(s)
                {p.paginas_a != null && p.paginas_b != null && p.paginas_a !== p.paginas_b &&
                  ` · páginas ${p.paginas_a} → ${p.paginas_b}`}
              </span>
            )}
          </div>
          {p.trechos?.length > 0 && (
            <ul className="lista-simples" style={{ fontFamily: 'monospace', fontSize: 12 }}>
              {p.trechos.map((t, i) => (
                <li key={i} style={{ marginTop: 6 }}>
                  <span className="muted">linha {t.linha_a} → {t.linha_b} · {t.tipo}</span>
                  {t.de.map((l, j) => <div key={`d${j}`} style={{ color: COR.removido }}>− {l}</div>)}
                  {t.para.map((l, j) => <div key={`p${j}`} style={{ color: COR.adicionado }}>+ {l}</div>)}
                </li>
              ))}
            </ul>
          )}
          {p.trechos_omitidos > 0 && (
            <p className="muted">… e mais {p.trechos_omitidos} trecho(s) alterado(s).</p>
          )}
        </div>
      ))}
      {(conteudo.sem_par_a.length > 0 || conteudo.sem_par_b.length > 0) && (
        <p className="muted">
          Sem par para comparar: {[...conteudo.sem_par_a, ...conteudo.sem_par_b].join(', ')}
        </p>
      )}
    </section>
  )
}
