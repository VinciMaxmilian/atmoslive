import { useState } from 'react'
import Layout from '../../components/Layout'
import RespostaIA from '../../components/RespostaIA'
import api, { mensagemErro } from '../../api'
import { rotulo, usePlataforma } from '../../lib/plataforma'

const EXEMPLOS = ['Quantas pessoas ativas temos por vínculo?', 'Quais documentos vencem nos próximos 30 dias?',
  'Quem faz aniversário este mês?', 'Qual unidade tem mais pessoas?']

/** Perguntas sobre o cadastro (plano Premium). Sem CPF, RG ou contato no prompt. */
export default function AssistentePessoas() {
  const plat = usePlataforma()
  const [pergunta, setPergunta] = useState('')
  const [conversa, setConversa] = useState([])
  const [enviando, setEnviando] = useState(false)

  async function perguntar(texto) {
    const q = (texto ?? pergunta).trim()
    if (!q) return
    setPergunta('')
    setEnviando(true)
    const id = Date.now()
    setConversa(c => [...c, { id, pergunta: q }])
    try {
      const r = await api.post('/pessoas/ia/perguntar', { pergunta: q })
      setConversa(c => c.map(t => (t.id === id ? { ...t, resposta: { ...r.data, fontes: [] } } : t)))
    } catch (e) {
      setConversa(c => c.map(t => (t.id === id ? { ...t, erro: mensagemErro(e, 'A IA não respondeu') } : t)))
    } finally { setEnviando(false) }
  }

  return (
    <Layout>
      <div className="chat">
        <header className="chat-topo">
          <div><div className="chat-titulo">Assistente — {rotulo(plat, 'pessoa', true)}</div>
            <div className="chat-sub muted">Responde com os números do cadastro que você pode ver.</div></div>
        </header>
        <div className="chat-mensagens" aria-live="polite">
          {conversa.length === 0 && (
            <div className="chat-vazio">
              <div className="chat-avatar chat-avatar-grande" aria-hidden="true">IA</div>
              <div className="chat-sugestoes">
                {EXEMPLOS.map(ex => <button key={ex} type="button" className="chat-sugestao" onClick={() => perguntar(ex)}>{ex}</button>)}
              </div>
            </div>
          )}
          {conversa.map(t => (
            <div key={t.id} className="chat-par">
              <div className="chat-linha chat-linha-usuario"><div className="chat-bolha chat-bolha-usuario">{t.pergunta}</div></div>
              <div className="chat-linha">
                <div className="chat-avatar" aria-hidden="true">IA</div>
                {t.resposta ? <div className="chat-bolha chat-bolha-ia"><RespostaIA resposta={t.resposta} embutida /></div>
                  : t.erro ? <div className="chat-bolha chat-bolha-ia">{t.erro}</div>
                    : <div className="chat-bolha chat-bolha-ia chat-digitando" aria-label="Respondendo">…</div>}
              </div>
            </div>
          ))}
        </div>
        <form className="chat-compositor" onSubmit={e => { e.preventDefault(); perguntar() }}>
          <textarea className="input" rows={1} aria-label="Pergunta" placeholder="Pergunte sobre o cadastro…" value={pergunta}
                    onChange={e => setPergunta(e.target.value)}
                    onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); perguntar() } }} />
          <button className="chat-enviar" type="submit" aria-label="Perguntar" disabled={enviando || !pergunta.trim()}>↑</button>
        </form>
      </div>
    </Layout>
  )
}
