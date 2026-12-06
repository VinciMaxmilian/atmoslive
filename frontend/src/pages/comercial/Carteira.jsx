import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import Layout from '../../components/Layout'
import Modal from '../../components/Modal'
import { Formulario } from '../../components/atmos/Cadastro'
import { Aviso, Campo, Carregando, formatarTelefone, useAviso, useDados } from '../../components/atmos/ui'
import api, { mensagemErro } from '../../api'
import { HOJE, STATUS_CLIENTE, formatarCnpj } from './comum'

const CAMPOS = [
  { nome: 'nome', rotulo: 'Nome', obrigatorio: true }, { nome: 'cnpj', rotulo: 'CNPJ' },
  { nome: 'status', rotulo: 'Situação', tipo: 'select', obrigatorio: true, padrao: 'prospect', opcoes: Object.entries(STATUS_CLIENTE).map(([k, [, n]]) => [k, n]) },
  { nome: 'contato_nome', rotulo: 'Pessoa de contato' }, { nome: 'telefone', rotulo: 'Telefone' }, { nome: 'email', rotulo: 'E-mail' },
  { nome: 'logradouro', rotulo: 'Endereço' }, { nome: 'numero', rotulo: 'Número' }, { nome: 'bairro', rotulo: 'Bairro' },
  { nome: 'cidade', rotulo: 'Cidade' }, { nome: 'uf', rotulo: 'UF' }, { nome: 'cep', rotulo: 'CEP' },
  { nome: 'observacoes', rotulo: 'Observações', tipo: 'area' },
  { nome: 'nao_contatar', rotulo: 'Pediu para não ser contatado (LGPD)', tipo: 'bool', padrao: false },
]

export default function Carteira() {
  const navigate = useNavigate()
  const [status, setStatus] = useState('')
  const [busca, setBusca] = useState('')
  const { dados, recarregar, carregando } = useDados('/comercial/clientes', { status: status || undefined, busca: busca || undefined, limit: 1000 })
  const [sel, setSel] = useState(new Set())
  const [edicao, setEdicao] = useState(null)
  const [novaRota, setNovaRota] = useState(false)
  const [localizando, setLocalizando] = useState(false)
  const { aviso, ok, erro } = useAviso()

  async function localizar() {
    setLocalizando(true)
    try {
      const r = await api.post('/comercial/clientes/geocodificar', null, { params: { limite: 25 } })
      ok(`${r.data.localizados} localizado(s) no mapa; ${r.data.restantes_sem_local} ainda sem local.`)
      await recarregar()
    } catch (e) { erro(e) } finally { setLocalizando(false) }
  }
  const semLocal = (dados?.itens || []).filter(c => c.lat === null).length
  const alternar = id => setSel(s => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n })

  return (
    <Layout>
      <div className="flex justify-between items-center flex-wrap gap-2">
        <h1 className="page-title">Carteira</h1>
        <div className="flex gap-2">
          {semLocal > 0 && <button className={`btn btn-secondary btn-sm${localizando ? ' btn-loading' : ''}`} type="button" onClick={localizar} disabled={localizando}>Localizar no mapa ({semLocal})</button>}
          <button className="btn btn-secondary btn-sm" type="button" onClick={() => setEdicao({})}>+ Cliente</button>
          <button className="btn btn-primary btn-sm" type="button" disabled={!sel.size} onClick={() => setNovaRota(true)}>Gerar rota com {sel.size || ''}</button>
        </div>
      </div>
      <Aviso aviso={aviso} />
      <div className="flex gap-2 flex-wrap items-center" style={{ marginBottom: 12 }}>
        <input className="input" type="search" placeholder="Nome, CNPJ, cidade…" aria-label="Buscar" value={busca} onChange={e => setBusca(e.target.value)} />
        {[['', 'Todos'], ...Object.entries(STATUS_CLIENTE).map(([k, [, n]]) => [k, n])].map(([k, n]) => (
          <button key={k} type="button" className={`chip${status === k ? ' chip-ativo' : ''}`} onClick={() => setStatus(k)}>{n}</button>
        ))}
      </div>
      <div className="card">
        {carregando && !dados ? <Carregando /> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th /><th>Empresa</th><th>Situação</th><th>Endereço</th><th>Contato</th><th /></tr></thead>
              <tbody>
                {dados?.itens.length === 0 && <tr><td colSpan={6} className="muted">Carteira vazia. Adicione empresas pela Prospecção.</td></tr>}
                {dados?.itens.map(c => (
                  <tr key={c.id} className={c.nao_contatar ? 'linha-inativa' : undefined}>
                    <td><input type="checkbox" aria-label={`Marcar ${c.nome}`} disabled={c.nao_contatar} checked={sel.has(c.id)} onChange={() => alternar(c.id)} /></td>
                    <td><strong>{c.nome}</strong><div className="muted text-sm">{c.cnpj ? formatarCnpj(c.cnpj) : 'sem CNPJ'}{c.nao_contatar && ' · não contatar'}</div></td>
                    <td><span className={`badge ${STATUS_CLIENTE[c.status]?.[0]}`}>{STATUS_CLIENTE[c.status]?.[1]}</span></td>
                    <td className="text-sm">{[c.logradouro, c.numero].filter(Boolean).join(', ')}<div className="muted">{[c.bairro, c.cidade].filter(Boolean).join(' · ')}{c.lat === null && ' · sem local no mapa'}</div></td>
                    <td className="text-sm">{c.contato_nome && <div>{c.contato_nome}</div>}{c.telefone ? formatarTelefone(c.telefone) : '—'}</td>
                    <td><button className="btn btn-ghost btn-sm" type="button" onClick={() => setEdicao(c)}>Editar</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {edicao && (
        <Formulario titulo={edicao.id ? 'Editar cliente' : 'Novo cliente'} campos={CAMPOS} inicial={edicao} onClose={() => setEdicao(null)}
                    onSalvar={async d => {
                      if (edicao.id) await api.put(`/comercial/clientes/${edicao.id}`, d)
                      else await api.post('/comercial/clientes', d)
                      setEdicao(null); await recarregar()
                    }} />
      )}
      {novaRota && <NovaRota ids={[...sel]} onClose={() => setNovaRota(false)} onPronta={r => navigate(`/comercial/rotas/${r.id}`, { state: { sem_localizacao: r.sem_localizacao } })} />}
    </Layout>
  )
}

function NovaRota({ ids, onClose, onPronta }) {
  const [f, setF] = useState({ nome: `Visitas ${new Date().toLocaleDateString('pt-BR')}`, data: HOJE(), origem_endereco: '', voltar_origem: true })
  const [erro, setErro] = useState('')
  const [gerando, setGerando] = useState(false)
  async function gerar(e) {
    e.preventDefault()
    setGerando(true)
    try {
      const r = await api.post('/comercial/rotas', { ...f, origem_endereco: f.origem_endereco || null, cliente_ids: ids })
      onPronta(r.data)
    } catch (err) { setErro(mensagemErro(err)) } finally { setGerando(false) }
  }
  return (
    <Modal title={`Gerar rota com ${ids.length} visita(s)`} onClose={onClose}>
      <form onSubmit={gerar}>
        {erro && <div className="alert alert-error">{erro}</div>}
        <div className="grid-2" style={{ gap: 12 }}>
          <Campo rotulo="Nome *"><input className="form-control" required value={f.nome} onChange={e => setF(x => ({ ...x, nome: e.target.value }))} /></Campo>
          <Campo rotulo="Data *"><input className="form-control" type="date" required value={f.data} onChange={e => setF(x => ({ ...x, data: e.target.value }))} /></Campo>
        </div>
        <Campo rotulo="Saída de" ajuda="Vazio = a base cadastrada do representante">
          <input className="form-control" placeholder="Endereço de partida" value={f.origem_endereco} onChange={e => setF(x => ({ ...x, origem_endereco: e.target.value }))} />
        </Campo>
        <label className="perm-check"><input type="checkbox" checked={f.voltar_origem} onChange={e => setF(x => ({ ...x, voltar_origem: e.target.checked }))} /> Voltar ao ponto de saída</label>
        <p className="muted text-sm">O sistema localiza os endereços no mapa e organiza a ordem das visitas para a menor distância.</p>
        <button className={`btn btn-primary${gerando ? ' btn-loading' : ''}`} type="submit" disabled={gerando}>Gerar rota</button>
      </form>
    </Modal>
  )
}
