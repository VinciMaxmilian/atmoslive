import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import Layout from '../components/Layout'
import { Carregando, SituacaoDocumento, formatarTelefone } from '../components/atmos/ui'
import api, { mensagemErro } from '../api'
import { moduloAtivo, rotulo, usePlataforma } from '../lib/plataforma'

/** Busca única: pessoas (com os documentos delas), documentos e conversas. */
export default function BuscaUnica() {
  const [params] = useSearchParams()
  const q = params.get('q') || ''
  const plat = usePlataforma()
  const [res, setRes] = useState(null)
  const [erro, setErro] = useState('')
  const [carregando, setCarregando] = useState(false)

  useEffect(() => {
    if (q.trim().length < 2) { setRes(null); return }
    let vivo = true
    setCarregando(true)
    setErro('')
    api.get('/busca-unica', { params: { q } })
      .then(r => { if (vivo) setRes(r.data) })
      .catch(err => { if (vivo) setErro(mensagemErro(err, 'Erro na busca')) })
      .finally(() => { if (vivo) setCarregando(false) })
    return () => { vivo = false }
  }, [q])

  const nada = res && !res.pessoas.length && !res.documentos.length && !res.conversas.length

  return (
    <Layout>
      <h1 className="page-title">Busca</h1>
      <p className="muted">
        Resultados para <strong>{q || '…'}</strong> em tudo o que o seu plano e as suas permissões alcançam.
        {moduloAtivo(plat, 'documentos') && q && (
          <> Para procurar dentro do conteúdo dos arquivos, use a <Link to={`/busca?q=${encodeURIComponent(q)}`}>busca no acervo</Link>.</>
        )}
      </p>
      {erro && <div className="alert alert-error">{erro}</div>}
      {carregando && <Carregando />}
      {q.trim().length < 2 && <p className="muted">Digite ao menos 2 caracteres na busca do topo.</p>}
      {nada && <p className="muted">Nada encontrado.</p>}

      {res?.pessoas?.length > 0 && (
        <section className="card" style={{ marginBottom: 16 }}>
          <div className="section-title">{rotulo(plat, 'pessoa', true)}</div>
          {res.pessoas.map(p => (
            <div key={p.id} style={{ padding: '10px 0', borderTop: '1px solid rgb(var(--c-line) / .1)' }}>
              <div className="flex justify-between items-center flex-wrap gap-2">
                <div>
                  <Link to={`/pessoas/${p.id}`} style={{ fontWeight: 600 }}>{p.nome}</Link>
                  <span className="muted text-sm"> · {[p.categoria_nome, p.unidade_nome, p.cargo].filter(Boolean).join(' · ')}</span>
                </div>
                <span className="muted text-sm">{formatarTelefone(p.telefone)}</span>
              </div>
              {(p.documentos_pessoais?.length > 0 || p.documentos_pasta?.length > 0) && (
                <div className="chips" style={{ marginTop: 6 }}>
                  {p.documentos_pessoais?.map(d => (
                    <span key={`p${d.id}`} className="chip">{d.tipo} <SituacaoDocumento situacao={d.situacao} dias={d.dias_para_vencer} /></span>
                  ))}
                  {p.documentos_pasta?.map(d => (
                    <Link key={`d${d.id}`} className="chip" to={`/documentos/${d.id}`}>📄 {d.nome}</Link>
                  ))}
                </div>
              )}
            </div>
          ))}
        </section>
      )}

      {res?.documentos?.length > 0 && (
        <section className="card" style={{ marginBottom: 16 }}>
          <div className="section-title">Documentos</div>
          <ul className="lista-simples">
            {res.documentos.map(d => (
              <li key={d.id}><Link to={`/documentos/${d.id}`}><code>{d.codigo}</code> {d.nome}</Link></li>
            ))}
          </ul>
        </section>
      )}

      {res?.conversas?.length > 0 && (
        <section className="card">
          <div className="section-title">{rotulo(plat, 'conversa', true)}</div>
          <ul className="lista-simples">
            {res.conversas.map(c => (
              <li key={c.id}>
                <Link to={`/atendimento?conversa=${c.id}`}>{c.nome_contato || c.contato}</Link>
                <span className="muted text-sm"> · {c.canal} · {c.status}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </Layout>
  )
}
