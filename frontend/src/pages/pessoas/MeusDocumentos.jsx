import { useState } from 'react'
import Layout from '../../components/Layout'
import Modal from '../../components/Modal'
import { Aviso, Campo, Carregando, SituacaoDocumento, formatarData, useAviso, useDados } from '../../components/atmos/ui'
import api, { mensagemErro } from '../../api'

const MOTIVO = { ausente: 'Falta enviar', vencido: 'Vencido — envie o novo', em_analise: 'Enviado, em análise', recusado: 'Recusado — envie de novo' }

/** A própria pessoa vê o que a organização exige dela e envia. */
export default function MeusDocumentos() {
  const { dados, erro, carregando, recarregar } = useDados('/pessoas/eu')
  const [enviar, setEnviar] = useState(null)
  const { aviso, ok } = useAviso()

  if (carregando && !dados) return <Layout><Carregando /></Layout>
  if (erro) {
    return (
      <Layout>
        <h1 className="page-title">Meus documentos</h1>
        <p className="muted">Seu usuário não está ligado a um cadastro de pessoa. Fale com o RH.</p>
      </Layout>
    )
  }
  const pendentes = Object.fromEntries(dados.pendencias.map(x => [x.tipo_id, x]))
  return (
    <Layout>
      <span className="kicker">{[dados.pessoa.categoria, dados.pessoa.unidade].filter(Boolean).join(' · ')}</span>
      <h1 className="page-title" style={{ marginTop: 4 }}>Meus documentos</h1>
      <Aviso aviso={aviso} />
      {dados.pendencias.filter(x => x.motivo !== 'em_analise').length === 0
        ? <div className="alert alert-success">Tudo em dia: nenhum documento pendente.</div>
        : <p className="muted">A organização pede os documentos abaixo. Envie uma foto ou PDF de cada um.</p>}

      <div className="card" style={{ marginBottom: 16 }}>
        <div className="table-wrap">
          <table>
            <thead><tr><th>Documento</th><th>Situação</th><th /></tr></thead>
            <tbody>
              {dados.requisitos.length === 0 && <tr><td colSpan={3} className="muted">Nenhum documento exigido.</td></tr>}
              {dados.requisitos.map(r => {
                const pend = pendentes[r.tipo_id]
                return (
                  <tr key={r.tipo_id}>
                    <td><strong>{r.tipo}</strong>{r.descricao && <div className="muted text-sm">{r.descricao}</div>}</td>
                    <td>{pend ? <span className={`badge ${pend.motivo === 'em_analise' ? 'badge-blue' : 'badge-orange'}`}>{MOTIVO[pend.motivo]}</span>
                      : <span className="badge badge-green">Entregue</span>}</td>
                    <td>
                      {pend && pend.motivo !== 'em_analise' && (r.permite_envio
                        ? <button className="btn btn-primary btn-sm" type="button" onClick={() => setEnviar(r)}>Enviar</button>
                        : <span className="muted text-sm">entregue ao responsável</span>)}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>

      {dados.documentos.length > 0 && (
        <div className="card">
          <div className="section-title">Enviados</div>
          <ul className="lista-simples">
            {dados.documentos.map(d => (
              <li key={d.id}>
                {d.tipo} · <SituacaoDocumento situacao={d.situacao} dias={d.dias_para_vencer} />
                {d.valido_ate && <span className="muted text-sm"> · válido até {formatarData(d.valido_ate)}</span>}
                {d.motivo_recusa && <div className="muted text-sm">Motivo da recusa: {d.motivo_recusa}</div>}
              </li>
            ))}
          </ul>
        </div>
      )}

      {enviar && <Enviar requisito={enviar} onClose={() => setEnviar(null)}
                         onPronto={async () => { setEnviar(null); await recarregar(); ok('Enviado. O RH vai analisar.') }} />}
    </Layout>
  )
}

function Enviar({ requisito, onClose, onPronto }) {
  const [f, setF] = useState({ numero: '', emitido_em: '', valido_ate: '' })
  const [arquivo, setArquivo] = useState(null)
  const [erro, setErro] = useState('')
  const [enviando, setEnviando] = useState(false)
  async function salvar(e) {
    e.preventDefault()
    setEnviando(true)
    const fd = new FormData()
    fd.append('tipo_id', requisito.tipo_id)
    for (const [k, v] of Object.entries(f)) if (v) fd.append(k, v)
    fd.append('arquivo', arquivo)
    try { await api.post('/pessoas/eu/documentos', fd); onPronto() } catch (err) { setErro(mensagemErro(err)) } finally { setEnviando(false) }
  }
  return (
    <Modal title={`Enviar ${requisito.tipo}`} onClose={onClose}>
      <form onSubmit={salvar}>
        {erro && <div className="alert alert-error">{erro}</div>}
        {requisito.descricao && <p className="muted text-sm">{requisito.descricao}</p>}
        <Campo rotulo="Arquivo (foto ou PDF) *">
          <input type="file" accept=".pdf,.jpg,.jpeg,.png,.webp" onChange={e => setArquivo(e.target.files[0])} />
        </Campo>
        <div className="grid-3" style={{ gap: 12 }}>
          <Campo rotulo="Número"><input className="form-control" value={f.numero} onChange={e => setF(x => ({ ...x, numero: e.target.value }))} /></Campo>
          <Campo rotulo="Emissão"><input className="form-control" type="date" value={f.emitido_em} onChange={e => setF(x => ({ ...x, emitido_em: e.target.value }))} /></Campo>
          <Campo rotulo="Válido até"><input className="form-control" type="date" value={f.valido_ate} onChange={e => setF(x => ({ ...x, valido_ate: e.target.value }))} /></Campo>
        </div>
        <button className={`btn btn-primary${enviando ? ' btn-loading' : ''}`} type="submit" disabled={!arquivo || enviando}>Enviar</button>
      </form>
    </Modal>
  )
}
