import { lazy, Suspense } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../../components/Layout'
import { Carregando, Indicador, formatarMoeda, useDados } from '../../components/atmos/ui'
import { formatarTelefone } from '../../components/atmos/ui'
import { STATUS_CLIENTE } from './comum'

const Mapa = lazy(() => import('../../components/atmos/Mapa'))

export default function Resumo() {
  const { dados: r } = useDados('/comercial/resumo')
  const eu = useDados('/comercial/eu').dados
  const { dados: pontos } = useDados('/comercial/mapa')
  const carteira = r?.carteira || {}
  return (
    <Layout>
      <div className="flex justify-between items-center flex-wrap gap-2">
        <div>
          <span className="kicker">{eu?.representante?.nome || (eu?.gerir ? 'Gestão da equipe' : '')}</span>
          <h1 className="page-title" style={{ marginTop: 4 }}>Comercial</h1>
        </div>
        <div className="flex gap-2">
          <Link className="btn btn-secondary btn-sm" to="/comercial/prospeccao">Prospectar</Link>
          <Link className="btn btn-primary btn-sm" to="/comercial/clientes">Montar rota</Link>
        </div>
      </div>
      {eu?.gerir && r?.base_receita === 0 && (
        <div className="alert alert-info">A base de empresas está vazia. <Link to="/comercial/base">Importe a sua região da Receita Federal</Link> para prospectar.</div>
      )}
      {!r ? <Carregando /> : (
        <div className="flex flex-wrap gap-3" style={{ marginBottom: 16 }}>
          <Indicador nome="Clientes" valor={carteira.cliente || 0} detalhe={`${(carteira.prospect || 0) + (carteira.contatado || 0)} prospects`} />
          <Indicador nome="Rotas hoje" valor={r.rotas_hoje} />
          <Indicador nome="Vendas no mês" valor={formatarMoeda(r.vendas_mes)} />
          <Indicador nome="Comissão no mês" valor={formatarMoeda(r.comissao_mes)} />
          <Indicador nome="Custos no mês" valor={formatarMoeda(r.despesas_mes)} />
        </div>
      )}
      <div className="flex justify-between items-center">
        <h2 className="section-title">Carteira no mapa</h2>
        <div className="chips">{Object.entries(STATUS_CLIENTE).map(([k, [, n]]) => <span key={k} className="chip">{n}: {carteira[k] || 0}</span>)}</div>
      </div>
      <Suspense fallback={<Carregando />}>
        <Mapa altura={460} pontos={(pontos || []).map(p => ({
          id: p.id, lat: p.lat, lon: p.lon, titulo: p.nome, cor: STATUS_CLIENTE[p.status]?.[2],
          detalhe: [STATUS_CLIENTE[p.status]?.[1], p.bairro, p.telefone && formatarTelefone(p.telefone)].filter(Boolean).join(' · '),
        }))} />
      </Suspense>
      {pontos?.length === 0 && <p className="muted text-sm">Nenhum cliente localizado no mapa ainda. Na carteira, use "Localizar no mapa".</p>}
    </Layout>
  )
}
