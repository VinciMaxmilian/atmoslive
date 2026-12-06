import { useEffect, useState } from 'react'
import api from '../api'
import { useAuth } from '../contexts/AuthContext'

/**
 * Feature flags (FASE 96) do lado da interface.
 *
 * O servidor é quem barra (rota desligada responde 404). Aqui só se esconde o
 * que não vai funcionar: menu, atalho, rota e aba. Por isso a regra de
 * segurança é a inversa da usual — na dúvida, MOSTRA: enquanto `/flags` não
 * respondeu, ou se falhou (backend antigo, rede), tudo conta como ligado, e o
 * pior caso é a tela abrir e receber o 404 do servidor.
 */

/** Rotas (por prefixo) que dependem de uma flag. Fonte única para menu e rota. */
export const FLAG_DA_ROTA = {
  '/assistente': 'ia',
  '/admin/ia': 'ia',
  '/portal': 'portal',
  '/admin/portal': 'portal',
}

export function flagDaRota(caminho) {
  let melhor = null
  let tamanho = -1
  for (const [prefixo, flag] of Object.entries(FLAG_DA_ROTA)) {
    const casa = caminho === prefixo || caminho.startsWith(`${prefixo}/`)
    if (casa && prefixo.length > tamanho) {
      melhor = flag
      tamanho = prefixo.length
    }
  }
  return melhor
}

/** `false` só quando o servidor disse explicitamente que está desligada. */
export function ligada(flags, chave) {
  return !chave || !flags || flags[chave] !== false
}

/** Filtra itens de navegação ({ para }) pelas flags. */
export function filtrarPorFlags(itens, flags) {
  return itens.filter(i => ligada(flags, flagDaRota(i.para)))
}

// Uma busca por usuário logado, compartilhada por todos os componentes da
// página (header, rota, abas) — sem isso cada um pediria /flags de novo.
let memoria = { usuario: undefined, valor: null, promessa: null }
const ouvintes = new Set()

function buscar(usuario) {
  if (memoria.usuario === usuario && (memoria.valor || memoria.promessa)) {
    return memoria.promessa || Promise.resolve(memoria.valor)
  }
  const promessa = Promise.resolve()
    .then(() => api.get('/flags'))
    .then(r => (r && r.data && typeof r.data === 'object' && !Array.isArray(r.data) ? r.data : {}))
    .catch(() => ({}))
    .then(valor => {
      if (memoria.usuario === usuario) {
        memoria = { usuario, valor, promessa: null }
        ouvintes.forEach(f => f(valor))
      }
      return valor
    })
  memoria = { usuario, valor: null, promessa }
  return promessa
}

/** Esquece o que foi lido — a tela de flags chama depois de salvar. */
export function invalidarFlags() {
  const usuario = memoria.usuario
  memoria = { usuario: undefined, valor: null, promessa: null }
  if (usuario !== undefined) buscar(usuario)
}

/** Mapa {chave: ligada} do usuário atual, ou `null` enquanto carrega. */
export function useFlags() {
  const { user } = useAuth() || {}
  const usuario = user ? (user.id ?? user.username ?? 'logado') : null
  const [flags, setFlags] = useState(() => (memoria.usuario === usuario ? memoria.valor : null))

  useEffect(() => {
    if (usuario === null) { setFlags(null); return undefined }
    let vivo = true
    const ouvir = valor => { if (vivo) setFlags(valor) }
    ouvintes.add(ouvir)
    buscar(usuario).then(ouvir)
    return () => { vivo = false; ouvintes.delete(ouvir) }
  }, [usuario])

  return flags
}
