import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import Layout from '../../components/Layout'
import { Aviso, Carregando, formatarDataHora, useAviso, useDados } from '../../components/atmos/ui'
import api from '../../api'
import { iaAtiva, integracaoAtiva, pode, rotulo, usePlataforma } from '../../lib/plataforma'

const FILTROS = [['', 'Todas'], ['escalada', 'Esperando'], ['aberta', 'Assistente'], ['resolvida', 'Resolvidas']]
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
  const itens = lista.dados?.itens || []
  return (
    <Layout>
      <div className="page-head">
        <h1 className="page-title">{rotulo(plat, 'conversa', true)}</h1>
        {r && (
          <div className="metricas-linha">
            <Metrica rotulo="Esperando" valor={r.escaladas} destaque={r.escaladas > 0} />
            <Metrica rotulo={iaAtiva(plat) ? 'Com o assistente' : 'Abertas'} valor={r.abertas} />
            <Metrica rotulo="Hoje" valor={r.hoje} />
            {r.avaliacao_media && <Metrica rotulo="Nota média" valor={r.avaliacao_media} />}
            {iaAtiva(plat) && <Metrica rotulo="Resolvidas pela IA (30 dias)" valor={`${r.taxa_resolucao_ia_30d}%`} />}
          </div>
        )}
      </div>
      {r?.canal === 'nenhum' && <div className="alert alert-warning">Nenhum canal configurado: as conversas só chegam depois de ligar WhatsApp, Instagram ou o chat do site.</div>}
      {!iaAtiva(plat) && plat && <p className="muted text-sm">Seu plano não inclui IA: toda conversa nova vai para a fila dos atendentes. O plano Premium liga o assistente automático.</p>}

      <div className="caixa-entrada">
        <section className="card caixa-lista" aria-label="Conversas">
          <div className="caixa-filtros">
            <div className="glass-tabs" role="tablist" aria-label="Filtrar conversas">
              {FILTROS.map(([v, n]) => (
                <button key={v} type="button" role="tab" aria-selected={status === v}
                        className={`glass-tab-btn${status === v ? ' tab-active' : ''}`} onClick={() => ir('status', v)}>{n}</button>
              ))}
            </div>
            <label className="caixa-minhas">
              <input type="checkbox" checked={minhas} onChange={() => ir('minhas', minhas ? '' : '1')} /> Só as minhas
            </label>
          </div>
          {lista.carregando && !lista.dados ? <Carregando /> : (
            <ul className="caixa-itens">
              {itens.length === 0 && <li className="caixa-vazia muted">Nenhuma conversa neste filtro.</li>}
              {itens.map(c => {
                const nome = c.pessoa_nome || c.nome_contato || c.contato
                const selecionada = String(c.id) === aberta
                return (
                  <li key={c.id}>
                    <button type="button" className={`conversa-item${selecionada ? ' selecionada' : ''}`}
                            aria-current={selecionada || undefined} onClick={() => ir('conversa', String(c.id))}>
                      <span className={`conversa-avatar canal-${c.canal}`} aria-hidden="true">{iniciais(nome)}</span>
                      <span className="conversa-corpo">
                        <span className="conversa-linha">
                          <strong className="conversa-nome">{nome}</strong>
                          <time className="conversa-hora">{formatarDataHora(c.atualizado_em)}</time>
                        </span>
                        <span className="conversa-previa">{c.ultima_mensagem || 'Sem mensagens'}</span>
                        <span className="conversa-linha">
                          <span className="conversa-canal">{CANAL[c.canal] || c.canal}</span>
                          <span className={`badge ${STATUS[c.status]?.[0]}`}>{STATUS[c.status]?.[1]}</span>
                        </span>
                      </span>
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </section>
        {aberta ? <Detalhe id={aberta} plat={plat} onMudou={() => { lista.recarregar(); resumo.recarregar() }} />
          : <div className="card caixa-vazio"><p className="muted">Escolha uma conversa na lista.</p></div>}
      </div>
    </Layout>
  )
}

function Metrica({ rotulo: nome, valor, destaque }) {
  return (
    <div className={`metrica${destaque ? ' destaque' : ''}`}>
      <span className="metrica-valor">{valor}</span>
      <span className="metrica-rotulo">{nome}</span>
    </div>
  )
}

function iniciais(nome = '') {
  const partes = String(nome).trim().split(/\s+/).filter(p => /[\p{L}]/u.test(p))
  if (partes.length === 0) return '#'
  return (partes[0][0] + (partes.length > 1 ? partes[partes.length - 1][0] : '')).toUpperCase()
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

  if (carregando && !c) return <div className="card caixa-chat"><Carregando /></div>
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
    <section className="card caixa-chat" aria-label="Conversa aberta">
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
      <div className="caixa-mensagens">
        {c.mensagens.map(m => (
          m.papel === 'sistema'
            ? <p key={m.id} className="muted text-sm text-center">{m.conteudo} · {formatarDataHora(m.criado_em)}</p>
            : (
              <div key={m.id} className={`chat-linha${m.papel === 'cliente' ? '' : ' chat-linha-usuario'}`}>
                <div className={`chat-bolha ${m.papel === 'cliente' ? 'chat-bolha-ia' : 'chat-bolha-usuario'}`} title={formatarDataHora(m.criado_em)}>
                  <small className="bolha-meta">{PAPEL[m.papel]} · {formatarDataHora(m.criado_em)}</small>
                  <span className="bolha-texto">{m.conteudo}</span>
                  {m.fontes?.length > 0 && <small className="bolha-meta">Fontes: {m.fontes.map(f => f.titulo).join('; ')}</small>}
                </div>
              </div>
            )
        ))}
        <div ref={fim} />
      </div>
      {c.pedidos.length > 0 && (
        <div className="caixa-faixa">
          <span className="caixa-faixa-titulo">Pedidos</span>
          <div className="chips">{c.pedidos.map(p => <span key={p.id} className="chip">{p.descricao} · {p.status}</span>)}</div>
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
    </section>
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
    <div className="caixa-faixa">
      <input className="input" placeholder="Ligar a uma pessoa do cadastro…" aria-label="Buscar pessoa" value={busca} onChange={e => setBusca(e.target.value)} />
      {opcoes.length > 0 && <div className="chips" style={{ marginTop: 6 }}>{opcoes.map(o => <button key={o.id} type="button" className="chip" onClick={() => vincular(o.id)}>{o.nome}</button>)}</div>}
    </div>
  )
}
