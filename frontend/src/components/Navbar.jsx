import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../contexts/AuthContext'
import { usePortal } from '../contexts/PortalContext'
import { atalhosPara, grupoDaRota, itensContaPara, navegacaoPara } from '../data/navegacao'
import { filtrarPorFlags, useFlags } from '../lib/flags'
import { usePlataforma } from '../lib/plataforma'
import BuscaGlobal from './BuscaGlobal'
import SinoNotificacoes from './SinoNotificacoes'
import ThemeToggle from './ThemeToggle'

// Gerado por `npm run docs:app` (docs-site) em frontend/public/docs.
const DOCS_URL = '/docs/index.html'

/* Ícones dos grupos (traço fino, no estilo dos símbolos do macOS). */
const ICONES = {
  pessoas: <><circle cx="9" cy="8" r="3.5" /><path d="M2.5 20c.8-3.6 3.4-5.5 6.5-5.5s5.7 1.9 6.5 5.5" /><path d="M16 4.6a3.5 3.5 0 0 1 0 6.8M18 14.8c1.8.7 3 2.4 3.5 5.2" /></>,
  trabalho: <><rect x="4" y="4" width="16" height="16" rx="3" /><path d="M8.5 12.2l2.4 2.4 4.6-5" /></>,
  documentos: <><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" /><path d="M14 3v5h5M9 13h6M9 17h4" /></>,
  atendimento: <><path d="M20 12a8 8 0 0 1-11.6 7.1L4 20l1-4.1A8 8 0 1 1 20 12z" /></>,
  comercial: <><path d="M12 21s-6.5-5.6-6.5-11a6.5 6.5 0 0 1 13 0c0 5.4-6.5 11-6.5 11z" /><circle cx="12" cy="10" r="2.4" /></>,
  admin: <><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z" /></>,
  assistente: <><path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z" /><path d="M18.5 15.5l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8z" /></>,
}
function Icone({ nome }) {
  return (
    <svg className="sidebar-icone" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"
         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {ICONES[nome] || <circle cx="12" cy="12" r="7" />}
    </svg>
  )
}

const CHAVE_RECOLHIDA = 'atmos.sidebar.recolhida'
function lerRecolhida() {
  try { return window.localStorage.getItem(CHAVE_RECOLHIDA) === '1' } catch { return false }
}

/**
 * Navegação: sidebar à esquerda (marca, atalhos e grupos que abrem e fecham)
 * e uma barra superior só com ferramentas (busca, documentação, notificações,
 * tema e conta).
 *
 * Um grupo aberto por vez (sanfona): o da rota atual abre sozinho e o
 * usuário pode abrir outro para espiar sem a lista crescer sem fim. Abaixo de 1024 px a sidebar vira uma gaveta, aberta pelo
 * botão de menu e fechada com Esc, clique fora ou troca de rota.
 *
 * No desktop a sidebar pode ser recolhida para uma faixa só de ícones (a
 * escolha fica salva no navegador); clicar num grupo recolhido expande.
 */
export default function Navbar() {
  const { user, logout, isAdmin } = useAuth()
  const { externo, portal } = usePortal()
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const [contaAberta, setContaAberta] = useState(false)
  const [gaveta, setGaveta] = useState(false)
  const conta = useRef(null)

  // FASE 96: o que está desligado por feature flag some do menu.
  const flags = useFlags()
  // Atmos Live: o que está fora do plano (módulo ou IA) também some.
  const plat = usePlataforma()
  const grupos = navegacaoPara({ externo, isAdmin, plat })
    .map(g => ({ ...g, itens: filtrarPorFlags(g.itens, flags) }))
    .filter(g => g.itens.length > 0)
  const atalhos = filtrarPorFlags(atalhosPara({ externo, isAdmin, plat }), flags)
  const ativo = grupoDaRota(grupos, pathname)
  const itensConta = itensContaPara({ externo, isAdmin, plat })

  useEffect(() => { setContaAberta(false); setGaveta(false) }, [pathname])
  const [recolhida, setRecolhida] = useState(lerRecolhida)
  const [aberto, setAberto] = useState(ativo)
  useEffect(() => { setAberto(ativo) }, [ativo])
  useEffect(() => {
    document.documentElement.classList.toggle('sidebar-recolhida', recolhida)
    try { window.localStorage.setItem(CHAVE_RECOLHIDA, recolhida ? '1' : '0') } catch { /* modo privativo */ }
    return () => document.documentElement.classList.remove('sidebar-recolhida')
  }, [recolhida])

  useEffect(() => {
    if (!contaAberta && !gaveta) return undefined
    const tecla = e => { if (e.key === 'Escape') { setContaAberta(false); setGaveta(false) } }
    const clique = e => { if (conta.current && !conta.current.contains(e.target)) setContaAberta(false) }
    document.addEventListener('keydown', tecla)
    document.addEventListener('mousedown', clique)
    return () => {
      document.removeEventListener('keydown', tecla)
      document.removeEventListener('mousedown', clique)
    }
  }, [contaAberta, gaveta])

  async function sair() {
    await logout()
    navigate('/login')
  }
  const alternarGrupo = id => {
    if (recolhida) { setRecolhida(false); setAberto(id); return }
    setAberto(a => (a === id ? null : id))
  }
  const classeItem = ({ isActive }) => `sidebar-item${isActive ? ' active' : ''}`
  const contexto = externo ? portal?.organizacao?.nome || 'Portal externo'
    : plat?.organizacao?.nome
  const demo = import.meta.env.VITE_DEMO === 'true'

  return (
    <>
      <aside id="sidebar" className={`sidebar${gaveta ? ' aberta' : ''}${recolhida ? ' recolhida' : ''}`} aria-label="Menu lateral">
        <div className="sidebar-topo">
          <Link to={externo ? '/portal' : '/painel'} className="wordmark" aria-label="Atmos Live — início">
            <span className="wordmark-marca" aria-hidden="true" /><span className="sidebar-texto">Atmos Live</span>
          </Link>
          <button type="button" className="sidebar-recolher" onClick={() => setRecolhida(r => !r)}
                  aria-label={recolhida ? 'Expandir menu lateral' : 'Recolher menu lateral'}
                  title={recolhida ? 'Expandir menu lateral' : 'Recolher menu lateral'} aria-pressed={recolhida}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round"
                 strokeLinejoin="round" aria-hidden="true">
              <rect x="3.5" y="4.5" width="17" height="15" rx="3" /><path d="M9.5 4.5v15" />
              {recolhida ? <path d="M13.5 10l2 2-2 2" /> : <path d="M16 10l-2 2 2 2" />}
            </svg>
          </button>
        </div>

        <nav className="sidebar-nav" aria-label="Navegação principal">
          {atalhos.length > 0 && (
            <div className="sidebar-atalhos">
              {atalhos.map(a => (
                <NavLink key={a.para} to={a.para} className={classeItem} title={recolhida ? a.rotulo : undefined}>
                  <Icone nome="assistente" /><span className="sidebar-texto">{a.rotulo}</span>
                </NavLink>
              ))}
            </div>
          )}
          {grupos.map(g => {
            const expandido = aberto === g.id
            return (
              <section key={g.id} className={`sidebar-grupo${ativo === g.id ? ' ativo' : ''}`}>
                <button type="button" className="sidebar-gatilho" aria-expanded={expandido && !recolhida}
                        aria-controls={`grupo-${g.id}`} onClick={() => alternarGrupo(g.id)}
                        title={recolhida ? g.rotulo : undefined}>
                  <Icone nome={g.id} />
                  <span className="sidebar-gatilho-rotulo">{g.rotulo}</span>
                  <span className="sidebar-seta" aria-hidden="true" />
                </button>
                {expandido && !recolhida && (
                  <div id={`grupo-${g.id}`} className="sidebar-itens">
                    {g.itens.map(i => (
                      <NavLink key={i.para} to={i.para} end={i.fim} className={classeItem}
                               title={i.desc || undefined}>
                        {i.rotulo}
                      </NavLink>
                    ))}
                  </div>
                )}
              </section>
            )
          })}
        </nav>

        {contexto && !recolhida && (
          <div className="sidebar-rodape">
            <span className="sidebar-org">{contexto}</span>
            {!externo && plat?.plano && <span className="sidebar-plano">Plano {plat.plano.nome}</span>}
          </div>
        )}
      </aside>
      {gaveta && <div className="sidebar-veu" aria-hidden="true" onClick={() => setGaveta(false)} />}

      <header className="app-header">
        <button type="button" className="icone-btn menu-mobile-btn" aria-expanded={gaveta}
                aria-controls="sidebar" aria-label={gaveta ? 'Fechar menu' : 'Abrir menu'}
                onClick={() => setGaveta(m => !m)}>
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
            {gaveta ? <path d="M6 6l12 12M18 6L6 18" /> : <path d="M4 7h16M4 12h16M4 17h16" />}
          </svg>
        </button>
        <BuscaGlobal />
        <div className="header-ferramentas">
          {/* Documentação (P7): site estático em /docs/, fora do React Router. */}
          <a className="icone-btn" href={DOCS_URL} target="_blank" rel="noopener noreferrer"
             aria-label="Documentação" title="Documentação">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5"
                 strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5z" />
              <path d="M4 20.5A2.5 2.5 0 0 0 6.5 23H20v-5" />
            </svg>
          </a>
          <SinoNotificacoes />
          <ThemeToggle />
          <div className="usuario-menu" ref={conta}>
            <button type="button" className="usuario-btn" aria-haspopup="true"
                    aria-expanded={contaAberta} aria-label="Conta"
                    onClick={() => setContaAberta(a => !a)}>
              <span className="usuario-avatar" aria-hidden="true">
                {(user?.username || '?').slice(0, 1).toUpperCase()}
              </span>
              <span className="usuario-nome">{user?.username}</span>
            </button>
            {contaAberta && (
              <div className="nav-menu" role="menu" aria-label="Conta">
                <div className="nav-menu-cabecalho">
                  <strong>{user?.username}</strong>
                  <small>{externo ? portal?.organizacao?.nome || 'externo'
                    : [plat?.organizacao?.nome, plat?.plano && `plano ${plat.plano.nome}`].filter(Boolean).join(' · ') || user?.role}</small>
                </div>
                {itensConta.map(i => (
                  <NavLink key={i.para} to={i.para} role="menuitem"
                           className={({ isActive }) => `nav-menu-item${isActive ? ' active' : ''}`}>{i.rotulo}</NavLink>
                ))}
                {demo && (
                  <button type="button" role="menuitem" className="nav-menu-item"
                          onClick={async () => { (await import('../demo/servidor')).restaurarDemo(); window.location.assign('/painel') }}>
                    Restaurar dados de exemplo
                  </button>
                )}
                <button type="button" role="menuitem" className="nav-menu-item" onClick={sair}>Sair</button>
              </div>
            )}
          </div>
        </div>
      </header>
    </>
  )
}
