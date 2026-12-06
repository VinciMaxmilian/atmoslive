import { createContext, useContext, useEffect, useState } from 'react'
import api from '../api'
import { useAuth } from './AuthContext'

const Ctx = createContext(null)

/**
 * Quem é o usuário do ponto de vista do portal externo.
 *
 * `/portal/me` responde para todo mundo — interno vem com `externo: false` —
 * então a interface tem um caminho só em vez de adivinhar qual chamar.
 *
 * Enquanto carrega, `externo` é `false`. O menu reduzido aparece só depois da
 * resposta: assumir "externo" por precaução esconderia itens do usuário
 * interno a cada carregamento de página, e o confinamento de verdade está no
 * servidor — esconder menu é conveniência, não segurança.
 */
export function PortalProvider({ children }) {
  const { user } = useAuth()
  const [portal, setPortal] = useState(null)
  const [carregando, setCarregando] = useState(false)

  useEffect(() => {
    if (!user) { setPortal(null); return }
    let ativo = true
    setCarregando(true)
    api.get('/portal/me')
      .then(r => { if (ativo) setPortal(r.data) })
      .catch(() => { if (ativo) setPortal(null) })
      .finally(() => { if (ativo) setCarregando(false) })
    return () => { ativo = false }
  }, [user])

  const externo = portal?.externo === true

  return (
    <Ctx.Provider value={{ portal, externo, carregando }}>
      {children}
    </Ctx.Provider>
  )
}

export function usePortal() {
  return useContext(Ctx) || { portal: null, externo: false, carregando: false }
}
