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

/**
 * Header fixo: marca, menus por grupo, busca, notificações, tema e conta.
 *
 * Menus abrem por clique (e por hover no desktop), fecham com Esc, clique
 * fora e troca de rota. Abaixo de 1024 px a navegação vira um menu
 * colapsável que lista todos os grupos.
 */
export default function Navbar() {
  const { user, logout, isAdmin } = useAuth()
  const { externo, portal } = usePortal()
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const [aberto, setAberto] = useState(null)      // id do menu aberto
  const [mobile, setMobile] = useState(false)
  const [rolado, setRolado] = useState(false)
  const raiz = useRef(null)
  // O hover abre o menu; o clique que vem logo depois (o mesmo gesto de quem
  // usa mouse) não pode fechá-lo de novo.
  const abertoPorHover = useRef(false)
  const fechamento = useRef(null)
  useEffect(() => () => clearTimeout(fechamento.current), [])

  // FASE 96: o que está desligado por feature flag some do menu.
  const flags = useFlags()
  // Atmos: o que está fora do plano (módulo ou IA) também some.
  const plat = usePlataforma()
  const grupos = navegacaoPara({ externo, isAdmin, plat })
    .map(g => ({ ...g, itens: filtrarPorFlags(g.itens, flags) }))
    .filter(g => g.itens.length > 0)
  const atalhos = filtrarPorFlags(atalhosPara({ externo, isAdmin, plat }), flags)
  const ativo = grupoDaRota(grupos, pathname)
  const itensConta = itensContaPara({ externo, isAdmin, plat })

  useEffect(() => { setAberto(null); setMobile(false) }, [pathname])

  useEffect(() => {
    const aoRolar = () => setRolado(window.scrollY > 12)
    window.addEventListener('scroll', aoRolar, { passive: true })
    return () => window.removeEventListener('scroll', aoRolar)
  }, [])

  useEffect(() => {
    if (!aberto && !mobile) return undefined
    const tecla = e => { if (e.key === 'Escape') { setAberto(null); setMobile(false) } }
    const clique = e => { if (raiz.current && !raiz.current.contains(e.target)) setAberto(null) }
    document.addEventListener('keydown', tecla)
    document.addEventListener('mousedown', clique)
    return () => {
      document.removeEventListener('keydown', tecla)
      document.removeEventListener('mousedown', clique)
    }
  }, [aberto, mobile])

  async function sair() {
    await logout()
    navigate('/login')
  }

  const classeItem = ({ isActive }) => `nav-menu-item${isActive ? ' active' : ''}`

  return (
    <header className={`app-header${rolado ? ' rolado' : ''}`} ref={raiz}>
      <div className="container app-header-inner">
        <Link to={externo ? '/portal' : '/painel'} className="wordmark" aria-label="Atmos Live — início">
          <span className="wordmark-marca" aria-hidden="true" />Atmos Live
        </Link>

        <nav className="nav-principal" aria-label="Navegação principal">
          {grupos.map(g => (
            <div key={g.id} className={`nav-grupo${ativo === g.id ? ' ativo' : ''}`}
                 onMouseEnter={() => {
                   clearTimeout(fechamento.current)
                   abertoPorHover.current = true
                   setAberto(g.id)
                 }}
                 onMouseLeave={() => {
                   abertoPorHover.current = false
                   // Pequena tolerância: um movimento torto a caminho do menu
                   // não pode fechá-lo. Voltar ao grupo cancela o fechamento.
                   clearTimeout(fechamento.current)
                   fechamento.current = setTimeout(
                     () => setAberto(a => (a === g.id ? null : a)), 180)
                 }}>
              <button type="button" className="nav-gatilho" aria-haspopup="true"
                      aria-expanded={aberto === g.id}
                      onClick={() => {
                        if (abertoPorHover.current) { abertoPorHover.current = false; setAberto(g.id); return }
                        setAberto(a => (a === g.id ? null : g.id))
                      }}>
                {g.rotulo} <span className="nav-seta" aria-hidden="true">▾</span>
              </button>
              {aberto === g.id && (
                <div className="nav-menu" role="menu" aria-label={g.rotulo}>
                  {g.itens.map(i => (
                    <NavLink key={i.para} to={i.para} end={i.fim} role="menuitem" className={classeItem}>
                      {i.rotulo}
                      {i.desc && <small>{i.desc}</small>}
                    </NavLink>
                  ))}
                </div>
              )}
            </div>
          ))}
          {atalhos.map(a => (
            <div key={a.para} className="nav-grupo">
              <NavLink to={a.para} className="nav-link">{a.rotulo}</NavLink>
            </div>
          ))}
        </nav>

        <div className="header-ferramentas">
          <BuscaGlobal />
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
          <div className="nav-grupo usuario-menu">
            <button type="button" className="nav-gatilho" aria-haspopup="true"
                    aria-expanded={aberto === 'conta'} aria-label="Conta"
                    onClick={() => setAberto(a => (a === 'conta' ? null : 'conta'))}>
              <span className="usuario-nome">{user?.username}</span>
              <svg className="usuario-icone" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                   strokeWidth="1.25" aria-hidden="true">
                <circle cx="12" cy="8" r="4" /><path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6" />
              </svg>
              <span className="nav-seta" aria-hidden="true">▾</span>
            </button>
            {aberto === 'conta' && (
              <div className="nav-menu" role="menu" aria-label="Conta">
                <div className="nav-menu-item" style={{ cursor: 'default' }}>
                  <strong>{user?.username}</strong>
                  <small>{externo ? portal?.organizacao?.nome || 'externo'
                    : [plat?.organizacao?.nome, plat?.plano && `plano ${plat.plano.nome}`].filter(Boolean).join(' · ') || user?.role}</small>
                </div>
                {itensConta.map(i => (
                  <NavLink key={i.para} to={i.para} role="menuitem" className={classeItem}>{i.rotulo}</NavLink>
                ))}
                {import.meta.env.VITE_DEMO === 'true' && (
                  <button type="button" role="menuitem" className="nav-menu-item btn-link"
                          style={{ width: '100%', textAlign: 'left', textDecoration: 'none' }}
                          onClick={async () => { (await import('../demo/servidor')).restaurarDemo(); window.location.assign('/painel') }}>
                    Restaurar dados de exemplo
                  </button>
                )}
                <button type="button" role="menuitem" className="nav-menu-item btn-link"
                        style={{ width: '100%', textAlign: 'left', textDecoration: 'none' }} onClick={sair}>
                  Sair
                </button>
              </div>
            )}
          </div>
          <button type="button" className="icone-btn menu-mobile-btn" aria-expanded={mobile}
                  aria-controls="menu-mobile" aria-label={mobile ? 'Fechar menu' : 'Abrir menu'}
                  onClick={() => setMobile(m => !m)}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.25" aria-hidden="true">
              {mobile ? <path d="M6 6l12 12M18 6L6 18" /> : <path d="M4 7h16M4 12h16M4 17h16" />}
            </svg>
          </button>
        </div>
      </div>

      {mobile && (
        <div id="menu-mobile" className="menu-mobile">
          <BuscaGlobal />
          {atalhos.length > 0 && (
            <div className="menu-mobile-grupo">
              {atalhos.map(a => (
                <NavLink key={a.para} to={a.para} className={classeItem}>{a.rotulo}</NavLink>
              ))}
            </div>
          )}
          {grupos.map(g => (
            <div key={g.id} className="menu-mobile-grupo">
              <span className="kicker">{g.rotulo}</span>
              {g.itens.map(i => (
                <NavLink key={i.para} to={i.para} end={i.fim} className={classeItem}>{i.rotulo}</NavLink>
              ))}
            </div>
          ))}
          <div className="menu-mobile-grupo">
            <span className="kicker">Conta</span>
            <a className="nav-menu-item" href={DOCS_URL} target="_blank" rel="noopener noreferrer">
              Documentação
            </a>
            {itensConta.map(i => <NavLink key={i.para} to={i.para} className={classeItem}>{i.rotulo}</NavLink>)}
            <button type="button" className="nav-menu-item btn-link" onClick={sair}
                    style={{ textDecoration: 'none' }}>Sair</button>
          </div>
        </div>
      )}
    </header>
  )
}
