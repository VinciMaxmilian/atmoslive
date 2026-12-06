import { lazy, Suspense, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import api, { mensagemErro } from '../api'
import ConfirmModal from './ConfirmModal'
import SeletorDocumento from './SeletorDocumento'

// React Flow só para quem abre o grafo.
const GrafoRelacoes = lazy(() => import('./GrafoRelacoes'))

const ROTULO_STATUS = { VIG: 'vigente', SUB: 'substituído', OBS: 'obsoleto', CAN: 'cancelado' }

/**
 * Aba "Relações e ativos" do documento (FASES 50 e 51).
 *
 * Relações com outros documentos — inclusive a substituição do ciclo de vida,
 * que aparece aqui derivada — e os ativos (tags) a que o documento serve. As
 * regras (ciclo de dependência, substituição circular, permissões) estão no
 * servidor; a tela só mostra o motivo da recusa.
 */
export default function RelacoesDocumento({ documentoId, projetoId }) {
  const [relacoes, setRelacoes] = useState([])
  const [tipos, setTipos] = useState([])
  const [vinculos, setVinculos] = useState([])
  const [catalogo, setCatalogo] = useState({ papeis: [] })
  const [ativos, setAtivos] = useState([])
  const [nova, setNova] = useState({ tipo: 'referencia', destino_id: null, observacao: '' })
  const [vinculo, setVinculo] = useState({ ativo_id: '', papel: 'outro' })
  const [confirmarSub, setConfirmarSub] = useState(false)
  const [verGrafo, setVerGrafo] = useState(false)
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  function flash(tipo, texto) {
    setMsg({ tipo, texto })
    setTimeout(() => setMsg({ tipo: '', texto: '' }), 5000)
  }

  async function carregar() {
    try {
      const [r, v] = await Promise.all([
        api.get(`/engenharia/documentos/${documentoId}/relacoes`),
        api.get(`/engenharia/documentos/${documentoId}/ativos`),
      ])
      setRelacoes(r.data)
      setVinculos(v.data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao carregar as relações'))
    }
  }

  useEffect(() => {
    carregar()
    api.get('/engenharia/relacoes/tipos').then(r => setTipos(r.data)).catch(() => {})
    api.get('/engenharia/ativos/catalogo').then(r => setCatalogo(r.data)).catch(() => {})
    api.get('/engenharia/ativos', { params: projetoId ? { projeto_id: projetoId } : {} })
      .then(r => setAtivos(r.data)).catch(() => {})
  }, [documentoId])

  async function criarRelacao() {
    setConfirmarSub(false)
    try {
      await api.post(`/engenharia/documentos/${documentoId}/relacoes`, {
        destino_id: nova.destino_id, tipo: nova.tipo, observacao: nova.observacao || null,
      })
      setNova({ ...nova, destino_id: null, observacao: '' })
      await carregar()
      flash('success', 'Relação registrada.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao registrar a relação'))
    }
  }

  function enviar(e) {
    e.preventDefault()
    if (!nova.destino_id) { flash('error', 'Escolha o documento relacionado.'); return }
    // Substituir muda o status do outro documento: pede confirmação.
    if (nova.tipo === 'substitui') setConfirmarSub(true)
    else criarRelacao()
  }

  async function remover(rel) {
    try {
      await api.delete(`/engenharia/relacoes/${rel.id}`)
      await carregar()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao remover a relação'))
    }
  }

  async function vincular(e) {
    e.preventDefault()
    try {
      await api.post(`/engenharia/documentos/${documentoId}/ativos`, {
        ativo_id: Number(vinculo.ativo_id), papel: vinculo.papel,
      })
      setVinculo({ ...vinculo, ativo_id: '' })
      await carregar()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao vincular o ativo'))
    }
  }

  async function desvincular(v) {
    try {
      await api.delete(`/engenharia/vinculos-ativo/${v.id}`)
      await carregar()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao desvincular'))
    }
  }

  const tipoEscolhido = tipos.find(t => t.tipo === nova.tipo)

  return (
    <div>
      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <h3 className="section-title">Relações com outros documentos</h3>
        <button className="btn btn-secondary btn-sm" onClick={() => setVerGrafo(v => !v)}>
          {verGrafo ? 'Fechar grafo' : 'Ver grafo'}
        </button>
      </div>

      {verGrafo && (
        <Suspense fallback={<p className="muted">Carregando o grafo…</p>}>
          <GrafoRelacoes documentoId={documentoId} tipos={tipos} />
        </Suspense>
      )}

      <table className="table">
        <thead>
          <tr><th>Relação</th><th>Documento</th><th>Status</th><th>Observação</th><th></th></tr>
        </thead>
        <tbody>
          {relacoes.map(r => (
            <tr key={`${r.tipo}-${r.origem_id}-${r.destino_id}`}>
              <td><span className="kicker">{r.rotulo}</span></td>
              <td>
                <Link to={`/documentos/${r.documento.id}`}>{r.documento.codigo}</Link>
                {' — '}{r.documento.titulo}
                {r.documento.revisao && <span className="muted"> · Rev {r.documento.revisao}</span>}
              </td>
              <td>{ROTULO_STATUS[r.documento.status_documental] || 'vigente'}</td>
              <td className="muted">{r.observacao || '—'}</td>
              <td>
                {r.derivada
                  ? <span className="muted" style={{ fontSize: 12 }}>pelo ciclo de vida</span>
                  : (
                    <button className="btn btn-ghost btn-sm" onClick={() => remover(r)}
                            aria-label={`Remover relação com ${r.documento.codigo}`}>
                      Remover
                    </button>
                  )}
              </td>
            </tr>
          ))}
          {relacoes.length === 0 && (
            <tr><td colSpan={5} className="muted">Nenhuma relação registrada.</td></tr>
          )}
        </tbody>
      </table>

      <form onSubmit={enviar} className="card" style={{ marginTop: 12 }}>
        <p className="kicker">Nova relação</p>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          <span className="muted">Este documento</span>
          <select className="input" aria-label="Tipo de relação" value={nova.tipo}
                  onChange={e => setNova({ ...nova, tipo: e.target.value })}>
            {tipos.map(t => <option key={t.tipo} value={t.tipo}>{t.rotulo}</option>)}
          </select>
          <SeletorDocumento valor={nova.destino_id} excluir={[documentoId]}
                            onChange={id => setNova({ ...nova, destino_id: id })} />
          <input className="input" placeholder="Observação (opcional)" aria-label="Observação"
                 value={nova.observacao} onChange={e => setNova({ ...nova, observacao: e.target.value })} />
          <button className="btn btn-primary btn-sm" type="submit">Relacionar</button>
        </div>
        {tipoEscolhido?.derivada && (
          <p className="muted" style={{ fontSize: 12 }}>
            Substituir usa o ciclo de vida: o outro documento passa a "substituído" e este fica vigente.
          </p>
        )}
      </form>

      <h3 className="section-title" style={{ marginTop: 24 }}>Ativos (tags de equipamento)</h3>
      <table className="table">
        <thead><tr><th>Tag</th><th>Descrição</th><th>Papel do documento</th><th></th></tr></thead>
        <tbody>
          {vinculos.map(v => (
            <tr key={v.id}>
              <td><Link to={`/ativos?ativo=${v.ativo.id}`}><strong>{v.ativo.tag}</strong></Link></td>
              <td>{v.ativo.descricao || '—'}</td>
              <td>{v.papel_rotulo}</td>
              <td>
                <button className="btn btn-ghost btn-sm" onClick={() => desvincular(v)}
                        aria-label={`Desvincular ${v.ativo.tag}`}>
                  Desvincular
                </button>
              </td>
            </tr>
          ))}
          {vinculos.length === 0 && (
            <tr><td colSpan={4} className="muted">Documento sem ativo vinculado.</td></tr>
          )}
        </tbody>
      </table>
      <form onSubmit={vincular} style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 8 }}>
        <select className="input" required aria-label="Ativo" value={vinculo.ativo_id}
                onChange={e => setVinculo({ ...vinculo, ativo_id: e.target.value })}>
          <option value="">Ativo…</option>
          {ativos.map(a => <option key={a.id} value={a.id}>{a.tag}{a.descricao ? ` — ${a.descricao}` : ''}</option>)}
        </select>
        <select className="input" aria-label="Papel" value={vinculo.papel}
                onChange={e => setVinculo({ ...vinculo, papel: e.target.value })}>
          {catalogo.papeis.map(p => <option key={p.valor} value={p.valor}>{p.rotulo}</option>)}
        </select>
        <button className="btn btn-secondary btn-sm" type="submit">Vincular</button>
      </form>

      {confirmarSub && (
        <ConfirmModal
          title="Registrar substituição"
          message="O documento escolhido passará a 'substituído' por este, pelo ciclo de vida. Confirmar?"
          confirmLabel="Substituir" danger={false}
          onConfirm={criarRelacao} onCancel={() => setConfirmarSub(false)}
        />
      )}
    </div>
  )
}
