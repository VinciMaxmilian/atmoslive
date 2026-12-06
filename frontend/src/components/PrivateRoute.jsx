import { lazy } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { useAuth } from '../contexts/AuthContext'
import { flagDaRota, ligada, useFlags } from '../lib/flags'
import { moduloDaRota, rotaLiberada, usePlataforma } from '../lib/plataforma'

// Sob demanda, como as outras telas: o aviso puxa o Layout (header inteiro),
// que não deve entrar no bundle inicial junto com o login.
const Desabilitada = lazy(() => import('../pages/FuncionalidadeDesabilitada'))
const ForaDoPlano = lazy(() => import('../pages/ForaDoPlano'))

export default function PrivateRoute({ children, adminOnly = false }) {
  const { user, isAdmin } = useAuth()
  const { pathname } = useLocation()
  const flags = useFlags()
  const plat = usePlataforma()
  if (!user) return <Navigate to="/login" replace />
  if (adminOnly && !isAdmin) return <Navigate to="/painel" replace />
  // Atmos: rota de módulo (ou da IA) fora do plano explica em vez de abrir
  // uma tela que só receberia 402 do servidor. Enquanto carrega, abre.
  if (rotaLiberada(plat, pathname) === false) {
    return <ForaDoPlano modulo={moduloDaRota(pathname)} plat={plat} />
  }
  // FASE 96: rota de funcionalidade desligada explica em vez de abrir uma
  // tela que só receberia 404 do servidor.
  if (!ligada(flags, flagDaRota(pathname))) return <Desabilitada />
  return children
}
