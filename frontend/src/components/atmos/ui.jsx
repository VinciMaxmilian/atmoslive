import { cloneElement, isValidElement, useCallback, useEffect, useId, useRef, useState } from 'react'
import api, { mensagemErro } from '../../api'

/* Peças pequenas e repetidas das telas do Atmos, no sistema visual do Thoth
   (classes .card, .form-group, .alert, .badge…). Nada de cor solta aqui. */

export function formatarData(valor) {
  if (!valor) return '—'
  const [a, m, d] = String(valor).slice(0, 10).split('-')
  return d ? `${d}/${m}/${a}` : String(valor)
}

export function formatarDataHora(valor) {
  if (!valor) return '—'
  const dt = new Date(String(valor).endsWith('Z') || String(valor).includes('+') ? valor : `${valor}Z`)
  return Number.isNaN(dt.getTime()) ? String(valor) : dt.toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' })
}

export function formatarMoeda(valor) {
  const n = Number(valor || 0)
  return n.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })
}

export function formatarCpf(cpf) {
  if (!cpf || cpf.length !== 11) return cpf || '—'
  return `${cpf.slice(0, 3)}.${cpf.slice(3, 6)}.${cpf.slice(6, 9)}-${cpf.slice(9)}`
}

export function formatarTelefone(t) {
  if (!t) return '—'
  const d = String(t).replace(/\D/g, '')
  if (d.length === 11) return `(${d.slice(0, 2)}) ${d.slice(2, 7)}-${d.slice(7)}`
  if (d.length === 10) return `(${d.slice(0, 2)}) ${d.slice(2, 6)}-${d.slice(6)}`
  return t
}

/** Mensagem temporária de sucesso/erro no topo da tela. */
export function useAviso() {
  const [aviso, setAviso] = useState(null)
  const timer = useRef(null)
  useEffect(() => () => clearTimeout(timer.current), [])
  const mostrar = useCallback((tipo, texto) => {
    setAviso({ tipo, texto })
    clearTimeout(timer.current)
    timer.current = setTimeout(() => setAviso(null), 5000)
  }, [])
  const ok = useCallback(texto => mostrar('success', texto), [mostrar])
  const erro = useCallback((err, padrao) => mostrar('error', typeof err === 'string' ? err : mensagemErro(err, padrao)), [mostrar])
  return { aviso, ok, erro }
}

export function Aviso({ aviso }) {
  if (!aviso) return null
  return (
    <div className={`alert alert-${aviso.tipo === 'error' ? 'error' : 'success'}`} role={aviso.tipo === 'error' ? 'alert' : 'status'}>
      {aviso.texto}
    </div>
  )
}

/** GET simples com estado de carregamento e recarga. */
export function useDados(url, params) {
  const [dados, setDados] = useState(null)
  const [erro, setErro] = useState('')
  const [carregando, setCarregando] = useState(true)
  const chave = JSON.stringify(params || {})
  const recarregar = useCallback(() => {
    if (!url) { setCarregando(false); return Promise.resolve() }
    setCarregando(true)
    setErro('')
    return api.get(url, { params: JSON.parse(chave) })
      .then(r => setDados(r.data))
      .catch(err => setErro(mensagemErro(err, 'Erro ao carregar')))
      .finally(() => setCarregando(false))
  }, [url, chave])
  useEffect(() => { recarregar() }, [recarregar])
  return { dados, setDados, erro, carregando, recarregar }
}

export function Campo({ rotulo, children, ajuda, largura }) {
  const id = useId()
  const filho = isValidElement(children) && !children.props.id ? cloneElement(children, { id }) : children
  return (
    <div className="form-group" style={largura ? { gridColumn: `span ${largura}` } : undefined}>
      <label className="form-label" htmlFor={isValidElement(filho) ? filho.props.id : undefined}>{rotulo}</label>
      {filho}
      {ajuda && <small className="muted">{ajuda}</small>}
    </div>
  )
}

export function Vazio({ children }) {
  return <div className="empty-state"><p className="muted">{children}</p></div>
}

export function Carregando() {
  return <p className="muted" aria-busy="true">Carregando…</p>
}

export function Indicador({ nome, valor, detalhe, to }) {
  const conteudo = (
    <>
      <div className="kicker">{nome}</div>
      <div style={{ fontFamily: 'var(--font-display)', fontSize: 30, fontWeight: 600, letterSpacing: '-0.02em', margin: '6px 0 2px' }}>
        {valor === null || valor === undefined ? '—' : valor}
      </div>
      {detalhe && <div className="muted" style={{ fontSize: 12 }}>{detalhe}</div>}
    </>
  )
  return (
    <div className="card" style={{ minWidth: 160, flex: '1 1 160px' }}>
      {to ? <a href={to} style={{ color: 'inherit', textDecoration: 'none' }}>{conteudo}</a> : conteudo}
    </div>
  )
}

const SITUACAO_DOC = {
  valido: ['badge-green', 'Válido'],
  vencendo: ['badge-orange', 'Vencendo'],
  vencido: ['badge-red', 'Vencido'],
  sem_validade: ['badge-gray', 'Sem validade'],
  substituido: ['badge-gray', 'Substituído'],
  em_analise: ['badge-blue', 'Em análise'],
  recusado: ['badge-red', 'Recusado'],
}

export function SituacaoDocumento({ situacao, dias }) {
  const [classe, texto] = SITUACAO_DOC[situacao] || ['badge-gray', situacao]
  let extra = ''
  if (situacao === 'vencendo' && dias !== null && dias !== undefined) extra = dias === 0 ? ' hoje' : ` em ${dias}d`
  if (situacao === 'vencido' && dias !== null && dias !== undefined) extra = ` há ${-dias}d`
  return <span className={`badge ${classe}`}>{texto}{extra}</span>
}

/** Atualiza um campo de um objeto de formulário: setForm(campo(f, 'nome', valor)). */
export function useFormulario(inicial) {
  const [form, setForm] = useState(inicial)
  const mudar = useCallback((campo, transformar) => e => {
    const alvo = e?.target
    let valor = alvo ? (alvo.type === 'checkbox' ? alvo.checked : alvo.value) : e
    if (transformar) valor = transformar(valor)
    setForm(f => ({ ...f, [campo]: valor }))
  }, [])
  return { form, setForm, mudar }
}

/** Remove campos vazios ('' vira null) antes de mandar ao servidor. */
export function limpar(obj) {
  const saida = {}
  for (const [k, v] of Object.entries(obj)) saida[k] = v === '' ? null : v
  return saida
}
