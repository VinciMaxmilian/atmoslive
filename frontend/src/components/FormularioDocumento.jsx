import { useCallback, useEffect, useState } from 'react'
import api, { mensagemErro } from '../api'

/**
 * Formulário de dados do documento (FASES 46–48).
 *
 * A definição, os valores e a visibilidade vêm do servidor. A validação de
 * verdade também é do servidor: ao salvar, cada erro volta marcado no campo
 * certo, e as regras de negócio podem devolver avisos.
 */
export default function FormularioDocumento({ documentoId, podeEditar }) {
  const [form, setForm] = useState(null)
  const [editando, setEditando] = useState(false)
  const [valores, setValores] = useState({})
  const [erros, setErros] = useState({})
  const [avisos, setAvisos] = useState([])
  const [msg, setMsg] = useState('')
  const [opcoesRef, setOpcoesRef] = useState({ usuarios: [], grupos: [], taxonomias: {} })

  const carregar = useCallback(async () => {
    try {
      const r = await api.get(`/formularios/documentos/${documentoId}`)
      setForm(r.data)
      setValores(Object.fromEntries(r.data.campos.map(c => [c.id, c.valor ?? ''])))
    } catch (err) {
      setMsg(mensagemErro(err, 'Erro ao carregar o formulário'))
    }
  }, [documentoId])

  useEffect(() => { carregar() }, [carregar])

  useEffect(() => {
    if (!editando || !form) return
    const precisa = tipo => form.campos.some(c => c.tipo === tipo)
    const lista = url => api.get(url).then(r => r.data).catch(() => [])
    Promise.all([
      precisa('usuario') ? lista('/usuarios') : [],
      precisa('grupo') ? lista('/permissoes/grupos') : [],
      Promise.all([...new Set(form.campos.filter(c => c.tipo === 'taxonomia').map(c => c.taxonomia_slug))]
        .map(slug => lista(`/taxonomias/${slug}/itens`).then(itens => [slug, itens]))),
    ]).then(([usuarios, grupos, tax]) => setOpcoesRef({ usuarios, grupos, taxonomias: Object.fromEntries(tax) }))
  }, [editando, form])

  async function salvar() {
    setErros({})
    setAvisos([])
    try {
      const r = await api.put(`/documentos/${documentoId}/campos`, {
        valores: Object.entries(valores).map(([campo_id, valor]) => ({
          campo_id: Number(campo_id), valor: valor === '' ? null : valor,
        })),
      })
      setAvisos(r.data.avisos || [])
      setEditando(false)
      setMsg('Campos salvos.')
      carregar()
    } catch (err) {
      const detalhe = err?.response?.data?.detail
      if (detalhe && typeof detalhe === 'object' && detalhe.erros) {
        setErros(detalhe.erros)
        setMsg(detalhe.mensagem)
      } else {
        setMsg(mensagemErro(err, 'Erro ao salvar'))
      }
    }
  }

  if (!form) return <p className="muted">{msg || 'Carregando…'}</p>
  if (form.campos.length === 0) {
    return (
      <div className="empty-state">
        <strong>Nenhum campo configurado</strong>
        <p>Configure em Administração → Formulários.</p>
      </div>
    )
  }

  // Em leitura, campo invisível some; editando, aparece esmaecido com a
  // condição — quem preenche entende por que ele pode sumir.
  const campos = form.campos.filter(c => editando || c.visivel)
  const secoes = [...new Set(campos.map(c => c.secao || ''))]
  const erroDe = c => erros[`campo:${c.id}`]

  return (
    <div>
      {msg && <div className={`alert ${Object.keys(erros).length ? 'alert-error' : 'alert-info'}`}>{msg}</div>}
      {avisos.map((a, i) => <div key={i} className="alert alert-info" role="status">{a}</div>)}
      {Object.entries(erros).filter(([k]) => k.startsWith('regra:')).map(([k, v]) => (
        <div key={k} className="alert alert-error" role="alert">{v}</div>
      ))}

      {secoes.map(secao => (
        <fieldset key={secao} style={{ border: 0, padding: 0, marginBottom: 16 }}>
          {secao && <legend className="section-title" style={{ fontSize: 14 }}>{secao}</legend>}
          <div className="grid-2">
            {campos.filter(c => (c.secao || '') === secao).map(c => (
              <div key={c.id} className="form-group" style={c.visivel ? undefined : { opacity: 0.55 }}>
                <label className="form-label" htmlFor={`campo-${c.id}`}>
                  {c.nome}{c.obrigatorio && <span aria-hidden="true" style={{ color: 'rgb(var(--c-perigo))' }}> *</span>}
                </label>
                {editando
                  ? <Entrada campo={c} valor={valores[c.id] ?? ''} refs={opcoesRef}
                             onChange={v => setValores(p => ({ ...p, [c.id]: v }))} />
                  : <div className="form-control" style={{ background: 'transparent' }}>
                      {exibir(c) || <span className="muted">—</span>}
                    </div>}
                {c.ajuda && <small className="muted">{c.ajuda}</small>}
                {editando && !c.visivel && <small className="muted"> Aparece só quando a condição do campo é atendida.</small>}
                {erroDe(c) && <small role="alert" style={{ color: 'rgb(var(--c-perigo))', display: 'block' }}>{erroDe(c)}</small>}
              </div>
            ))}
          </div>
        </fieldset>
      ))}

      {podeEditar && (
        <div className="flex gap-2 mt-4">
          {editando
            ? <>
                <button className="btn btn-primary" onClick={salvar}>Salvar</button>
                <button className="btn btn-secondary" onClick={() => { setEditando(false); setErros({}); carregar() }}>
                  Cancelar
                </button>
              </>
            : <button className="btn btn-secondary" onClick={() => setEditando(true)}>Editar campos</button>}
        </div>
      )}
    </div>
  )
}

function exibir(c) {
  if (c.valor === null || c.valor === undefined || c.valor === '') return null
  if (c.tipo === 'checkbox') return c.valor === 'true' ? 'Sim' : 'Não'
  if (c.tipo === 'multiselect') {
    try { return JSON.parse(c.valor).join(', ') } catch { return c.valor }
  }
  if (c.tipo === 'moeda') return Number(c.valor).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })
  return String(c.valor)
}

function Entrada({ campo: c, valor, onChange, refs }) {
  const comum = { id: `campo-${c.id}`, className: 'form-control', 'aria-required': c.obrigatorio || undefined }
  switch (c.tipo) {
    case 'textarea':
      return <textarea {...comum} rows={3} value={valor} onChange={e => onChange(e.target.value)} />
    case 'number':
    case 'moeda':
      return <input {...comum} inputMode="decimal" value={valor} onChange={e => onChange(e.target.value)} />
    case 'date':
      return <input {...comum} type="date" value={valor} onChange={e => onChange(e.target.value)} />
    case 'datetime':
      return <input {...comum} type="datetime-local" value={valor?.slice(0, 16)} onChange={e => onChange(e.target.value)} />
    case 'checkbox':
      return <input id={comum.id} type="checkbox" checked={valor === 'true'}
                    onChange={e => onChange(e.target.checked ? 'true' : 'false')} />
    case 'select':
      return (
        <select {...comum} value={valor} onChange={e => onChange(e.target.value)}>
          <option value="">Selecione…</option>
          {(c.opcoes || []).map(o => <option key={o} value={o}>{o}</option>)}
        </select>
      )
    case 'multiselect': {
      let atuais = []
      try { atuais = valor ? JSON.parse(valor) : [] } catch { atuais = String(valor).split(';') }
      return (
        <select {...comum} multiple value={atuais}
                onChange={e => onChange(JSON.stringify([...e.target.selectedOptions].map(o => o.value)))}>
          {(c.opcoes || []).map(o => <option key={o} value={o}>{o}</option>)}
        </select>
      )
    }
    case 'usuario':
    case 'grupo':
    case 'taxonomia': {
      const itens = c.tipo === 'usuario' ? refs.usuarios.map(u => ({ id: u.id, nome: u.username }))
        : c.tipo === 'grupo' ? refs.grupos : (refs.taxonomias[c.taxonomia_slug] || [])
      return (
        <select {...comum} value={valor} onChange={e => onChange(e.target.value)}>
          <option value="">Selecione…</option>
          {itens.map(i => <option key={i.id} value={i.id}>{i.caminho || i.nome}</option>)}
        </select>
      )
    }
    case 'documento':
      return <input {...comum} type="number" min={1} placeholder="ID do documento relacionado"
                    value={valor} onChange={e => onChange(e.target.value)} />
    default:
      return <input {...comum} value={valor} onChange={e => onChange(e.target.value)} />
  }
}
