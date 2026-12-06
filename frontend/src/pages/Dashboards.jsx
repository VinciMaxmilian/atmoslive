import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import GlassTabs from '../components/GlassTabs'
import { BarrasHorizontais, CartaoIndicador, Curva } from '../components/Graficos'
import api, { mensagemErro } from '../api'

const ABAS = [
  { key: 'operacional', label: 'Operacional', icon: '📊' },
  { key: 'engenharia', label: 'Engenharia', icon: '📐' },
  { key: 'fornecedores', label: 'Fornecedores', icon: '🏗️' },
]

function formatar(valor) {
  if (valor === null || valor === undefined) return '—'
  return Number.isInteger(valor) ? String(valor) : valor.toFixed(1).replace('.', ',')
}

export default function Dashboards() {
  const [aba, setAba] = useState('operacional')
  const [projetos, setProjetos] = useState([])
  const [projetoId, setProjetoId] = useState('')
  // Os dados carregam a aba a que pertencem. Sem isso, ao trocar de aba o
  // React renderiza a aba NOVA com o payload da anterior antes de o efeito
  // rodar — e `dados.indicadores.map` estoura. O mesmo carimbo descarta uma
  // resposta lenta da aba anterior que chegue depois da troca.
  const [dados, setDados] = useState(null)
  const [erro, setErro] = useState('')
  const [carregando, setCarregando] = useState(true)

  useEffect(() => {
    api.get('/hierarquia/projetos').then(r => setProjetos(r.data)).catch(() => {})
  }, [])

  useEffect(() => {
    let ativo = true
    setCarregando(true)
    setErro('')
    const params = projetoId ? { projeto_id: projetoId } : {}
    api.get(`/dashboards/${aba}`, { params })
      .then(r => { if (ativo) setDados({ aba, payload: r.data }) })
      .catch(err => { if (ativo) setErro(mensagemErro(err, 'Erro ao carregar o painel')) })
      .finally(() => { if (ativo) setCarregando(false) })
    return () => { ativo = false }
  }, [aba, projetoId])

  return (
    <Layout>
      <h1 className="page-title">Painéis</h1>
      <p className="muted">
        Os números saem das mesmas consultas da Lista de Documentos e dos
        relatórios. Indicador sem amostra aparece como <strong>—</strong>, não
        como zero.
      </p>

      {erro && <div className="alert alert-error">{erro}</div>}

      <div style={{ display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap' }}>
        <GlassTabs tabs={ABAS} active={aba} onChange={setAba} />
        <select
          className="input" value={projetoId} aria-label="Projeto"
          onChange={e => setProjetoId(e.target.value)}
        >
          <option value="">Todos os projetos</option>
          {projetos.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
        </select>
      </div>

      {carregando && <p className="muted">Carregando…</p>}

      {!carregando && dados?.aba === aba && (
        <>
          {aba === 'operacional' && <Operacional dados={dados.payload} />}
          {aba === 'engenharia' && <Engenharia dados={dados.payload} />}
          {aba === 'fornecedores' && <Fornecedores dados={dados.payload} />}
        </>
      )}
    </Layout>
  )
}

function Operacional({ dados }) {
  return (
    <>
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginTop: 16 }}>
        {dados.cards.map(c => <CartaoIndicador key={c.chave} indicador={c} />)}
      </div>
      <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', marginTop: 20 }}>
        {dados.graficos.map(g => <BarrasHorizontais key={g.chave} serie={g} />)}
      </div>
    </>
  )
}

function Engenharia({ dados }) {
  return (
    <>
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginTop: 16 }}>
        {dados.indicadores.map(i => <CartaoIndicador key={i.chave} indicador={i} />)}
      </div>
      <div style={{ marginTop: 20 }}>
        <Curva serie={dados.curva} />
      </div>
    </>
  )
}

function Fornecedores({ dados }) {
  return (
    <>
      {/* O aviso vem do servidor, não é texto fixo da tela: a regra de "estes
          números não avaliam o fornecedor" é do produto, não da UI. */}
      <div className="alert alert-info" style={{ marginTop: 16 }}>{dados.aviso}</div>

      <table className="table">
        <thead>
          <tr>
            <th>Organização</th>
            <th>Tipo</th>
            <th>Documentos</th>
            <th>Entregues</th>
            <th>Atrasados</th>
            <th>Revisões</th>
            <th>Taxa de reprovação</th>
            <th>Tempo de resposta</th>
            <th>Comentários pendentes</th>
          </tr>
        </thead>
        <tbody>
          {dados.organizacoes.map(o => (
            <tr key={o.organizacao_id}>
              <td><strong>{o.organizacao}</strong></td>
              <td className="muted">{o.tipo}</td>
              <td>{o.documentos}</td>
              <td>{o.entregues}</td>
              <td>{o.atrasados}</td>
              <td>{o.revisoes}</td>
              <td>
                {formatar(o.taxa_reprovacao)}
                {o.taxa_reprovacao !== null && '%'}{' '}
                <span className="muted" style={{ fontSize: 11 }}>
                  ({o.revisoes_com_desfecho} com desfecho)
                </span>
              </td>
              <td>
                {formatar(o.tempo_resposta_dias)}
                {o.tempo_resposta_dias !== null && ' d'}{' '}
                <span className="muted" style={{ fontSize: 11 }}>
                  (amostra {o.amostra_resposta})
                </span>
              </td>
              <td>{o.comentarios_pendentes}</td>
            </tr>
          ))}
          {dados.organizacoes.length === 0 && (
            <tr>
              <td colSpan={9} className="muted">
                Nenhuma organização externa cadastrada.
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </>
  )
}
