import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import Layout from '../components/Layout'
import api, { mensagemErro } from '../api'

const SECOES = [
  { chave: 'documentos', titulo: 'Documentos' },
  { chave: 'conteudo', titulo: 'No conteúdo dos arquivos' },
  { chave: 'comentarios', titulo: 'Comentários' },
  { chave: 'revisoes', titulo: 'Revisões' },
  { chave: 'projetos', titulo: 'Projetos' },
  { chave: 'usuarios', titulo: 'Pessoas' },
]

/** Destaca os termos no trecho sem injetar HTML. */
function Destaque({ texto, termos }) {
  if (!texto) return null
  if (!termos?.length) return texto
  const escapar = t => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const re = new RegExp(`(${termos.map(escapar).join('|')})`, 'gi')
  return texto.split(re).map((parte, i) =>
    i % 2 === 1 ? <mark key={i}>{parte}</mark> : <span key={i}>{parte}</span>)
}

function LinhaDoc({ item, termos, children }) {
  return (
    <li style={{ marginBottom: 10 }}>
      <Link to={`/documentos/${item.documento_id ?? item.id}`}>
        <strong>{item.codigo}</strong> — {item.titulo}
      </Link>
      {item.revisao && <span className="badge badge-gray" style={{ marginLeft: 6 }}>Rev {item.revisao}</span>}
      {item.projeto && <span className="muted"> · {item.projeto}</span>}
      {item.disciplina && <span className="muted"> · {item.disciplina}</span>}
      {item.trecho && (
        <div className="muted" style={{ fontSize: 13 }}>
          <Destaque texto={item.trecho} termos={termos} />
        </div>
      )}
      {children}
    </li>
  )
}

export default function Busca() {
  const [params] = useSearchParams()
  const q = params.get('q') || ''
  const [resultado, setResultado] = useState(null)
  const [erro, setErro] = useState('')
  const [carregando, setCarregando] = useState(false)

  useEffect(() => {
    if (!q.trim()) { setResultado(null); return }
    let vivo = true
    setCarregando(true)
    setErro('')
    api.get('/busca', { params: { q, limite: 20 } })
      .then(r => { if (vivo) setResultado(r.data) })
      .catch(err => { if (vivo) setErro(mensagemErro(err, 'Erro na busca')) })
      .finally(() => { if (vivo) setCarregando(false) })
    return () => { vivo = false }
  }, [q])

  const total = resultado ? SECOES.reduce((n, s) => n + resultado[s.chave].length, 0) : 0

  return (
    <Layout>
      <h1 className="page-title">Busca</h1>
      {erro && <div className="alert alert-error">{erro}</div>}
      {carregando && <p className="muted">Buscando…</p>}

      {resultado && !carregando && resultado.termos.length === 0 && (
        <p className="muted">Digite ao menos uma palavra com duas letras ou mais.</p>
      )}

      {resultado && !carregando && resultado.termos.length > 0 && total === 0 && (
        <p className="muted">Nada encontrado para “{q}” entre o que você pode acessar.</p>
      )}

      {resultado && SECOES.filter(s => resultado[s.chave].length > 0).map(s => (
        <section key={s.chave} className="card" style={{ marginBottom: 16 }}
                 aria-label={s.titulo}>
          <h2 className="section-title">{s.titulo} ({resultado[s.chave].length})</h2>
          <ul style={{ listStyle: 'none', padding: 0, margin: 0 }}>
            {s.chave === 'documentos' && resultado.documentos.map(d => (
              <LinhaDoc key={d.id} item={d} termos={resultado.termos} />
            ))}
            {s.chave === 'conteudo' && resultado.conteudo.map(d => (
              <LinhaDoc key={`${d.id}-${d.arquivo_id}`} item={d} termos={resultado.termos}>
                <div className="muted" style={{ fontSize: 12 }}>arquivo: {d.arquivo}</div>
              </LinhaDoc>
            ))}
            {s.chave === 'comentarios' && resultado.comentarios.map(c => (
              <LinhaDoc key={c.id} item={c} termos={resultado.termos}>
                {c.autor && <div className="muted" style={{ fontSize: 12 }}>por {c.autor}</div>}
              </LinhaDoc>
            ))}
            {s.chave === 'revisoes' && resultado.revisoes.map(r => (
              <LinhaDoc key={r.id} item={{ ...r, revisao: r.rotulo }} termos={resultado.termos} />
            ))}
            {s.chave === 'projetos' && resultado.projetos.map(p => (
              <li key={p.id}>
                <Link to={`/documentos?projeto_id=${p.id}`}>{p.nome}</Link>
                {p.codigo && <span className="muted"> · {p.codigo}</span>}
              </li>
            ))}
            {s.chave === 'usuarios' && resultado.usuarios.map(u => (
              <li key={u.id}>
                <strong>{u.username}</strong>
                {u.departamento && <span className="muted"> · {u.departamento}</span>}
                {u.cargo && <span className="muted"> · {u.cargo}</span>}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </Layout>
  )
}
