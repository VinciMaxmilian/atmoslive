import { useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../../components/Layout'
import GlassTabs from '../../components/GlassTabs'
import { Carregando, SituacaoDocumento, formatarData, formatarDataHora, useDados } from '../../components/atmos/ui'
import { pode, usePlataforma } from '../../lib/plataforma'

export default function Vencimentos() {
  const plat = usePlataforma()
  const [aba, setAba] = useState('vencimentos')
  const [dias, setDias] = useState(30)
  const venc = useDados('/pessoas/vencimentos', { dias })
  const analise = useDados(pode(plat, 'pessoas:documentos') ? '/pessoas/documentos-em-analise' : null)
  const abas = [{ key: 'vencimentos', label: 'Vencidos e vencendo' },
    ...(pode(plat, 'pessoas:documentos') ? [{ key: 'analise', label: `Enviados para análise${analise.dados?.length ? ` (${analise.dados.length})` : ''}` }] : [])]
  return (
    <Layout>
      <h1 className="page-title">Documentos das pessoas</h1>
      <GlassTabs tabs={abas} active={aba} onChange={setAba} />
      <div style={{ marginTop: 16 }}>
        {aba === 'vencimentos' && (
          <div className="card">
            <div className="flex gap-2 items-center" style={{ marginBottom: 12 }}>
              <span className="muted">Vencendo nos próximos</span>
              <select className="input" aria-label="Dias" value={dias} onChange={e => setDias(Number(e.target.value))}>
                {[7, 15, 30, 60, 90, 180].map(d => <option key={d} value={d}>{d} dias</option>)}
              </select>
              <span className="muted">(e todos os já vencidos)</span>
            </div>
            {venc.carregando && !venc.dados ? <Carregando /> : (
              <div className="table-wrap">
                <table><thead><tr><th>Pessoa</th><th>Documento</th><th>Válido até</th><th>Situação</th></tr></thead>
                  <tbody>
                    {venc.dados?.length === 0 && <tr><td colSpan={4} className="muted">Nada vencido ou vencendo.</td></tr>}
                    {venc.dados?.map(d => (
                      <tr key={d.id}>
                        <td><Link to={`/pessoas/${d.pessoa_id}`}>{d.pessoa_nome}</Link></td>
                        <td>{d.tipo}</td><td>{formatarData(d.valido_ate)}</td>
                        <td><SituacaoDocumento situacao={d.situacao} dias={d.dias_para_vencer} /></td>
                      </tr>
                    ))}
                  </tbody></table>
              </div>
            )}
          </div>
        )}
        {aba === 'analise' && (
          <div className="card">
            <p className="muted text-sm">Enviados pelas próprias pessoas. Abra a ficha para conferir o arquivo e aprovar ou recusar.</p>
            <div className="table-wrap">
              <table><thead><tr><th>Pessoa</th><th>Documento</th><th>Enviado em</th><th /></tr></thead>
                <tbody>
                  {analise.dados?.length === 0 && <tr><td colSpan={4} className="muted">Nada aguardando análise.</td></tr>}
                  {analise.dados?.map(d => (
                    <tr key={d.id}>
                      <td>{d.pessoa_nome}</td><td>{d.tipo}</td><td>{formatarDataHora(d.criado_em)}</td>
                      <td><Link className="btn btn-secondary btn-sm" to={`/pessoas/${d.pessoa_id}`}>Analisar</Link></td>
                    </tr>
                  ))}
                </tbody></table>
            </div>
          </div>
        )}
      </div>
    </Layout>
  )
}
