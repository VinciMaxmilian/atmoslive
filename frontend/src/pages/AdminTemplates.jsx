import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import api, { mensagemErro } from '../api'

const ROTULO_ESCOPO = {
  codificacao: 'codificação',
  distribuicao: 'distribuição',
  regras: 'regras de negócio',
  avanco: 'pesos de avanço',
  numeracao_grd: 'numeração de GRD',
  retencao: 'retenção',
}

function descreverResumo(r) {
  const partes = Object.entries(r.escopos || {}).map(([k, n]) => `${ROTULO_ESCOPO[k] || k} (${n})`)
  if (r.acl) partes.push(`ACL (${r.acl})`)
  if (r.handover) partes.push(`requisitos de handover (${r.handover})`)
  if (r.listas) partes.push(`LDs (${r.listas})`)
  if (r.fluxos?.length) partes.push(`fluxos: ${r.fluxos.join(', ')}`)
  return partes.join(' · ') || 'vazio'
}

function descreverAplicacao(r) {
  if (!r) return ''
  const partes = Object.entries(r.escopos || {}).map(([k, v]) =>
    `${ROTULO_ESCOPO[k] || k}: ${v === 'mantido' ? 'mantida a do projeto' : `${v} item(ns)`}`)
  ;(r.fluxos || []).forEach(f => partes.push(`fluxo ${f.nome}: ${f.situacao}`))
  if (r.acl) partes.push(`${r.acl} permissão(ões)`)
  if (r.handover) partes.push(`${r.handover} requisito(s) de handover`)
  if (r.listas) partes.push(`${r.listas} LD(s)`)
  if (r.taxonomia_criados?.length) partes.push(`itens de taxonomia criados: ${r.taxonomia_criados.join(', ')}`)
  return partes.join('; ')
}

const numeros = sel => Array.from(sel.selectedOptions).map(o => Number(o.value))

/**
 * Templates de projeto (FASE 81). Salva a configuração de um projeto-modelo
 * (codificação, matriz de distribuição, regras, ACL de grupos e perfis,
 * handover, LDs e, se escolhidos, os fluxos) e a aplica num projeto novo.
 * Aplicar de novo não duplica nada.
 */
export default function AdminTemplates() {
  const [templates, setTemplates] = useState([])
  const [projetos, setProjetos] = useState([])
  const [areas, setAreas] = useState([])
  const [fluxos, setFluxos] = useState([])
  const [novo, setNovo] = useState({ nome: '', descricao: '', projeto_id: '', fluxo_ids: [],
                                     incluir_acl: true, incluir_handover: true, incluir_listas: true })
  const [aplicando, setAplicando] = useState(null)
  const [destino, setDestino] = useState({ modo: 'novo', nome: '', codigo: '', area_id: '', projeto_id: '' })
  const [resultado, setResultado] = useState(null)
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  function flash(tipo, texto) { setMsg({ tipo, texto }) }

  async function carregar() {
    try {
      setTemplates((await api.get('/templates-projeto', { params: { incluir_inativos: true } })).data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao carregar os templates'))
    }
  }

  useEffect(() => {
    carregar()
    api.get('/hierarquia/projetos').then(r => setProjetos(r.data || [])).catch(() => {})
    api.get('/hierarquia/areas').then(r => setAreas(r.data || [])).catch(() => {})
    api.get('/workflow/fluxos').then(r => setFluxos(r.data || [])).catch(() => {})
  }, [])

  async function salvar(e) {
    e.preventDefault()
    try {
      await api.post('/templates-projeto', { ...novo, projeto_id: Number(novo.projeto_id),
                                              descricao: novo.descricao || null })
      flash('success', `Template "${novo.nome}" salvo.`)
      setNovo(n => ({ ...n, nome: '', descricao: '' }))
      await carregar()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao salvar o template'))
    }
  }

  async function alternar(t) {
    try {
      await api.put(`/templates-projeto/${t.id}`, { ativo: !t.ativo })
      await carregar()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao alterar o template'))
    }
  }

  async function atualizar(t) {
    try {
      await api.post(`/templates-projeto/${t.id}/atualizar`, {})
      flash('success', `"${t.nome}" atualizado a partir de ${t.origem_projeto}.`)
      await carregar()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao atualizar o template'))
    }
  }

  async function aplicar(e) {
    e.preventDefault()
    const corpo = destino.modo === 'novo'
      ? { nome: destino.nome, codigo: destino.codigo || null, area_id: Number(destino.area_id) }
      : { projeto_id: Number(destino.projeto_id) }
    try {
      const r = (await api.post(`/templates-projeto/${aplicando.id}/aplicar`, corpo)).data
      setResultado(r)
      flash('success', r.ja_aplicado
        ? `O template já tinha sido aplicado em ${r.projeto}. Nada foi duplicado.`
        : `Template aplicado em ${r.projeto}.`)
      setAplicando(null)
      await carregar()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao aplicar o template'))
    }
  }

  return (
    <Layout>
      <h1 className="page-title">Templates de projeto</h1>
      <p className="muted">
        Salve a configuração de um projeto-modelo e use-a para criar projetos
        novos já configurados. Taxonomias e fluxos são globais: o template
        garante os itens e fluxos que usa, sem duplicar os que já existem.
      </p>
      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}
      {resultado && !resultado.ja_aplicado && (
        <div className="card" aria-label="Resultado da aplicação" style={{ marginBottom: 12 }}>
          <strong>{resultado.projeto}</strong>
          <div className="muted" style={{ fontSize: 13 }}>{descreverAplicacao(resultado.resumo)}</div>
          {(resultado.resumo?.avisos || []).map(a => <div key={a} className="alert alert-warning">{a}</div>)}
        </div>
      )}

      <table className="table" aria-label="Templates">
        <thead><tr><th>Template</th><th>Origem</th><th>Conteúdo</th><th>Aplicações</th><th></th></tr></thead>
        <tbody>
          {templates.map(t => (
            <tr key={t.id} className={t.ativo ? '' : 'linha-inativa'}>
              <td><strong>{t.nome}</strong>{t.descricao && <div className="muted" style={{ fontSize: 13 }}>{t.descricao}</div>}</td>
              <td className="muted">{t.origem_projeto || '—'}</td>
              <td className="muted" style={{ fontSize: 13 }}>{descreverResumo(t.resumo)}</td>
              <td>{t.aplicacoes}</td>
              <td style={{ whiteSpace: 'nowrap' }}>
                {t.ativo && (
                  <button className="btn btn-primary btn-sm" aria-label={`Aplicar ${t.nome}`}
                          onClick={() => { setAplicando(t); setResultado(null) }}>
                    Aplicar
                  </button>
                )}
                {t.origem_projeto_id && (
                  <button className="btn btn-secondary btn-sm" onClick={() => atualizar(t)}>Atualizar</button>
                )}
                <button className="btn btn-secondary btn-sm" onClick={() => alternar(t)}>
                  {t.ativo ? 'Desativar' : 'Reativar'}
                </button>
              </td>
            </tr>
          ))}
          {templates.length === 0 && <tr><td colSpan={5} className="muted">Nenhum template.</td></tr>}
        </tbody>
      </table>

      {aplicando && (
        <form className="card" onSubmit={aplicar} aria-label="Aplicar template" style={{ marginTop: 16 }}>
          <h2 className="section-title">Aplicar "{aplicando.nome}"</h2>
          <div style={{ display: 'flex', gap: 16, marginBottom: 8 }}>
            <label style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
              <input type="radio" name="modo" checked={destino.modo === 'novo'}
                     onChange={() => setDestino(d => ({ ...d, modo: 'novo' }))} />
              Projeto novo
            </label>
            <label style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
              <input type="radio" name="modo" checked={destino.modo === 'existente'}
                     onChange={() => setDestino(d => ({ ...d, modo: 'existente' }))} />
              Projeto existente
            </label>
          </div>
          {destino.modo === 'novo' ? (
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <input placeholder="Nome do projeto" aria-label="Nome do projeto" required value={destino.nome}
                     onChange={e => setDestino(d => ({ ...d, nome: e.target.value }))} />
              <input placeholder="Código" aria-label="Código do projeto" value={destino.codigo}
                     onChange={e => setDestino(d => ({ ...d, codigo: e.target.value }))} />
              <select aria-label="Área" required value={destino.area_id}
                      onChange={e => setDestino(d => ({ ...d, area_id: e.target.value }))}>
                <option value="">Área…</option>
                {areas.map(a => <option key={a.id} value={a.id}>{a.nome}</option>)}
              </select>
            </div>
          ) : (
            <>
              <select aria-label="Projeto de destino" required value={destino.projeto_id}
                      onChange={e => setDestino(d => ({ ...d, projeto_id: e.target.value }))}>
                <option value="">Projeto…</option>
                {projetos.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
              </select>
              <p className="muted" style={{ fontSize: 13 }}>
                O que o projeto já tiver configurado é mantido; o template só preenche o que falta.
              </p>
            </>
          )}
          <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
            <button className="btn btn-primary">Aplicar</button>
            <button type="button" className="btn btn-secondary" onClick={() => setAplicando(null)}>Cancelar</button>
          </div>
        </form>
      )}

      <form className="card" onSubmit={salvar} aria-label="Novo template" style={{ marginTop: 20 }}>
        <h2 className="section-title">Salvar template a partir de um projeto</h2>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <input placeholder="Nome do template" aria-label="Nome do template" required value={novo.nome}
                 onChange={e => setNovo(n => ({ ...n, nome: e.target.value }))} />
          <select aria-label="Projeto-modelo" required value={novo.projeto_id}
                  onChange={e => setNovo(n => ({ ...n, projeto_id: e.target.value }))}>
            <option value="">Projeto-modelo…</option>
            {projetos.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
          </select>
        </div>
        <input className="form-control" placeholder="Descrição" aria-label="Descrição"
               style={{ marginTop: 8 }} value={novo.descricao}
               onChange={e => setNovo(n => ({ ...n, descricao: e.target.value }))} />
        <label className="form-label" style={{ display: 'block', marginTop: 8 }}>
          Fluxos que o template leva (opcional)
          <select multiple size={4} aria-label="Fluxos" value={novo.fluxo_ids.map(String)}
                  onChange={e => setNovo(n => ({ ...n, fluxo_ids: numeros(e.target) }))}>
            {fluxos.map(f => <option key={f.id} value={f.id}>{f.numero} — {f.nome}</option>)}
          </select>
        </label>
        <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', marginTop: 8 }}>
          {[['incluir_acl', 'Permissões de grupos e perfis'], ['incluir_handover', 'Requisitos de handover'],
            ['incluir_listas', 'Listas de documentos']].map(([k, rotulo]) => (
            <label key={k} style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
              <input type="checkbox" checked={novo[k]}
                     onChange={e => setNovo(n => ({ ...n, [k]: e.target.checked }))} />
              {rotulo}
            </label>
          ))}
        </div>
        <button className="btn btn-primary" style={{ marginTop: 10 }}>Salvar template</button>
      </form>
    </Layout>
  )
}
