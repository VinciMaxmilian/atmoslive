import { useEffect, useState } from 'react'
import api from '../api'
import { useAuth } from '../contexts/AuthContext'

/**
 * Estado da plataforma Atmos do lado da interface: organização, plano,
 * módulos ligados, IA, rótulos e as permissões de módulo do usuário.
 *
 * Mesma postura das flags: quem barra é o servidor (módulo fora do plano
 * responde 402). Aqui só se esconde o que não vai funcionar. Enquanto
 * `/plataforma` não respondeu, a navegação mostra só o núcleo.
 */

export const MODULOS = {
  pessoas: { nome: 'Pessoas', origem: 'Irenio' },
  documentos: { nome: 'Documentos', origem: 'Thoth' },
  atendimento: { nome: 'Atendimento', origem: 'Automa' },
  comercial: { nome: 'Comercial', origem: 'Atmos Live' },
}

/** Rotas (por prefixo) que pertencem a um módulo. Fonte única para menu e rota. */
export const MODULO_DA_ROTA = {
  '/pessoas': 'pessoas',
  '/meus-documentos': 'pessoas',
  '/atendimento': 'atendimento',
  '/comercial': 'comercial',
  '/documentos': 'documentos',
  '/busca': 'documentos',
  '/tarefas': 'documentos',
  '/processos': 'documentos',
  '/delegacoes': 'documentos',
  '/ld': 'documentos',
  '/planejamento': 'documentos',
  '/grds': 'documentos',
  '/ativos': 'documentos',
  '/databooks': 'documentos',
  '/handover': 'documentos',
  '/importacao': 'documentos',
  '/exportacoes': 'documentos',
  '/paineis': 'documentos',
  '/indicadores': 'documentos',
  '/relatorios': 'documentos',
  '/bi': 'documentos',
  '/assistente': 'documentos',
  '/integracao-mcp': 'documentos',
  '/portal': 'documentos',
  '/admin/hierarquia': 'documentos',
  '/admin/taxonomias': 'documentos',
  '/admin/formularios': 'documentos',
  '/admin/codificacao': 'documentos',
  '/admin/workflow': 'documentos',
  '/admin/sla': 'documentos',
  '/admin/processos': 'documentos',
  '/admin/distribuicao': 'documentos',
  '/admin/portal': 'documentos',
  '/admin/retencao': 'documentos',
  '/admin/lixeira': 'documentos',
  '/admin/ia': 'documentos',
  '/admin/migracao': 'documentos',
  '/admin/templates': 'documentos',
}

/** Rotas que exigem a IA (plano Premium), além do módulo. */
export const IA_DA_ROTA = [
  '/assistente', '/admin/ia', '/integracao-mcp',
  '/pessoas/assistente', '/atendimento/conhecimento',
]

function porPrefixo(caminho, prefixos) {
  let melhor = null
  let tamanho = -1
  for (const p of prefixos) {
    const casa = caminho === p || caminho.startsWith(`${p}/`)
    if (casa && p.length > tamanho) { melhor = p; tamanho = p.length }
  }
  return melhor
}

export function moduloDaRota(caminho) {
  const p = porPrefixo(caminho, Object.keys(MODULO_DA_ROTA))
  return p ? MODULO_DA_ROTA[p] : null
}

export function rotaExigeIA(caminho) {
  return porPrefixo(caminho, IA_DA_ROTA) !== null
}

export function moduloAtivo(plat, chave) {
  if (!chave) return true
  if (!plat || !Array.isArray(plat.modulos)) return false
  return plat.modulos.some(m => m.chave === chave && m.ativo)
}

export function iaAtiva(plat) {
  return Boolean(plat?.recursos?.ia)
}

/** Rota liberada pelo plano? `null` enquanto carrega (não decide). */
export function rotaLiberada(plat, caminho) {
  if (!plat) return null
  if (!moduloAtivo(plat, moduloDaRota(caminho))) return false
  if (rotaExigeIA(caminho) && !iaAtiva(plat)) return false
  return true
}

export function integracaoAtiva(plat, chave) {
  return Boolean(plat?.integracoes?.find(i => i.chave === chave)?.ativa)
}

/** O usuário tem o código de módulo (`pessoas:editar`)? Admin tem todos. */
export function pode(plat, codigo) {
  if (!plat) return false
  if (plat.usuario?.admin) return true
  const perms = plat.usuario?.permissoes || []
  const modulo = codigo.split(':')[0]
  return perms.includes(codigo) || perms.includes(`${modulo}:*`)
}

/** Nome que a organização dá ao conceito ('pessoa' → 'Colaborador'). */
export function rotulo(plat, chave, plural = false) {
  const r = plat?.rotulos?.[chave]
  const padrao = chave.charAt(0).toUpperCase() + chave.slice(1)
  if (!r) return plural ? `${padrao}s` : padrao
  return plural ? r.plural : r.singular
}

// Uma busca por usuário logado, compartilhada por toda a página.
let memoria = { usuario: undefined, valor: null, promessa: null }
const ouvintes = new Set()

function buscar(usuario) {
  if (memoria.usuario === usuario && (memoria.valor || memoria.promessa)) {
    return memoria.promessa || Promise.resolve(memoria.valor)
  }
  const promessa = Promise.resolve()
    .then(() => api.get('/plataforma'))
    // Resposta sem o formato esperado (backend antigo, teste) = "não sei":
    // nada é escondido nem barrado por causa dela.
    .then(r => (r && r.data && Array.isArray(r.data.modulos) ? r.data : null))
    .catch(() => null)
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

/** Relê o estado (depois de trocar plano, licença ou rótulos). */
export function invalidarPlataforma() {
  const usuario = memoria.usuario
  memoria = { usuario: undefined, valor: null, promessa: null }
  if (usuario !== undefined) buscar(usuario)
}

/** Estado da plataforma, ou `null` enquanto carrega. */
export function usePlataforma() {
  const { user } = useAuth() || {}
  const usuario = user ? (user.id ?? user.username ?? 'logado') : null
  const [plat, setPlat] = useState(() => (memoria.usuario === usuario ? memoria.valor : null))

  useEffect(() => {
    if (usuario === null) { setPlat(null); return undefined }
    let vivo = true
    const ouvir = valor => { if (vivo) setPlat(valor) }
    ouvintes.add(ouvir)
    buscar(usuario).then(ouvir)
    return () => { vivo = false; ouvintes.delete(ouvir) }
  }, [usuario])

  return plat
}
