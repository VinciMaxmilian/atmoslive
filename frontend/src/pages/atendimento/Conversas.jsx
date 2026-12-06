import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import Layout from '../../components/Layout'
import { Aviso, Carregando, formatarDataHora, useAviso, useDados } from '../../components/atmos/ui'
import api from '../../api'
import { iaAtiva, integracaoAtiva, pode, rotulo, usePlataforma } from '../../lib/plataforma'

const FILTROS = [['', 'Todas'], ['escalada', 'Esperando atendente'], ['aberta', 'Com o assistente'], ['resolvida', 'Resolvidas']]
const STATUS = { aberta: ['badge-blue', 'com o assistente'], escalada: ['badge-orange', 'esperando atendente'], resolvida: ['badge-green', 'resolvida'] }
const CANAL = { whatsapp: 'WhatsApp', instagram: 'Instagram', web: 'Site', interno: 'Teste' }
const PAPEL = { cliente: 'Cliente', assistente: 'Assistente', atendente: 'Atendente', sistema: 'Sistema' }

/** Caixa de entrada do atendimento: lista à esquerda, conversa à direita. */
export default function Conversas() {
  const plat = usePlataforma()
  const [params, setParams] = useSearchParams()
  const status = params.get('status') ?? ''
  const minhas = params.get('minhas') === '1'
  const aberta = params.get('conversa')
  const lista = useDados('/atendimento/conversas', { status: status || undefined, minhas: minhas || undefined, limit: 100 })
  const resumo = useDados('/atendimento/resumo')

  // Atualização simples por polling: o painel não tem WebSocket (como o sino).
  useEffect(() => {
    const t = setInterval(() => { lista.recarregar(); resumo.recarregar() }, 20000)
    return () => clearInterval(t)
  }, [lista.recarregar, resumo.recarregar]) // eslint-disable-line react-hooks/exhaustive-deps

  function ir(chave, valor) {
    const p = new URLSearchParams(params)
    if (valor === '' || valor === null) p.delete(chave); else p.set(chave, valor)
    setParams(p)
  }
  const r = resumo.dados
  return (
    <Layout>
      <div className="flex justify-between items-center flex-wrap gap-2">
        <h1 className="page-title">{rotulo(plat, 'conversa', true)}</h1>
        {r && <div className="chips">
          <span className="chip">Esperando: {r.escaladas}</span>
          <span className="chip">{iaAtiva(plat) ? 'Com o assistente' : 'Abertas'}: {r.abertas}</span>
          <span className="chip">Hoje: {r.hoje}</span>
          {r.avaliacao_media && <span className="chip">Nota média: {r.avaliacao_media}</span>}
          {iaAtiva(plat) && <span className="chip">Resolvidas pela IA (30d): {r.taxa_resolucao_ia_30d}%</span>}
          {r.canal === 'nenhum' && <span className="chip">⚠ nenhum canal configurado</span>}
        </div>}
      </div>
      {!iaAtiva(plat) && plat && <p className="muted text-sm">Seu plano não inclui IA: toda conversa nova vai para a fila dos atendentes. O plano Premium liga o assistente automático.</p>}

      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(260px, 340px) 1fr', gap: 16, alignItems: 'start' }}>
        <div className="card" style={{ padding: 12 }}>
          <div className="flex gap-1 flex-wrap" style={{ marginBottom: 8 }}>
            {FILTROS.map(([v, n]) => (
              <button key={v} type="button" className={`chip${status === v ? ' chip-ativo' : ''}`} onClick={() => ir('status', v)}>{n}</button>
            ))}
            <button type="button" className={`chip${minhas ? ' chip-ativo' : ''}`} onClick={() => ir('minhas', minhas ? '' : '1')}>Minhas</button>
          </div>
          {lista.carregando && !lista.dados ? <Carregando /> : (
            <ul className="lista-simples" style={{ maxHeight: '70vh', overflow: 'auto' }}>
              {lista.dados?.itens.length === 0 && <li className="muted">Nenhuma conversa.</li>}
              {lista.dados?.itens.map(c => (
                <li key={c.id}>
                  <button type="button" className={`nav-menu-item${String(c.id) === aberta ? ' active' : ''}`}
                          style={{ width: '100%', textAlign: 'left' }} onClick={() => ir('conversa', String(c.id))}>
                    <strong>{c.pessoa_nome || c.nome_contato || c.contato}</strong>
                    <small>{CANAL[c.canal] || c.canal} · {formatarDataHora(c.atualizado_em)}</small>
                    <small className="muted">{c.ultima_mensagem}</small>
                    <span className={`badge ${STATUS[c.status]?.[0]}`}>{STATUS[c.status]?.[1]}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        {aberta ? <Detalhe id={aberta} plat={plat} onMudou={() => { lista.recarregar(); resumo.recarregar() }} />
          : <div className="card"><p className="muted">Escolha uma conversa.</p></div>}
      </div>
    </Layout>
  )
}

function Detalhe({ id, plat, onMudou }) {
  const { dados: c, recarregar, carregando } = useDados(`/atendimento/conversas/${id}`)
  const equipes = useDados('/atendimento/equipes').dados || []
  const [texto, setTexto] = useState('')
  const [enviando, setEnviando] = useState(false)
  const { aviso, erro } = useAviso()
  const fim = useRef(null)
  const responder = pode(plat, 'atendimento:responder')

  useEffect(() => { fim.current?.scrollIntoView({ block: 'end' }) }, [c?.mensagens?.length])
  useEffect(() => {
    const t = setInterval(recarregar, 10000)
    return () => clearInterval(t)
  }, [recarregar])

  if (carregando && !c) return <div className="card"><Carregando /></div>
  if (!c) return null

  async function acao(fn) {
    try { await fn(); await recarregar(); onMudou() } catch (e) { erro(e) }
  }
  async function enviar(e) {
    e.preventDefault()
    if (!texto.trim()) return
    setEnviando(true)
    await acao(() => api.post(`/atendimento/conversas/${id}/responder`, { texto }))
    setTexto('')
    setEnviando(false)
  }

  return (
    <div className="chat card" style={{ padding: 0 }}>
      <header className="chat-topo">
        <div>
          <div className="chat-titulo">
            {c.pessoa_id ? <Link to={`/pessoas/${c.pessoa_id}`}>{c.pessoa_nome}</Link> : (c.nome_contato || c.contato)}
          </div>
          <div className="chat-sub muted">{CANAL[c.canal] || c.canal} · {c.contato} · <span className={`badge ${STATUS[c.status]?.[0]}`}>{STATUS[c.status]?.[1]}</span>
            {c.motivo_escalada && <span className="muted"> · {c.motivo_escalada.replaceAll('_', ' ')}</span>}
            {c.avaliacao && <span> · nota {c.avaliacao}</span>}</div>
        </div>
        {responder && (
          <div className="chat-controles flex gap-1 flex-wrap">
            <select className="input" aria-label="Equipe" value={c.equipe_id || ''}
                    onChange={e => acao(() => api.put(`/atendimento/conversas/${id}/atribuir`, { equipe_id: e.target.value ? Number(e.target.value) : null, atendente_id: c.atendente_id }))}>
              <option value="">{rotulo(plat, 'equipe')}: nenhuma</option>
              {equipes.map(eq => <option key={eq.id} value={eq.id}>{eq.nome}</option>)}
            </select>
            {c.status !== 'resolvida' && <button className="btn btn-secondary btn-sm" type="button" onClick={() => acao(() => api.post(`/atendimento/conversas/${id}/resolver`))}>Resolver</button>}
            {c.status === 'aberta' && <button className="btn btn-secondary btn-sm" type="button" onClick={() => acao(() => api.post(`/atendimento/conversas/${id}/escalar`))}>Assumir</button>}
            {c.status !== 'aberta' && iaAtiva(plat) && <button className="btn btn-ghost btn-sm" type="button" onClick={() => acao(() => api.post(`/atendimento/conversas/${id}/devolver-ia`))}>Devolver ao assistente</button>}
            {c.status === 'resolvida' && !iaAtiva(plat) && <button className="btn btn-ghost btn-sm" type="button" onClick={() => acao(() => api.post(`/atendimento/conversas/${id}/escalar`))}>Reabrir</button>}
          </div>
        )}
      </header>
      <Aviso aviso={aviso} />
      <div className="chat-mensagens" style={{ maxHeight: '55vh', overflow: 'auto' }}>
        {c.mensagens.map(m => (
          m.papel === 'sistema'
            ? <p key={m.id} className="muted text-sm text-center">{m.conteudo} · {formatarDataHora(m.criado_em)}</p>
            : (
              <div key={m.id} className={`chat-linha${m.papel === 'cliente' ? '' : ' chat-linha-usuario'}`}>
                <div className={`chat-bolha ${m.papel === 'cliente' ? 'chat-bolha-ia' : 'chat-bolha-usuario'}`} title={formatarDataHora(m.criado_em)}>
                  <small style={{ display: 'block', opacity: 0.75 }}>{PAPEL[m.papel]} · {formatarDataHora(m.criado_em)}</small>
                  <span style={{ whiteSpace: 'pre-wrap' }}>{m.conteudo}</span>
                  {m.fontes?.length > 0 && <small style={{ display: 'block', opacity: 0.75 }}>Fontes: {m.fontes.map(f => f.titulo).join('; ')}</small>}
                </div>
              </div>
            )
        ))}
        <div ref={fim} />
      </div>
      {c.pedidos.length > 0 && (
        <div style={{ padding: '8px 16px' }}>
          <span className="kicker">Pedidos</span>
          <div className="chips">{c.pedidos.map(p => <span key={p.id} className="chip">{p.tipo}: {p.descricao} ({p.status})</span>)}</div>
        </div>
      )}
      {integracaoAtiva(plat, 'atendimento_pessoas') && !c.pessoa_id && responder && <VincularPessoa id={id} onFeito={() => acao(async () => {})} erro={erro} />}
      {responder && c.status !== 'resolvida' && (
        <form className="chat-compositor" onSubmit={enviar}>
          <textarea className="input" rows={2} aria-label="Resposta" placeholder="Responder ao cliente…" value={texto} onChange={e => setTexto(e.target.value)}
                    onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); enviar(e) } }} />
          <button className="chat-enviar" type="submit" aria-label="Enviar" disabled={enviando || !texto.trim()}>↑</button>
        </form>
      )}
    </div>
  )
}

function VincularPessoa({ id, onFeito, erro }) {
  const [busca, setBusca] = useState('')
  const [opcoes, setOpcoes] = useState([])
  useEffect(() => {
    if (busca.trim().length < 2) return undefined
    const t = setTimeout(() => api.get('/pessoas', { params: { busca, limit: 8, situacao: '' } }).then(r => setOpcoes(r.data.itens)).catch(() => {}), 300)
    return () => clearTimeout(t)
  }, [busca])
  async function vincular(pid) {
    try { await api.put(`/atendimento/conversas/${id}/pessoa`, { pessoa_id: pid }); onFeito() } catch (e) { erro(e) }
  }
  return (
    <div style={{ padding: '8px 16px' }}>
      <input className="input" placeholder="Ligar a uma pessoa do cadastro…" aria-label="Buscar pessoa" value={busca} onChange={e => setBusca(e.target.value)} />
      {opcoes.length > 0 && <div className="chips" style={{ marginTop: 6 }}>{opcoes.map(o => <button key={o.id} type="button" className="chip" onClick={() => vincular(o.id)}>{o.nome}</button>)}</div>}
    </div>
  )
}
