import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../components/Layout'
import api, { mensagemErro } from '../api'

const ROTULO_COLUNA = {
  codigo: 'Código',
  titulo: 'Título',
  disciplina: 'Disciplina',
  tipo_documental: 'Tipo',
  originador: 'Originador',
  responsavel: 'Responsável',
  revisao: 'Rev',
  status_documental: 'Status',
  atividade: 'Etapa',
  data_prevista: 'Prevista',
  data_real: 'Real',
  avanco: 'Avanço',
  dias_atraso: 'Atraso',
}

const POR_PAGINA = 50

function data(v) {
  return v ? new Date(v + 'T00:00:00').toLocaleDateString('pt-BR') : '—'
}

/** Atraso negativo é adiantamento — informação útil, não erro. */
function atraso(dias) {
  if (dias == null) return '—'
  if (dias > 0) return <span className="badge badge-red">{dias} d</span>
  if (dias < 0) return <span className="badge badge-green">{Math.abs(dias)} d antes</span>
  return <span className="badge badge-gray">no prazo</span>
}

export default function ListaDocumentos() {
  const [pagina, setPagina] = useState({
    total: 0, skip: 0, limit: POR_PAGINA, itens: [],
    colunas: [], colunas_padrao: [],
  })
  const [colunas, setColunas] = useState([])
  const [carregando, setCarregando] = useState(true)
  const [erro, setErro] = useState('')
  const [filtros, setFiltros] = useState({
    projeto_id: '', disciplina_id: '', apenas_atrasados: false, nome: '',
  })
  const [ordenar, setOrdenar] = useState({ por: 'codigo', desc: false })
  const [projetos, setProjetos] = useState([])
  const [disciplinas, setDisciplinas] = useState([])
  const [visoes, setVisoes] = useState([])
  const [nomeVisao, setNomeVisao] = useState('')

  useEffect(() => {
    api.get('/hierarquia').then(r => {
      const lista = []
      r.data.forEach(a => a.areas.forEach(ar => ar.projetos.forEach(p =>
        lista.push({ id: p.id, nome: `${ar.nome} / ${p.nome}` })
      )))
      setProjetos(lista)
    }).catch(() => {})
    api.get('/taxonomias/disciplina/itens')
      .then(r => setDisciplinas(r.data)).catch(() => {})
    carregarVisoes()
  }, [])

  function carregarVisoes() {
    api.get('/visoes', { params: { recurso: 'ld' } })
      .then(r => setVisoes(r.data)).catch(() => {})
  }

  const carregar = useCallback(async (skip = 0) => {
    setCarregando(true)
    setErro('')
    try {
      const params = { skip, limit: POR_PAGINA, ordenar_por: ordenar.por, descendente: ordenar.desc }
      if (filtros.projeto_id) params.projeto_id = filtros.projeto_id
      if (filtros.disciplina_id) params.disciplina_id = filtros.disciplina_id
      if (filtros.nome) params.nome = filtros.nome
      if (filtros.apenas_atrasados) params.apenas_atrasados = true
      const r = await api.get('/ld', { params })
      setPagina(r.data)
      // As colunas vêm do backend; a seleção local só é semeada na 1ª carga.
      setColunas(c => (c.length ? c : r.data.colunas_padrao))
    } catch (err) {
      setErro(mensagemErro(err, 'Erro ao carregar a lista'))
    } finally {
      setCarregando(false)
    }
  }, [filtros, ordenar])

  useEffect(() => { carregar(0) }, [carregar])

  function alternarColuna(c) {
    setColunas(atual =>
      atual.includes(c) ? atual.filter(x => x !== c) : [...atual, c]
    )
  }

  function ordenarPor(c) {
    setOrdenar(o => ({ por: c, desc: o.por === c ? !o.desc : false }))
  }

  function exportar(formato = 'csv') {
    const params = new URLSearchParams()
    if (filtros.projeto_id) params.set('projeto_id', filtros.projeto_id)
    if (filtros.disciplina_id) params.set('disciplina_id', filtros.disciplina_id)
    if (filtros.apenas_atrasados) params.set('apenas_atrasados', 'true')
    params.set('colunas', colunas.join(','))
    params.set('formato', formato)
    // Passa pelo axios para levar os cookies de sessão; o download vira blob.
    api.get(`/ld/exportar?${params}`, { responseType: 'blob' }).then(({ data }) => {
      const url = URL.createObjectURL(data)
      const link = document.createElement('a')
      link.href = url
      link.download = `lista-documentos.${formato}`
      document.body.appendChild(link)
      link.click()
      link.remove()
      setTimeout(() => URL.revokeObjectURL(url), 0)
    }).catch(err => setErro(mensagemErro(err, 'Erro ao exportar')))
  }

  async function salvarVisao() {
    if (!nomeVisao.trim()) return
    try {
      await api.post('/visoes', {
        nome: nomeVisao, recurso: 'ld',
        filtros_json: filtros, colunas_json: colunas,
        ordenacao: `${ordenar.desc ? '-' : ''}${ordenar.por}`,
      })
      setNomeVisao('')
      carregarVisoes()
    } catch (err) {
      setErro(mensagemErro(err, 'Erro ao salvar a visão'))
    }
  }

  function aplicarVisao(v) {
    if (v.filtros_json) setFiltros(f => ({ ...f, ...v.filtros_json }))
    if (v.colunas_json?.length) setColunas(v.colunas_json)
    if (v.ordenacao) {
      const desc = v.ordenacao.startsWith('-')
      setOrdenar({ por: desc ? v.ordenacao.slice(1) : v.ordenacao, desc })
    }
  }

  const visiveis = pagina.colunas.filter(c => colunas.includes(c))
  const inicio = pagina.total === 0 ? 0 : pagina.skip + 1
  const fim = Math.min(pagina.skip + pagina.limit, pagina.total)

  return (
    <Layout>
      <h1 className="page-title">Lista de Documentos</h1>
      {erro && <div className="alert alert-error">{erro}</div>}

      <div className="card form-inline">
        <input placeholder="Buscar por título" value={filtros.nome}
               onChange={e => setFiltros(f => ({ ...f, nome: e.target.value }))} />
        <select value={filtros.projeto_id}
                onChange={e => setFiltros(f => ({ ...f, projeto_id: e.target.value }))}>
          <option value="">Todos os projetos</option>
          {projetos.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
        </select>
        <select value={filtros.disciplina_id}
                onChange={e => setFiltros(f => ({ ...f, disciplina_id: e.target.value }))}>
          <option value="">Todas as disciplinas</option>
          {disciplinas.map(d => <option key={d.id} value={d.id}>{d.nome}</option>)}
        </select>
        <label className="perm-check">
          <input type="checkbox" checked={filtros.apenas_atrasados}
                 onChange={e => setFiltros(f => ({ ...f, apenas_atrasados: e.target.checked }))} />
          Só atrasados
        </label>
        <button className="btn btn-secondary" onClick={() => exportar('csv')}>
          Exportar CSV
        </button>
        <button className="btn btn-secondary" onClick={() => exportar('xlsx')}>
          Exportar Excel
        </button>
        <button className="btn btn-secondary" onClick={() => exportar('pdf')}>
          Exportar PDF
        </button>
      </div>

      <div className="card">
        <strong>Colunas</strong>
        <div className="perm-grid">
          {pagina.colunas.map(c => (
            <label key={c} className="perm-check">
              <input type="checkbox" checked={colunas.includes(c)}
                     onChange={() => alternarColuna(c)} />
              {ROTULO_COLUNA[c] || c}
            </label>
          ))}
        </div>
      </div>

      <div className="card form-inline">
        <input placeholder="Nome da visão" value={nomeVisao}
               onChange={e => setNomeVisao(e.target.value)} />
        <button className="btn btn-secondary" onClick={salvarVisao}
                disabled={!nomeVisao.trim()}>
          Salvar visão atual
        </button>
        {visoes.length > 0 && (
          <select defaultValue="" onChange={e => {
            const v = visoes.find(x => String(x.id) === e.target.value)
            if (v) aplicarVisao(v)
            e.target.value = ''
          }}>
            <option value="">Aplicar visão salva…</option>
            {visoes.map(v => (
              <option key={v.id} value={v.id}>
                {v.nome}{v.compartilhada ? ' (compartilhada)' : ''}
              </option>
            ))}
          </select>
        )}
      </div>

      {carregando ? <p>Carregando…</p> : (
        <>
          <p className="muted">
            {pagina.total === 0
              ? 'Nenhum documento com estes filtros.'
              : `Mostrando ${inicio}–${fim} de ${pagina.total}`}
          </p>

          <div className="tabela-rolavel">
            <table className="table">
              <thead>
                <tr>
                  {visiveis.map(c => (
                    <th key={c}>
                      <button className="btn btn-link" onClick={() => ordenarPor(c)}>
                        {ROTULO_COLUNA[c] || c}
                        {ordenar.por === c && (ordenar.desc ? ' ▾' : ' ▴')}
                      </button>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {pagina.itens.map(item => (
                  <tr key={item.documento_id}>
                    {visiveis.map(c => (
                      <td key={c}>
                        {c === 'codigo' ? (
                          <Link to={`/documentos/${item.documento_id}`}>
                            <code>{item.codigo}</code>
                          </Link>
                        ) : c === 'dias_atraso' ? atraso(item.dias_atraso)
                          : c === 'avanco' ? (item.avanco == null ? '—' : `${item.avanco}%`)
                          : c === 'data_prevista' ? data(item.data_prevista)
                          : c === 'data_real' ? data(item.data_real)
                          : (item[c] ?? '—')}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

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
