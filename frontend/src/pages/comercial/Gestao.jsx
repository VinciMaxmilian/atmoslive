import { useState } from 'react'
import Layout from '../../components/Layout'
import Cadastro from '../../components/atmos/Cadastro'
import RespostaIA from '../../components/RespostaIA'
import { Aviso, Campo, Carregando, formatarData, formatarDataHora, formatarMoeda, useAviso, useDados } from '../../components/atmos/ui'
import api, { mensagemErro } from '../../api'
import { iaAtiva, usePlataforma } from '../../lib/plataforma'
import { HOJE, INICIO_MES, NOME_DESPESA, UFS } from './comum'
import { NovaDespesa, NovaVenda } from './Rotas'

function Periodo({ periodo, setPeriodo }) {
  return (
    <div className="flex gap-2 items-center flex-wrap" style={{ marginBottom: 12 }}>
      <input className="input" type="date" aria-label="De" value={periodo.de} onChange={e => setPeriodo(p => ({ ...p, de: e.target.value }))} />
      <span className="muted">a</span>
      <input className="input" type="date" aria-label="Até" value={periodo.ate} onChange={e => setPeriodo(p => ({ ...p, ate: e.target.value }))} />
    </div>
  )
}

export function Vendas() {
  const eu = useDados('/comercial/eu').dados
  const reps = useDados('/comercial/representantes').dados || []
  const [periodo, setPeriodo] = useState({ de: INICIO_MES(), ate: HOJE() })
  const { dados, recarregar } = useDados('/comercial/vendas', periodo)
  const [nova, setNova] = useState(false)
  const { aviso, ok, erro } = useAviso()
  const nomeRep = id => reps.find(r => r.id === id)?.nome
  async function comissao(v, paga) {
    try { await api.put(`/comercial/vendas/${v.id}/comissao`, { paga }); await recarregar() } catch (e) { erro(e) }
  }
  const total = (dados || []).reduce((s, v) => s + Number(v.valor), 0)
  const comissoes = (dados || []).reduce((s, v) => s + Number(v.comissao_valor), 0)
  return (
    <Layout>
      <div className="flex justify-between items-center">
        <h1 className="page-title">Vendas e comissões</h1>
        {eu?.representante && <button className="btn btn-primary btn-sm" type="button" onClick={() => setNova(true)}>+ Venda</button>}
      </div>
      <Aviso aviso={aviso} />
      <Periodo periodo={periodo} setPeriodo={setPeriodo} />
      <div className="flex gap-3 flex-wrap" style={{ marginBottom: 12 }}>
        <span className="chip">Vendido: {formatarMoeda(total)}</span><span className="chip">Comissões: {formatarMoeda(comissoes)}</span>
      </div>
      <div className="card">
        <div className="table-wrap">
          <table><thead><tr><th>Data</th>{eu?.gerir && <th>Representante</th>}<th>Cliente</th><th style={{ textAlign: 'right' }}>Valor</th><th>Comissão</th><th /></tr></thead>
            <tbody>
              {dados?.length === 0 && <tr><td colSpan={6} className="muted">Nenhuma venda no período.</td></tr>}
              {dados?.map(v => (
                <tr key={v.id}>
                  <td>{formatarData(v.data)}</td>{eu?.gerir && <td>{nomeRep(v.representante_id)}</td>}
                  <td>{v.cliente_nome || '—'}{v.descricao && <div className="muted text-sm">{v.descricao}</div>}</td>
                  <td style={{ textAlign: 'right' }}>{formatarMoeda(v.valor)}</td>
                  <td>{formatarMoeda(v.comissao_valor)} <span className="muted text-sm">({Number(v.comissao_percentual)}%)</span>{' '}
                    <span className={`badge ${v.comissao_status === 'paga' ? 'badge-green' : 'badge-orange'}`}>{v.comissao_status}</span></td>
                  <td>{eu?.gerir && (v.comissao_status === 'paga'
                    ? <button className="btn btn-ghost btn-sm" type="button" onClick={() => comissao(v, false)}>Desfazer pagamento</button>
                    : <button className="btn btn-secondary btn-sm" type="button" onClick={() => comissao(v, true)}>Marcar paga</button>)}</td>
                </tr>
              ))}
            </tbody></table>
        </div>
      </div>
      {nova && <NovaVendaCarteira onClose={() => setNova(false)} onPronta={async () => { setNova(false); await recarregar(); ok('Venda registrada.') }} />}
    </Layout>
  )
}

function NovaVendaCarteira({ onClose, onPronta }) {
  const clientes = useDados('/comercial/clientes', { limit: 1000 }).dados?.itens || []
  const [clienteId, setClienteId] = useState('')
  if (!clienteId) {
    return (
      <NovaVendaEscolha clientes={clientes} onClose={onClose} onEscolher={setClienteId} />
    )
  }
  return <NovaVenda clienteId={Number(clienteId)} onClose={onClose} onPronta={onPronta} />
}

function NovaVendaEscolha({ clientes, onClose, onEscolher }) {
  const [id, setId] = useState('')
  return (
    <div className="modal-overlay" onClick={e => e.target === e.currentTarget && onClose()}>
      <div className="modal" style={{ maxWidth: 480 }}>
        <div className="modal-header"><h3>Para qual cliente?</h3><button className="modal-close" type="button" onClick={onClose} aria-label="Fechar">✕</button></div>
        <div className="modal-body">
          <select className="form-control" aria-label="Cliente" value={id} onChange={e => setId(e.target.value)}>
            <option value="">—</option>{clientes.map(c => <option key={c.id} value={c.id}>{c.nome}</option>)}
          </select>
          <button className="btn btn-primary" type="button" style={{ marginTop: 12 }} disabled={!id} onClick={() => onEscolher(id)}>Continuar</button>
        </div>
      </div>
    </div>
  )
}

export function Despesas() {
  const eu = useDados('/comercial/eu').dados
  const [periodo, setPeriodo] = useState({ de: INICIO_MES(), ate: HOJE() })
  const { dados, recarregar } = useDados('/comercial/despesas', periodo)
  const [nova, setNova] = useState(false)
  const { aviso, ok, erro } = useAviso()
  async function excluir(d) { try { await api.delete(`/comercial/despesas/${d.id}`); await recarregar() } catch (e) { erro(e) } }
  const porTipo = {}
  for (const d of dados || []) porTipo[d.tipo] = (porTipo[d.tipo] || 0) + Number(d.valor)
  return (
    <Layout>
      <div className="flex justify-between items-center">
        <h1 className="page-title">Custos</h1>
        {eu?.representante && <button className="btn btn-primary btn-sm" type="button" onClick={() => setNova(true)}>+ Custo</button>}
      </div>
      <Aviso aviso={aviso} />
      <Periodo periodo={periodo} setPeriodo={setPeriodo} />
      <div className="chips" style={{ marginBottom: 12 }}>{Object.entries(porTipo).map(([t, v]) => <span key={t} className="chip">{NOME_DESPESA[t]}: {formatarMoeda(v)}</span>)}</div>
      <div className="card">
        <div className="table-wrap">
          <table><thead><tr><th>Data</th><th>Tipo</th><th>Descrição</th><th>Km</th><th style={{ textAlign: 'right' }}>Valor</th><th /></tr></thead>
            <tbody>
              {dados?.length === 0 && <tr><td colSpan={6} className="muted">Nenhum custo no período.</td></tr>}
              {dados?.map(d => (
                <tr key={d.id}>
                  <td>{formatarData(d.data)}</td><td>{NOME_DESPESA[d.tipo]}</td><td className="muted">{d.descricao || ''}</td>
                  <td>{d.km ?? '—'}</td><td style={{ textAlign: 'right' }}>{formatarMoeda(d.valor)}</td>
                  <td><button className="btn btn-danger-link" type="button" onClick={() => excluir(d)}>Excluir</button></td>
                </tr>
              ))}
            </tbody></table>
        </div>
      </div>
      {nova && <NovaDespesa onClose={() => setNova(false)} onPronta={async () => { setNova(false); await recarregar(); ok('Custo registrado.') }} />}
    </Layout>
  )
}

export function Relatorio() {
  const plat = usePlataforma()
  const [periodo, setPeriodo] = useState({ de: INICIO_MES(), ate: HOJE() })
  const { dados: rel, carregando } = useDados('/comercial/relatorio', periodo)
  const [analise, setAnalise] = useState(null)
  const [analisando, setAnalisando] = useState(false)
  const { aviso, erro } = useAviso()
  async function analisar() {
    setAnalisando(true)
    try { const r = await api.post('/comercial/ia/analise', periodo); setAnalise(r.data) } catch (e) { erro(mensagemErro(e, 'A IA não respondeu')) } finally { setAnalisando(false) }
  }
  const t = rel?.totais
  return (
    <Layout>
      <div className="flex justify-between items-center">
        <h1 className="page-title">Relatório comercial</h1>
        {iaAtiva(plat) && <button className={`btn btn-secondary btn-sm${analisando ? ' btn-loading' : ''}`} type="button" onClick={analisar} disabled={analisando}>Analisar com IA</button>}
      </div>
      <Aviso aviso={aviso} />
      <Periodo periodo={periodo} setPeriodo={setPeriodo} />
      {analise && <div className="card ia-resposta" style={{ marginBottom: 16 }}><span className="kicker">Análise gerada por IA</span><RespostaIA resposta={{ ...analise, fontes: [] }} embutida /></div>}
      {carregando && !rel ? <Carregando /> : t && (
        <>
          <div className="flex flex-wrap gap-3" style={{ marginBottom: 16 }}>
            {[['Visitas', t.visitas], ['Vendas', `${t.vendas_qtd} · ${formatarMoeda(t.vendas_valor)}`], ['Comissões', formatarMoeda(t.comissao)],
              ['Custos', formatarMoeda(t.despesas)], ['Resultado (comissão − custos)', formatarMoeda(t.resultado)], ['Km rodados', t.km]].map(([n, v]) => (
              <div key={n} className="card" style={{ flex: '1 1 170px' }}><div className="kicker">{n}</div><div style={{ fontSize: 22, fontWeight: 600 }}>{v}</div></div>
            ))}
          </div>
          <div className="card">
            <div className="table-wrap">
              <table><thead><tr><th>Representante</th><th>Visitas</th><th>Conversão</th><th>Vendas</th><th>Ticket médio</th><th>Comissão (pendente)</th><th>Custos</th><th>Km</th><th>Resultado</th></tr></thead>
                <tbody>
                  {rel.representantes.map(r => (
                    <tr key={r.representante_id}>
                      <td><strong>{r.nome}</strong>{r.meta && <div className="muted text-sm">meta {formatarMoeda(r.meta)}</div>}</td>
                      <td>{r.visitas}</td><td>{r.conversao_visitas != null ? `${r.conversao_visitas}%` : '—'}</td>
                      <td>{r.vendas_qtd} · {formatarMoeda(r.vendas_valor)}</td><td>{r.ticket_medio ? formatarMoeda(r.ticket_medio) : '—'}</td>
                      <td>{formatarMoeda(r.comissao)} <span className="muted text-sm">({formatarMoeda(r.comissao_pendente)})</span></td>
                      <td title={Object.entries(r.despesas_por_tipo).map(([k, v]) => `${NOME_DESPESA[k]}: ${formatarMoeda(v)}`).join('\n')}>{formatarMoeda(r.despesas)}</td>
                      <td>{r.km_rodados}</td><td><strong>{formatarMoeda(r.resultado)}</strong></td>
                    </tr>
                  ))}
                </tbody></table>
            </div>
          </div>
        </>
      )}
    </Layout>
  )
}

export function Representantes() {
  const usuarios = useDados('/usuarios').dados || []
  return (
    <Layout>
      <h1 className="page-title">Representantes</h1>
      <p className="muted">Cada representante é um usuário do sistema (dê a ele o perfil <code>representante</code> em Permissões). A comissão padrão vale para as vendas que ele registrar.</p>
      <Cadastro url="/comercial/representantes" podeEditar rotuloNovo="+ Representante"
        colunas={[{ rotulo: 'Nome', valor: r => <strong>{r.nome}</strong> }, { rotulo: 'Usuário', valor: r => usuarios.find(u => u.id === r.usuario_id)?.username || `#${r.usuario_id}` },
          { rotulo: 'Comissão', valor: r => `${Number(r.percentual_comissao)}%` }, { rotulo: 'Custo/km', valor: r => formatarMoeda(r.custo_km) },
          { rotulo: 'Meta mensal', valor: r => r.meta_mensal ? formatarMoeda(r.meta_mensal) : '—' },
          { rotulo: 'Base', valor: r => r.base_endereco ? `${r.base_endereco}${r.base_lat == null ? ' (não localizada)' : ''}` : '—' }]}
        campos={[{ nome: 'usuario_id', rotulo: 'Usuário', tipo: 'select', numerico: true, obrigatorio: true, opcoes: usuarios.map(u => [u.id, u.username]) },
          { nome: 'nome', rotulo: 'Nome', obrigatorio: true },
          { nome: 'percentual_comissao', rotulo: 'Comissão (%)', tipo: 'numero', passo: '0.01', minimo: 0, padrao: '0' },
          { nome: 'custo_km', rotulo: 'Custo por km (R$)', tipo: 'numero', passo: '0.01', minimo: 0, padrao: '0' },
          { nome: 'meta_mensal', rotulo: 'Meta mensal (R$)', tipo: 'numero', passo: '0.01', minimo: 0 },
          { nome: 'base_endereco', rotulo: 'Endereço de saída das rotas', tipo: 'area' },
          { nome: 'ativo', rotulo: 'Ativo', tipo: 'bool' }]} />
    </Layout>
  )
}

export function Base() {
  const { dados: b, recarregar } = useDados('/comercial/base')
  const [f, setF] = useState({ ufs: ['SP'], baixar: true, apenas_ativas: true, competencia: '' })
  const { aviso, ok, erro } = useAviso()
  async function importar(e) {
    e.preventDefault()
    try {
      await api.post('/comercial/base/importar', { ...f, competencia: f.competencia || null })
      ok('Importação enfileirada. Baixar o Brasil inteiro leva tempo (≈5 GB); a página mostra o andamento.')
      setTimeout(recarregar, 3000)
    } catch (err) { erro(err) }
  }
  const u = b?.ultima_importacao
  return (
    <Layout>
      <h1 className="page-title">Base da Receita Federal</h1>
      <p className="muted">Empresas para prospecção, a partir dos dados abertos do CNPJ. Só a região escolhida fica no banco local.</p>
      <Aviso aviso={aviso} />
      {b && (
        <div className="card" style={{ marginBottom: 16 }}>
          <div className="flex gap-3 flex-wrap">
            <span className="chip chip-ativo">{b.total.toLocaleString('pt-BR')} estabelecimentos</span>
            {Object.entries(b.por_uf).map(([uf, n]) => <span key={uf} className="chip">{uf}: {n.toLocaleString('pt-BR')}</span>)}
            <span className="chip">{b.cnaes} CNAEs</span>
          </div>
          {u && <p className="text-sm" style={{ marginTop: 10 }}>Última importação: <strong>{u.status}</strong>{u.competencia && ` (dados de ${u.competencia})`} ·
            {' '}{u.gravados.toLocaleString('pt-BR')} gravados de {u.lidos.toLocaleString('pt-BR')} lidos · {formatarDataHora(u.iniciado_em)}{u.erro && <> · {u.erro}</>}</p>}
          <p className="muted text-sm">{b.aviso}</p>
          <button className="btn btn-ghost btn-sm" type="button" onClick={recarregar}>Atualizar</button>
        </div>
      )}
      <form className="card" onSubmit={importar}>
        <div className="section-title">Importar</div>
        <Campo rotulo="Estados"><div className="perm-grid">{UFS.map(uf => (
          <label key={uf} className="perm-check"><input type="checkbox" checked={f.ufs.includes(uf)}
            onChange={() => setF(x => ({ ...x, ufs: x.ufs.includes(uf) ? x.ufs.filter(y => y !== uf) : [...x.ufs, uf] }))} /> {uf}</label>))}</div></Campo>
        <div className="grid-2" style={{ gap: 12 }}>
          <Campo rotulo="Mês dos dados (AAAA-MM)" ajuda="Vazio = o mais recente publicado"><input className="form-control" placeholder="2026-11" value={f.competencia} onChange={e => setF(x => ({ ...x, competencia: e.target.value }))} /></Campo>
        </div>
        <label className="perm-check"><input type="checkbox" checked={f.baixar} onChange={e => setF(x => ({ ...x, baixar: e.target.checked }))} /> Baixar da Receita agora (senão, usa os arquivos já na pasta do servidor)</label>
        <label className="perm-check"><input type="checkbox" checked={f.apenas_ativas} onChange={e => setF(x => ({ ...x, apenas_ativas: e.target.checked }))} /> Só empresas ativas</label>
        <button className="btn btn-primary" type="submit" disabled={!f.ufs.length}>Importar</button>
      </form>
    </Layout>
  )
}

