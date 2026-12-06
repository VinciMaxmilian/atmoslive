import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import api from '../api'

// O sino faz polling porque não há WebSocket no Thoth ainda. 60s é o
// compromisso entre parecer vivo e não martelar a API — quando houver push
// (FASE 88/PWA), isto vira um listener.
const INTERVALO_MS = 60_000

function quando(iso) {
  if (!iso) return ''
  const agora = Date.now()
  const then = new Date(iso).getTime()
  const min = Math.round((agora - then) / 60000)
  if (min < 1) return 'agora'
  if (min < 60) return `há ${min} min`
  const horas = Math.round(min / 60)
  if (horas < 24) return `há ${horas} h`
  return new Date(iso).toLocaleDateString('pt-BR')
}

export default function SinoNotificacoes() {
  const navigate = useNavigate()
  const [aberto, setAberto] = useState(false)
  const [itens, setItens] = useState([])
  const [naoLidas, setNaoLidas] = useState(0)
  const caixaRef = useRef(null)

  const carregar = useCallback(async () => {
    try {
      const r = await api.get('/notificacoes', { params: { limit: 10 } })
      setItens(r.data.itens)
      setNaoLidas(r.data.nao_lidas)
    } catch {
      // Sessão expirada ou rede fora: o interceptor já trata: aqui só não
      // queremos que o polling derrube a tela.
    }
  }, [])

  useEffect(() => {
    carregar()
    const id = setInterval(carregar, INTERVALO_MS)
    return () => clearInterval(id)
  }, [carregar])

  // Fechar ao clicar fora.
  useEffect(() => {
    if (!aberto) return
    function aoClicar(e) {
      if (caixaRef.current && !caixaRef.current.contains(e.target)) setAberto(false)
    }
    document.addEventListener('mousedown', aoClicar)
    return () => document.removeEventListener('mousedown', aoClicar)
  }, [aberto])

  async function marcarTodas() {
    await api.post('/notificacoes/marcar-lidas')
    await carregar()
  }

  async function abrir(n) {
    setAberto(false)
    if (n.estado === 'nao_lida') {
      await api.post('/notificacoes/marcar-lidas', [n.id]).catch(() => {})
      carregar()
    }
    if (n.link) navigate(n.link)
  }

  return (
    <div className="sino-wrapper" ref={caixaRef}>
      <button
        className="sino-btn"
        onClick={() => setAberto(a => !a)}
        aria-label={`Notificações${naoLidas ? `, ${naoLidas} não lidas` : ''}`}
      >
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor"
             strokeWidth="1.25" aria-hidden="true">
          <path d="M6 9a6 6 0 1 1 12 0c0 6 2.5 7.5 2.5 7.5h-17S6 15 6 9z" />
          <path d="M10 19.5a2 2 0 0 0 4 0" />
        </svg>
        {naoLidas > 0 && (
          <span className="sino-badge">{naoLidas > 99 ? '99+' : naoLidas}</span>
        )}
      </button>

      {aberto && (
        <div className="sino-painel">
          <div className="sino-cabecalho">
            <strong>Notificações</strong>
            {naoLidas > 0 && (
              <button className="btn btn-link" onClick={marcarTodas}>
                Marcar todas como lidas
              </button>
            )}
          </div>

          <div className="sino-lista">
            {itens.length === 0 && (
              <p className="muted" style={{ padding: 16 }}>Nada por aqui.</p>
            )}
            {itens.map(n => (
              <button
                key={n.id}
                className={`sino-item${n.estado === 'nao_lida' ? ' nao-lida' : ''}`}
                onClick={() => abrir(n)}
              >
                <span className="sino-item-titulo">{n.titulo}</span>
                {n.mensagem && <span className="sino-item-msg">{n.mensagem}</span>}
                <span className="sino-item-quando">{quando(n.created_at)}</span>
              </button>
            ))}
          </div>

          <button className="sino-rodape" onClick={() => { setAberto(false); navigate('/notificacoes') }}>
            Ver todas
          </button>
        </div>
      )}
    </div>
  )
}
