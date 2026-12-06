import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../components/Layout'
import GlassTabs from '../components/GlassTabs'
import api, { mensagemErro } from '../api'

// Rótulos das categorias que o backend publica em /tarefas/contagens.
const ROTULOS = {
  aguardando_minha_analise: { label: 'Minha análise', icon: '📥' },
  aguardando_aprovacao: { label: 'Aprovação', icon: '✅' },
  aguardando_revisao: { label: 'Revisão', icon: '🔁' },
  vencendo: { label: 'Vencendo', icon: '⏳' },
  atrasados: { label: 'Atrasados', icon: '🔴' },
  delegados: { label: 'Delegados', icon: '🤝' },
  meus_documentos: { label: 'Meus documentos', icon: '📄' },
}

const BADGE_PRAZO = {
  atrasado: 'badge-red',
  proximo_do_prazo: 'badge-orange',
  dentro_do_prazo: 'badge-green',
  concluido: 'badge-gray',
  sem_prazo: 'badge-gray',
}

const POR_PAGINA = 20

function prazoLegivel(item) {
  if (item.situacao_prazo === 'sem_prazo') return '—'
  if (item.horas_restantes == null) return item.situacao_prazo
  const h = item.horas_restantes
  if (h < 0) return `${Math.abs(Math.round(h))} h de atraso`
  if (h < 48) return `${Math.round(h)} h restantes`
  return `${Math.round(h / 24)} dias restantes`
}

export default function Tarefas() {
  const [categoria, setCategoria] = useState('aguardando_minha_analise')
  const [contagens, setContagens] = useState({})
  const [categorias, setCategorias] = useState([])
  const [pagina, setPagina] = useState({ total: 0, skip: 0, limit: POR_PAGINA, itens: [] })
  const [carregando, setCarregando] = useState(true)
  const [erro, setErro] = useState('')
  const [projetos, setProjetos] = useState([])
  const [projetoId, setProjetoId] = useState('')

  useEffect(() => {
    api.get('/tarefas/contagens')
      .then(r => { setContagens(r.data.contagens); setCategorias(r.data.categorias) })
      .catch(() => {})
    api.get('/hierarquia').then(r => {
      const lista = []
      r.data.forEach(a => a.areas.forEach(ar => ar.projetos.forEach(p =>
        lista.push({ id: p.id, nome: `${ar.nome} / ${p.nome}` })
      )))
      setProjetos(lista)
    }).catch(() => {})
  }, [])

  const carregar = useCallback(async (skip = 0) => {
    setCarregando(true)
    setErro('')
    try {
      const params = { categoria, skip, limit: POR_PAGINA }
      if (projetoId) params.projeto_id = projetoId
      const r = await api.get('/tarefas', { params })
      setPagina(r.data)
    } catch (err) {
      setErro(mensagemErro(err, 'Erro ao carregar as tarefas'))
    } finally {
      setCarregando(false)
    }
  }, [categoria, projetoId])

  useEffect(() => { carregar(0) }, [carregar])

  // As abas vêm do backend; o rótulo é local. Categoria nova aparece sozinha.
  const abas = categorias.map(c => ({
    key: c,
    label: ROTULOS[c]?.label || c,
    icon: ROTULOS[c]?.icon,
  }))

  const inicio = pagina.total === 0 ? 0 : pagina.skip + 1
  const fim = Math.min(pagina.skip + pagina.limit, pagina.total)

  return (
    <Layout>
      <h1 className="page-title">Minha caixa de entrada</h1>
      <p className="muted">O que está esperando por você.</p>

      {erro && <div className="alert alert-error">{erro}</div>}

      <GlassTabs tabs={abas} active={categoria} onChange={setCategoria} />

      <div className="tarefas-contagens">
        {categorias.map(c => (
          <span key={c} className={`chip${c === categoria ? ' chip-ativo' : ''}`}>
            {ROTULOS[c]?.label || c}: <strong>{contagens[c] ?? 0}</strong>
          </span>
        ))}
      </div>

      <div className="card form-inline">
        <select value={projetoId} onChange={e => setProjetoId(e.target.value)}>
          <option value="">Todos os projetos</option>
          {projetos.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
        </select>
      </div>

      {carregando ? <p>Carregando…</p> : (
        <>
          <p className="muted">
            {pagina.total === 0
              ? 'Nada nesta categoria.'
              : `Mostrando ${inicio}–${fim} de ${pagina.total}`}
          </p>

          <table className="table">
            <thead>
              <tr>
                <th>Código</th><th>Documento</th><th>Projeto</th>
                <th>Etapa</th><th>Prazo</th>
              </tr>
            </thead>
            <tbody>
              {pagina.itens.map(item => (
                <tr key={item.documento_id}>
                  <td><code>{item.codigo}</code></td>
                  <td>
                    <Link to={`/documentos/${item.documento_id}`}>{item.nome}</Link>
                    {item.disciplina && (
                      <span className="badge badge-gray" style={{ marginLeft: 8 }}>
                        {item.disciplina}
                      </span>
                    )}
                  </td>
                  <td>{item.projeto || '—'}</td>
                  <td>
                    {item.atividade || '—'}
                    {item.tipo_atividade && item.tipo_atividade !== 'atividade' && (
                      <span className="badge badge-blue" style={{ marginLeft: 6 }}>
                        {item.tipo_atividade}
                      </span>
                    )}
                  </td>
                  <td>
                    <span className={`badge ${BADGE_PRAZO[item.situacao_prazo] || 'badge-gray'}`}>
                      {prazoLegivel(item)}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          <div className="pagination">
            <button className="btn btn-secondary" disabled={pagina.skip === 0}
                    onClick={() => carregar(Math.max(0, pagina.skip - POR_PAGINA))}>
              Anterior
            </button>
            <button className="btn btn-secondary"
                    disabled={pagina.skip + pagina.limit >= pagina.total}
                    onClick={() => carregar(pagina.skip + POR_PAGINA)}>
              Próxima
            </button>
          </div>
        </>
      )}
    </Layout>
  )
}
