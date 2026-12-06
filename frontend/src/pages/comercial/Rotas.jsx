import { lazy, Suspense, useState } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import Layout from '../../components/Layout'
import Modal from '../../components/Modal'
import { Aviso, Campo, Carregando, formatarData, formatarDataHora, formatarTelefone, useAviso, useDados } from '../../components/atmos/ui'
import api, { mensagemErro } from '../../api'
import { HOJE, TIPOS_DESPESA } from './comum'

const Mapa = lazy(() => import('../../components/atmos/Mapa'))
const STATUS_ROTA = { planejada: 'badge-blue', em_andamento: 'badge-orange', concluida: 'badge-green' }
const STATUS_PARADA = { pendente: ['badge-gray', 'Pendente'], visitado: ['badge-green', 'Visitado'], nao_atendido: ['badge-orange', 'Não atendido'], pulado: ['badge-gray', 'Pulado'] }
const COR_PARADA = { pendente: 'accent', visitado: 'ok', nao_atendido: 'aviso', pulado: 'muted' }

export function Rotas() {
  const { dados, carregando } = useDados('/comercial/rotas')
  return (
    <Layout>
      <div className="flex justify-between items-center">
        <h1 className="page-title">Rotas de visita</h1>
        <Link className="btn btn-primary btn-sm" to="/comercial/clientes">+ Nova rota (pela carteira)</Link>
      </div>
      <div className="card">
        {carregando && !dados ? <Carregando /> : (
          <div className="table-wrap">
            <table><thead><tr><th>Data</th><th>Rota</th><th>Visitas</th><th>Distância</th><th>Situação</th></tr></thead>
              <tbody>
                {dados?.length === 0 && <tr><td colSpan={5} className="muted">Nenhuma rota ainda.</td></tr>}
                {dados?.map(r => (
                  <tr key={r.id}>
                    <td>{formatarData(r.data)}</td><td><Link to={`/comercial/rotas/${r.id}`}><strong>{r.nome}</strong></Link></td>
                    <td>{r.visitadas}/{r.paradas}</td><td>{r.distancia_km != null ? `${r.distancia_km.toLocaleString('pt-BR')} km` : '—'}</td>
                    <td><span className={`badge ${STATUS_ROTA[r.status]}`}>{r.status.replace('_', ' ')}</span></td>
                  </tr>
                ))}
              </tbody></table>
          </div>
        )}
      </div>
    </Layout>
  )
}

export function RotaDetalhe() {
  const { id } = useParams()
  const { state } = useLocation()
  const { dados: r, setDados, carregando } = useDados(`/comercial/rotas/${id}`)
  const [venda, setVenda] = useState(null)
  const [despesa, setDespesa] = useState(false)
  const { aviso, ok, erro } = useAviso()

  if (carregando && !r) return <Layout><Carregando /></Layout>
  if (!r) return <Layout><p className="muted">Rota não encontrada.</p></Layout>

  async function marcar(p, status) {
    try { const res = await api.put(`/comercial/rotas/${id}/paradas/${p.id}`, { status, observacao: p.observacao }); setDados(res.data) } catch (e) { erro(e) }
  }
  async function reotimizar() {
    try { const res = await api.post(`/comercial/rotas/${id}/reotimizar`); setDados(res.data); ok('Ordem recalculada.') } catch (e) { erro(e) }
  }
  const pontos = r.paradas.filter(p => p.cliente.lat != null).map(p => ({
    id: p.id, lat: p.cliente.lat, lon: p.cliente.lon, numero: p.ordem, cor: COR_PARADA[p.status],
    titulo: `${p.ordem}. ${p.cliente.nome}`, detalhe: [p.cliente.endereco, p.cliente.bairro].filter(Boolean).join(' · '),
  }))
  const origem = r.origem_lat != null ? [[r.origem_lat, r.origem_lon]] : []
  const linha = [...origem, ...pontos.map(p => [p.lat, p.lon]), ...(r.voltar_origem ? origem : [])]
  const pontosMapa = r.origem_lat != null ? [{ id: 'origem', lat: r.origem_lat, lon: r.origem_lon, titulo: 'Saída', detalhe: r.origem_endereco, cor: 'ink' }, ...pontos] : pontos

  return (
    <Layout>
      <div className="flex justify-between items-center flex-wrap gap-2">
        <div>
          <span className="kicker">{formatarData(r.data)} · {r.distancia_km?.toLocaleString('pt-BR')} km {r.metodo_distancia === 'linha_reta' ? '(estimado)' : '(pela rua)'}</span>
          <h1 className="page-title" style={{ marginTop: 4 }}>{r.nome}</h1>
        </div>
        <div className="flex gap-2">
          {r.link_navegacao && <a className="btn btn-primary btn-sm" href={r.link_navegacao} target="_blank" rel="noopener noreferrer">Abrir no Google Maps</a>}
          <button className="btn btn-secondary btn-sm" type="button" onClick={reotimizar}>Reordenar</button>
          <button className="btn btn-secondary btn-sm" type="button" onClick={() => setDespesa(true)}>+ Custo</button>
        </div>
      </div>
      <Aviso aviso={aviso} />
      {state?.sem_localizacao?.length > 0 && <div className="alert alert-orange">Ficaram fora da rota (endereço não localizado): {state.sem_localizacao.map(x => x.nome).join(', ')}.</div>}
      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(300px, 420px) 1fr', gap: 16, alignItems: 'start' }}>
        <div className="card">
          <ol className="lista-simples" style={{ listStyle: 'none', padding: 0 }}>
            {r.paradas.map(p => (
              <li key={p.id} style={{ padding: '10px 0', borderTop: '1px solid rgb(var(--c-line) / .1)' }}>
                <div className="flex justify-between items-center">
                  <strong>{p.ordem}. {p.cliente.nome}</strong>
                  <span className={`badge ${STATUS_PARADA[p.status][0]}`}>{STATUS_PARADA[p.status][1]}</span>
                </div>
                <div className="muted text-sm">{[p.cliente.endereco, p.cliente.bairro].filter(Boolean).join(' · ')}
                  {p.distancia_anterior_km ? ` · ${p.distancia_anterior_km.toLocaleString('pt-BR')} km` : ''}</div>
                {(p.cliente.contato_nome || p.cliente.telefone) && <div className="text-sm">{p.cliente.contato_nome} {p.cliente.telefone && formatarTelefone(p.cliente.telefone)}</div>}
                {p.visitado_em && <div className="muted text-sm">em {formatarDataHora(p.visitado_em)}</div>}
                <div className="flex gap-1 flex-wrap" style={{ marginTop: 6 }}>
                  {p.status === 'pendente' ? <>
                    <button className="btn btn-primary btn-sm" type="button" onClick={() => marcar(p, 'visitado')}>Visitei</button>
                    <button className="btn btn-secondary btn-sm" type="button" onClick={() => marcar(p, 'nao_atendido')}>Não atendeu</button>
                    <button className="btn btn-ghost btn-sm" type="button" onClick={() => marcar(p, 'pulado')}>Pular</button>
                  </> : <button className="btn btn-ghost btn-sm" type="button" onClick={() => marcar(p, 'pendente')}>Desfazer</button>}
                  {p.status === 'visitado' && <button className="btn btn-secondary btn-sm" type="button" onClick={() => setVenda(p)}>+ Venda</button>}
                </div>
              </li>
            ))}
          </ol>
        </div>
        <Suspense fallback={<Carregando />}><Mapa altura={560} pontos={pontosMapa} linha={linha} /></Suspense>
      </div>
      {venda && <NovaVenda parada={venda} onClose={() => setVenda(null)} onPronta={() => { setVenda(null); ok('Venda registrada.') }} />}
      {despesa && <NovaDespesa rota={r} onClose={() => setDespesa(false)} onPronta={() => { setDespesa(false); ok('Custo registrado.') }} />}
    </Layout>
  )
}

export function NovaVenda({ parada, clienteId, onClose, onPronta }) {
  const [f, setF] = useState({ data: HOJE(), valor: '', descricao: '' })
  const [erro, setErro] = useState('')
  async function salvar(e) {
    e.preventDefault()
    try {
      await api.post('/comercial/vendas', { ...f, descricao: f.descricao || null, cliente_id: parada?.cliente.id ?? clienteId ?? null, rota_parada_id: parada?.id ?? null })
      onPronta()
    } catch (err) { setErro(mensagemErro(err)) }
  }
  return (
    <Modal title={parada ? `Venda — ${parada.cliente.nome}` : 'Nova venda'} onClose={onClose}>
      <form onSubmit={salvar}>
        {erro && <div className="alert alert-error">{erro}</div>}
        <div className="grid-2" style={{ gap: 12 }}>
          <Campo rotulo="Valor *"><input className="form-control" type="number" min="0.01" step="0.01" required value={f.valor} onChange={e => setF(x => ({ ...x, valor: e.target.value }))} /></Campo>
          <Campo rotulo="Data *"><input className="form-control" type="date" required value={f.data} onChange={e => setF(x => ({ ...x, data: e.target.value }))} /></Campo>
        </div>
        <Campo rotulo="Descrição"><input className="form-control" value={f.descricao} onChange={e => setF(x => ({ ...x, descricao: e.target.value }))} /></Campo>
        <p className="muted text-sm">A comissão é calculada pelo percentual do seu cadastro.</p>
        <button className="btn btn-primary" type="submit">Registrar</button>
      </form>
    </Modal>
  )
}

export function NovaDespesa({ rota, onClose, onPronta }) {
  const [f, setF] = useState({ data: rota?.data || HOJE(), tipo: 'combustivel', valor: '', km: '', descricao: '' })
  const [erro, setErro] = useState('')
  async function salvar(e) {
    e.preventDefault()
    try {
      await api.post('/comercial/despesas', { ...f, km: f.km ? Number(f.km) : null, descricao: f.descricao || null, rota_id: rota?.id ?? null })
      onPronta()
    } catch (err) { setErro(mensagemErro(err)) }
  }
  return (
    <Modal title="Registrar custo" onClose={onClose}>
      <form onSubmit={salvar}>
        {erro && <div className="alert alert-error">{erro}</div>}
        <div className="grid-2" style={{ gap: 12 }}>
          <Campo rotulo="Tipo"><select className="form-control" value={f.tipo} onChange={e => setF(x => ({ ...x, tipo: e.target.value }))}>
            {TIPOS_DESPESA.map(([v, n]) => <option key={v} value={v}>{n}</option>)}</select></Campo>
          <Campo rotulo="Valor *"><input className="form-control" type="number" min="0.01" step="0.01" required value={f.valor} onChange={e => setF(x => ({ ...x, valor: e.target.value }))} /></Campo>
          <Campo rotulo="Data *"><input className="form-control" type="date" required value={f.data} onChange={e => setF(x => ({ ...x, data: e.target.value }))} /></Campo>
          <Campo rotulo="Km rodados"><input className="form-control" type="number" min="0" step="0.1" value={f.km} onChange={e => setF(x => ({ ...x, km: e.target.value }))} /></Campo>
        </div>
        <Campo rotulo="Descrição"><input className="form-control" value={f.descricao} onChange={e => setF(x => ({ ...x, descricao: e.target.value }))} /></Campo>
        <button className="btn btn-primary" type="submit">Registrar</button>
      </form>
    </Modal>
  )
}
