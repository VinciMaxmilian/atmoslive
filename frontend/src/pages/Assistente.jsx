import { useEffect, useRef, useState } from 'react'
import Layout from '../components/Layout'
import GlassTabs from '../components/GlassTabs'
import RespostaIA from '../components/RespostaIA'
import api, { mensagemErro } from '../api'

const ABAS = [
  { key: 'chat', label: 'Perguntar' },
  { key: 'indicadores', label: 'Indicadores' },
]

const EXEMPLOS = {
  chat: [
    'Quais documentos citam P-101?',
    'Quantos documentos mecânicos estão atrasados?',
    'Quais documentos aguardam aprovação há mais de 7 dias?',
    'Quais fornecedores possuem comentários abertos?',
  ],
  indicadores: [
    'Mostre o atraso documental por disciplina.',
    'Como está o cumprimento de SLA?',
    'Qual o turnaround por projeto?',
  ],
}

/**
 * Assistente documental em formato de chat (FASES 74, 75 e 79).
 *
 * A IA responde só com o que o usuário pode ler: quem filtra é o servidor,
 * antes de o modelo ver qualquer coisa. Sem provedor configurado a tela diz
 * isso e não oferece o campo de pergunta. Cada modo (perguntas livres e
 * indicadores) tem a sua conversa.
 */
export default function Assistente() {
  const [status, setStatus] = useState(null)
  const [aba, setAba] = useState('chat')
  const [projetos, setProjetos] = useState([])
  const [projetoId, setProjetoId] = useState('')
  const [pergunta, setPergunta] = useState('')
  const [conversa, setConversa] = useState([])
  const [enviando, setEnviando] = useState(false)
  const [erro, setErro] = useState('')
  const fim = useRef(null)
  const campo = useRef(null)

  useEffect(() => {
    api.get('/ia/status').then(r => setStatus(r.data)).catch(() => setStatus({ disponivel: false }))
    api.get('/hierarquia/projetos').then(r => setProjetos(r.data)).catch(() => {})
  }, [])

  const visiveis = conversa.filter(t => t.aba === aba)

  // Rola para a última mensagem a cada pergunta e resposta.
  useEffect(() => {
    fim.current?.scrollIntoView?.({ block: 'end', behavior: 'smooth' })
  }, [visiveis.length, enviando])

  // O campo cresce com o texto até um teto, como nos apps de mensagem.
  useEffect(() => {
    const el = campo.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`
  }, [pergunta])

  async function perguntar(e, texto) {
    e?.preventDefault()
    const p = (texto ?? pergunta).trim()
    if (!p || enviando) return
    setEnviando(true)
    setErro('')
    setPergunta('')
    // A pergunta aparece na hora; a resposta entra quando chegar.
    const id = Date.now()
    setConversa(c => [...c, { id, pergunta: p, resposta: null, aba }])
    try {
      const projeto_id = projetoId ? Number(projetoId) : null
      let r
      if (aba === 'chat') {
        const historico = visiveis.slice(-3).filter(t => t.resposta).flatMap(t => [
          { papel: 'usuario', texto: t.pergunta },
          { papel: 'assistente', texto: t.resposta.resposta },
        ])
        r = await api.post('/ia/chat', { pergunta: p, projeto_id, historico })
      } else {
        r = await api.post('/ia/indicadores', { pergunta: p, projeto_id })
      }
      setConversa(c => c.map(t => (t.id === id ? { ...t, resposta: r.data } : t)))
    } catch (err) {
      setConversa(c => c.filter(t => t.id !== id))
      setPergunta(p)
      setErro(mensagemErro(err, 'Não foi possível responder'))
    } finally {
      setEnviando(false)
      campo.current?.focus()
    }
  }

  function novaConversa() {
    setConversa(c => c.filter(t => t.aba !== aba))
    setErro('')
    campo.current?.focus()
  }

  const disponivel = status?.disponivel
  const rotulo = aba === 'chat' ? 'Pergunta' : 'Pergunta sobre indicadores'

  return (
    <Layout>
      <div className="chat">
        <header className="chat-topo">
          <div>
            <h1 className="page-title chat-titulo">Assistente IA</h1>
            <p className="muted chat-sub">
              Respostas com fontes, só sobre o que você tem permissão para ler.
            </p>
          </div>
          <div className="chat-controles">
            <GlassTabs tabs={ABAS} active={aba} onChange={setAba} />
            <label className="sr-only" htmlFor="ia-projeto">Projeto</label>
            <select id="ia-projeto" className="input" value={projetoId}
                    onChange={e => setProjetoId(e.target.value)} title="Projeto">
              <option value="">Todos os projetos que posso ver</option>
              {projetos.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
            </select>
            <button type="button" className="btn btn-secondary btn-sm" onClick={novaConversa}
                    disabled={!visiveis.length || enviando}>
              Nova conversa
            </button>
          </div>
        </header>

        {status && !disponivel && (
          <div className="alert alert-info" role="status">
            IA indisponível nesta instalação. {status.motivo || ''}
          </div>
        )}
        {status?.extrativo && (
          <div className="alert alert-info" role="status">
            Modo extrativo: sem modelo de linguagem, as respostas mostram os trechos e números
            encontrados, sem redação livre.
          </div>
        )}

        <div className="chat-mensagens" aria-live="polite">
          {!visiveis.length && (
            <div className="chat-vazio">
              <div className="chat-avatar chat-avatar-grande" aria-hidden="true">IA</div>
              <h2>{aba === 'chat' ? 'Como posso ajudar?' : 'O que você quer saber dos indicadores?'}</h2>
              <p className="muted">
                {aba === 'chat'
                  ? 'Pergunte sobre o conteúdo dos documentos, prazos, revisões ou comentários.'
                  : 'Pergunte sobre atrasos, SLA, turnaround e avanço — por projeto ou disciplina.'}
              </p>
              {disponivel && (
                <div className="chat-sugestoes">
                  {EXEMPLOS[aba].map(ex => (
                    <button key={ex} type="button" className="chat-sugestao"
                            onClick={() => perguntar(null, ex)} disabled={enviando}>{ex}</button>
                  ))}
                </div>
              )}
            </div>
          )}

          {visiveis.map(t => (
            <div key={t.id} className="chat-par">
              <div className="chat-linha chat-linha-usuario">
                <div className="chat-bolha chat-bolha-usuario">{t.pergunta}</div>
              </div>
              <div className="chat-linha">
                <div className="chat-avatar" aria-hidden="true">IA</div>
                {t.resposta
                  ? <div className="chat-bolha chat-bolha-ia"><RespostaIA resposta={t.resposta} embutida /></div>
                  : (
                    <div className="chat-bolha chat-bolha-ia chat-digitando" aria-label="Respondendo">
                      <span /><span /><span />
                    </div>
                  )}
              </div>
            </div>
          ))}
          <div ref={fim} />
        </div>

        {erro && <div className="alert alert-error" role="alert">{erro}</div>}

        {disponivel && (
          <form onSubmit={perguntar} className="chat-compositor">
            <label className="sr-only" htmlFor="ia-pergunta">{rotulo}</label>
            <textarea id="ia-pergunta" ref={campo} rows={1} value={pergunta}
                      placeholder={aba === 'chat' ? 'Pergunte sobre os documentos…' : 'Pergunte sobre os indicadores…'}
                      maxLength={status?.limites?.pergunta_caracteres || 2000}
                      onChange={e => setPergunta(e.target.value)}
                      onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) perguntar(e) }} />
            <button className="chat-enviar" type="submit" aria-label="Perguntar"
                    disabled={enviando || !pergunta.trim()}>
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2"
                   strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M12 19V5M5 12l7-7 7 7" />
              </svg>
            </button>
          </form>
        )}
        {disponivel && (
          <p className="chat-dica muted">Enter envia · Shift+Enter quebra a linha</p>
        )}
      </div>
    </Layout>
  )
}
