import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import { CartaoIndicador, Curva } from '../components/Graficos'
import api, { mensagemErro } from '../api'

const SENTIDO = { maior_melhor: '↑ maior é melhor', menor_melhor: '↓ menor é melhor', neutro: '' }

function inicioDoAno() {
  return `${new Date().getFullYear()}-01-01`
}

/**
 * Biblioteca de KPIs (FASE 85). Cada cartão diz sobre qual data o período
 * filtra — "turnaround de março" é o das passagens que terminaram em março.
 * Clicar abre a série mensal.
 */
export default function Indicadores() {
  const [catalogo, setCatalogo] = useState({})
  const [valores, setValores] = useState([])
  const [projetos, setProjetos] = useState([])
  const [filtros, setFiltros] = useState({ de: inicioDoAno(), ate: '', projeto_id: '' })
  const [aberto, setAberto] = useState(null)
  const [serie, setSerie] = useState(null)
  const [erro, setErro] = useState('')

  useEffect(() => {
    api.get('/dashboards/kpis')
      .then(r => setCatalogo(Object.fromEntries(r.data.kpis.map(k => [k.chave, k]))))
      .catch(() => {})
    api.get('/hierarquia/projetos').then(r => setProjetos(r.data)).catch(() => {})
  }, [])

  const params = Object.fromEntries(Object.entries(filtros).filter(([, v]) => v))

  useEffect(() => {
    api.get('/dashboards/kpis/valores', { params })
      .then(r => { setValores(r.data.kpis); setErro('') })
      .catch(err => setErro(mensagemErro(err, 'Erro ao calcular os indicadores')))
  }, [filtros.de, filtros.ate, filtros.projeto_id])

  useEffect(() => {
    if (!aberto) { setSerie(null); return }
    api.get(`/dashboards/kpis/${aberto}/serie`, { params })
      .then(r => setSerie(r.data))
      .catch(err => setErro(mensagemErro(err, 'Erro ao carregar a série')))
  }, [aberto, filtros.de, filtros.ate, filtros.projeto_id])

  // Mês sem amostra não vira zero na curva: fica de fora, e a tela avisa.
  const pontos = serie ? serie.rotulos
    .map((r, i) => [r, serie.conjuntos[0].valores[i]])
    .filter(([, v]) => v !== null && v !== undefined) : []
  const omitidos = serie ? serie.rotulos.length - pontos.length : 0

  return (
    <Layout>
      <h1 className="page-title">Indicadores</h1>
      {erro && <div className="alert alert-error">{erro}</div>}

      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', margin: '12px 0' }}>
        <label className="form-label">De
          <input className="input" type="date" value={filtros.de}
                 onChange={e => setFiltros({ ...filtros, de: e.target.value })} />
        </label>
        <label className="form-label">Até
          <input className="input" type="date" value={filtros.ate}
                 onChange={e => setFiltros({ ...filtros, ate: e.target.value })} />
        </label>
        <label className="form-label">Projeto
          <select className="input" value={filtros.projeto_id}
                  onChange={e => setFiltros({ ...filtros, projeto_id: e.target.value })}>
            <option value="">Todos</option>
            {projetos.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
          </select>
        </label>
      </div>

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12 }}>
        {valores.map(v => (
          <button key={v.chave} type="button" onClick={() => setAberto(aberto === v.chave ? null : v.chave)}
                  aria-pressed={aberto === v.chave} aria-label={`Série de ${v.nome}`}
                  style={{ all: 'unset', cursor: 'pointer', display: 'flex', flex: '1 1 200px' }}>
            <CartaoIndicador indicador={{
              ...v,
              detalhe: [catalogo[v.chave]?.definicao, `período pela ${v.data_filtrada}`,
                        SENTIDO[v.sentido]].filter(Boolean).join(' · '),
            }} />
          </button>
        ))}
      </div>

      {serie && (
        <section style={{ marginTop: 20 }} aria-label="Série mensal">
          <Curva serie={{ ...serie, rotulos: pontos.map(p => p[0]),
                          conjuntos: [{ ...serie.conjuntos[0], valores: pontos.map(p => p[1]) }] }} />
          {omitidos > 0 && (
            <p className="muted" style={{ fontSize: 12 }}>
              {omitidos} mês(es) sem amostra ficaram de fora — não há o que medir neles.
            </p>
          )}
        </section>
      )}
    </Layout>
  )
}
