import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import ConfirmModal from '../components/ConfirmModal'
import api, { mensagemErro } from '../api'
import { useAuth } from '../contexts/AuthContext'

const STATUS_BADGE = {
  rascunho: 'badge-gray',
  emitida: 'badge-blue',
  recebida: 'badge-green',
  cancelada: 'badge-red',
}

const STATUS = ['rascunho', 'emitida', 'recebida', 'cancelada']

function quando(iso) {
  return iso ? new Date(iso).toLocaleString('pt-BR') : '—'
}

export default function GRDs() {
  const [grds, setGrds] = useState([])
  const [projetos, setProjetos] = useState([])
  const [filtros, setFiltros] = useState({ projeto_id: '', status: '' })
  const [aberta, setAberta] = useState(null)
  const [criando, setCriando] = useState(false)
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  function flash(tipo, texto) {
    setMsg({ tipo, texto })
    setTimeout(() => setMsg({ tipo: '', texto: '' }), 6000)
  }

  useEffect(() => {
    api.get('/hierarquia/projetos').then(r => setProjetos(r.data)).catch(() => {})
  }, [])

  useEffect(() => { carregar() }, [filtros.projeto_id, filtros.status])

  async function carregar() {
    try {
      const params = {}
      if (filtros.projeto_id) params.projeto_id = filtros.projeto_id
      if (filtros.status) params.status = filtros.status
      const r = await api.get('/grds', { params })
      setGrds(r.data.itens)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao carregar as GRDs'))
    }
  }

  return (
    <Layout>
      <h1 className="page-title">GRDs / Transmittals</h1>
      <p className="muted">
        A GRD é a fotografia do que foi entregue: o item guarda a revisão e o
        checksum do arquivo que saiu, não o documento atual. Depois de emitida
        a lista está congelada — para corrigir, emite-se outra.
      </p>

      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      <div className="filtros" style={{ display: 'flex', gap: 10, flexWrap: 'wrap', margin: '12px 0' }}>
        <select
          className="input" value={filtros.projeto_id} aria-label="Projeto"
          onChange={e => setFiltros({ ...filtros, projeto_id: e.target.value })}
        >
          <option value="">Todos os projetos</option>
          {projetos.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
        </select>
        <select
          className="input" value={filtros.status} aria-label="Status"
          onChange={e => setFiltros({ ...filtros, status: e.target.value })}
        >
          <option value="">Todos os status</option>
          {STATUS.map(s => <option key={s} value={s}>{s}</option>)}
        </select>
        <button className="btn btn-primary" onClick={() => setCriando(true)}>
          Nova GRD
        </button>
      </div>

      {criando && (
        <NovaGRD
          projetos={projetos} flash={flash}
          onCancelar={() => setCriando(false)}
          onCriada={async id => { setCriando(false); await carregar(); setAberta(id) }}
        />
      )}

      <table className="table">
        <thead>
          <tr>
            <th>Número</th><th>Projeto</th><th>Destino</th>
            <th>Status</th><th>Emissão</th><th>Docs</th><th></th>
          </tr>
        </thead>
        <tbody>
          {grds.map(g => (
            <tr key={g.id}>
              <td><strong>{g.numero}</strong></td>
              <td>{g.projeto || '—'}</td>
              <td>{g.destino}</td>
              <td>
                <span className={`badge ${STATUS_BADGE[g.status] || 'badge-gray'}`}>
                  {g.status}
                </span>
              </td>
              <td>{g.data_emissao ? new Date(g.data_emissao + 'T00:00').toLocaleDateString('pt-BR') : '—'}</td>
              <td>{g.total_itens ?? '—'}</td>
              <td style={{ whiteSpace: 'nowrap' }}>
                <button className="btn btn-secondary btn-sm"
                        onClick={() => setAberta(aberta === g.id ? null : g.id)}>
                  {aberta === g.id ? 'Fechar' : 'Abrir'}
                </button>
              </td>
            </tr>
          ))}
          {grds.length === 0 && (
            <tr><td colSpan={7} className="muted">Nenhuma GRD para estes filtros.</td></tr>
          )}
        </tbody>
      </table>

      {aberta && <Detalhe grdId={aberta} flash={flash} aoMudar={carregar} />}
    </Layout>
  )
}

// ────────────────────────── nova ──────────────────────────

function NovaGRD({ projetos, flash, onCriada, onCancelar }) {
  const [form, setForm] = useState({
    projeto_id: '', destino: '', origem: '', motivo: '', prazo_resposta: '',
  })
  const [usuarios, setUsuarios] = useState([])
  const [destinatarios, setDestinatarios] = useState([])

  useEffect(() => {
    api.get('/usuarios').then(r => setUsuarios(r.data)).catch(() => {})
  }, [])

  async function criar(e) {
    e.preventDefault()
    try {
      const r = await api.post('/grds', {
        projeto_id: Number(form.projeto_id),
        destino: form.destino,
        origem: form.origem || null,
        motivo: form.motivo || null,
        prazo_resposta: form.prazo_resposta || null,
        destinatarios: destinatarios.map(Number),
      })
      flash('success', `GRD ${r.data.numero} criada em rascunho.`)
      await onCriada(r.data.id)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao criar a GRD'))
    }
  }

  return (
    <form className="card" onSubmit={criar} style={{ marginBottom: 20 }}>
      <h2 className="section-title">Nova GRD</h2>
      <p className="muted" style={{ fontSize: 13 }}>
        O número é gerado agora, na criação — a GRD precisa ser identificável
        enquanto está sendo montada.
      </p>
      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', margin: '10px 0' }}>
        <select
          className="input" required value={form.projeto_id} aria-label="Projeto da GRD"
          onChange={e => setForm({ ...form, projeto_id: e.target.value })}
        >
          <option value="">Projeto…</option>
          {projetos.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
        </select>
        <input
          className="input" required placeholder="Destino" aria-label="Destino"
          value={form.destino} onChange={e => setForm({ ...form, destino: e.target.value })}
        />
        <input
          className="input" placeholder="Origem (opcional)" aria-label="Origem"
          value={form.origem} onChange={e => setForm({ ...form, origem: e.target.value })}
        />
        <input
          className="input" type="date" aria-label="Prazo de resposta"
          value={form.prazo_resposta}
          onChange={e => setForm({ ...form, prazo_resposta: e.target.value })}
        />
        <select
          className="input" multiple value={destinatarios} aria-label="Destinatários"
          onChange={e => setDestinatarios(
            Array.from(e.target.selectedOptions, o => o.value)
          )}
          style={{ minWidth: 180, height: 80 }}
        >
          {usuarios.map(u => <option key={u.id} value={u.id}>{u.username}</option>)}
        </select>
      </div>
      <input
        className="input" placeholder="Motivo / assunto" aria-label="Motivo"
        value={form.motivo} onChange={e => setForm({ ...form, motivo: e.target.value })}
        style={{ width: '100%' }}
      />
      <div style={{ display: 'flex', gap: 10, marginTop: 10 }}>
        <button className="btn btn-primary" type="submit">Criar</button>
        <button className="btn btn-secondary" type="button" onClick={onCancelar}>
          Cancelar
        </button>
      </div>
    </form>
  )
}

// ────────────────────────── detalhe ──────────────────────────

function Detalhe({ grdId, flash, aoMudar }) {
  const { user } = useAuth()
  const [grd, setGrd] = useState(null)
  const [documentos, setDocumentos] = useState([])
  const [escolhido, setEscolhido] = useState('')
  const [confirmarEmissao, setConfirmarEmissao] = useState(false)
  const [cancelando, setCancelando] = useState(false)
  const [sugestoes, setSugestoes] = useState([])
  const [usuarios, setUsuarios] = useState([])
  const [novoDestinatario, setNovoDestinatario] = useState('')

  useEffect(() => { recarregar() }, [grdId])

  async function recarregar() {
    try {
      const r = await api.get(`/grds/${grdId}`)
      setGrd(r.data)
      const docs = await api.get('/documentos', {
        params: { projeto_id: r.data.projeto_id, limit: 200 },
      })
      setDocumentos(docs.data.itens)
      if (r.data.editavel) {
        // A matriz só interessa enquanto a GRD pode mudar. Falhar aqui (sem
        // `distribute`, por exemplo) não impede de ver a GRD.
        api.get(`/grds/${grdId}/distribuicao`)
          .then(s => setSugestoes(s.data)).catch(() => setSugestoes([]))
        api.get('/usuarios').then(u => setUsuarios(u.data)).catch(() => {})
      } else {
        setSugestoes([])
      }
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao abrir a GRD'))
    }
  }

  async function aplicarMatriz() {
    try {
      const { data } = await api.post(`/grds/${grdId}/distribuicao`)
      await recarregar()
      const partes = []
      if (data.adicionados.length) partes.push(`Incluídos: ${data.adicionados.join(', ')}.`)
      if (data.ignorados.length) {
        partes.push(`Sem acesso a algum documento, ficaram de fora: `
          + `${data.ignorados.map(i => i.usuario).join(', ')}.`)
      }
      flash(data.ignorados.length ? 'error' : 'success',
            partes.join(' ') || 'Todos os sugeridos já eram destinatários.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao aplicar a matriz de distribuição'))
    }
  }

  async function incluirDestinatario(e) {
    e.preventDefault()
    try {
      await api.post(`/grds/${grdId}/destinatarios`, { usuario_id: Number(novoDestinatario) })
      setNovoDestinatario('')
      await recarregar()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao incluir o destinatário'))
    }
  }

  async function removerDestinatario(d) {
    try {
      await api.delete(`/grds/${grdId}/destinatarios/${d.id}`)
      await recarregar()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao remover o destinatário'))
    }
  }

  async function incluir(e) {
    e.preventDefault()
    try {
      await api.post(`/grds/${grdId}/itens`, { documento_id: Number(escolhido) })
      setEscolhido('')
      await recarregar()
      flash('success', 'Documento incluído com a revisão atual congelada.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao incluir o documento'))
    }
  }

  async function remover(item) {
    try {
      await api.delete(`/grds/${grdId}/itens/${item.id}`)
      await recarregar()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao remover o item'))
    }
  }

  async function emitir() {
    setConfirmarEmissao(false)
    try {
      await api.post(`/grds/${grdId}/emitir`)
      await recarregar()
      await aoMudar()
      flash('success', 'GRD emitida. A lista de documentos está congelada.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao emitir'))
    }
  }

  async function cancelar(motivo) {
    setCancelando(false)
    try {
      await api.post(`/grds/${grdId}/cancelar`, null, { params: { motivo } })
      await recarregar()
      await aoMudar()
      flash('success', 'GRD cancelada. O registro do que foi enviado fica preservado.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao cancelar'))
    }
  }

  async function confirmar() {
    try {
      await api.post(`/grds/${grdId}/confirmar`)
      await recarregar()
      await aoMudar()
      flash('success', 'Recebimento confirmado.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao confirmar o recebimento'))
    }
  }

  async function baixarPdf() {
    try {
      const { data } = await api.get(`/grds/${grdId}/pdf`, { responseType: 'blob' })
      const url = URL.createObjectURL(data)
      const link = document.createElement('a')
      link.href = url
      link.download = `${grd.numero}.pdf`
      document.body.appendChild(link)
      link.click()
      link.remove()
      setTimeout(() => URL.revokeObjectURL(url), 0)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao gerar o PDF'))
    }
  }

  if (!grd) return <p className="muted">Carregando…</p>

  const jaNaGrd = new Set(grd.itens.map(i => i.documento_id))
  const jaDestinatario = new Set(grd.destinatarios.map(d => d.usuario_id))
  const pendentesDaMatriz = sugestoes.filter(s => !s.ja_destinatario && s.tem_acesso)
  // Só o próprio destinatário confirma — é a assinatura dele, não de
  // terceiro. Mostrar o botão a quem o servidor vai recusar seria enganoso.
  const souDestinatarioPendente = grd.destinatarios.some(
    d => d.usuario === user?.username && !d.confirmado,
  )

  return (
    <section className="card" style={{ marginTop: 20 }}>
      <h2 className="section-title">
        {grd.numero}{' '}
        <span className={`badge ${STATUS_BADGE[grd.status] || 'badge-gray'}`}>
          {grd.status}
        </span>
      </h2>
      <p className="muted">
        {grd.projeto} → {grd.destino}
        {grd.motivo && ` · ${grd.motivo}`}
      </p>

      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', margin: '12px 0' }}>
        {grd.editavel && (
          <button className="btn btn-primary" onClick={() => setConfirmarEmissao(true)}
                  disabled={grd.itens.length === 0}>
            Emitir
          </button>
        )}
        {grd.status === 'emitida' && (
          <button className="btn btn-secondary" onClick={() => setCancelando(true)}>
            Cancelar GRD
          </button>
        )}
        <button className="btn btn-secondary" onClick={baixarPdf}>Baixar PDF</button>
        {souDestinatarioPendente && grd.status === 'emitida' && (
          <button className="btn btn-primary" onClick={confirmar}>
            Confirmar recebimento
          </button>
        )}
      </div>

      {grd.editavel && (
        <form onSubmit={incluir} style={{ display: 'flex', gap: 10, margin: '10px 0' }}>
          <select
            className="input" required value={escolhido} aria-label="Documento a incluir"
            onChange={e => setEscolhido(e.target.value)} style={{ minWidth: 300 }}
          >
            <option value="">Documento…</option>
            {documentos.filter(d => !jaNaGrd.has(d.id)).map(d => (
              <option key={d.id} value={d.id}>{d.codigo} — {d.nome}</option>
            ))}
          </select>
          <button className="btn btn-secondary" type="submit">Incluir</button>
        </form>
      )}

      <h3>Documentos</h3>
      <table className="table">
        <thead>
          <tr><th>#</th><th>Código</th><th>Título</th><th>Rev</th><th>Checksum</th><th></th></tr>
        </thead>
        <tbody>
          {grd.itens.map((i, indice) => (
            <tr key={i.id}>
              <td>{indice + 1}</td>
              <td>{i.codigo}</td>
              <td>{i.titulo}</td>
              {/* A revisão é a que saiu, não a atual do documento. */}
              <td><strong>{i.revisao_rotulo}</strong></td>
              <td className="muted" style={{ fontFamily: 'monospace', fontSize: 11 }}>
                {i.checksum_sha256 ? i.checksum_sha256.slice(0, 12) + '…' : '—'}
              </td>
              <td>
                {grd.editavel && (
                  <button className="btn btn-danger btn-sm" onClick={() => remover(i)}>
                    Remover
                  </button>
                )}
              </td>
            </tr>
          ))}
          {grd.itens.length === 0 && (
            <tr><td colSpan={6} className="muted">
              Nenhum documento. Uma GRD não pode ser emitida vazia.
            </td></tr>
          )}
        </tbody>
      </table>

      <h3 style={{ marginTop: 20 }}>Destinatários</h3>

      {grd.editavel && sugestoes.length > 0 && (
        <div className="alert alert-info" aria-label="Sugestão da matriz">
          <strong>Matriz de distribuição sugere:</strong>{' '}
          {sugestoes.map((s, i) => (
            <span key={s.usuario_id}>
              {i > 0 && ', '}
              {s.usuario}
              {s.ja_destinatario && <span className="muted"> (já incluído)</span>}
              {!s.tem_acesso && (
                <span style={{ color: 'rgb(var(--c-perigo))' }}
                      title="Não lê algum documento desta GRD — dê o acesso antes de enviar">
                  {' '}(sem acesso)
                </span>
              )}
            </span>
          ))}
          {pendentesDaMatriz.length > 0 && (
            <button className="btn btn-primary btn-sm" style={{ marginLeft: 10 }}
                    onClick={aplicarMatriz}>
              Incluir sugeridos ({pendentesDaMatriz.length})
            </button>
          )}
        </div>
      )}

      {grd.editavel && (
        <form onSubmit={incluirDestinatario} style={{ display: 'flex', gap: 10, margin: '10px 0' }}>
          <select
            className="input" required value={novoDestinatario}
            aria-label="Destinatário a incluir" style={{ minWidth: 240 }}
            onChange={e => setNovoDestinatario(e.target.value)}
          >
            <option value="">Usuário…</option>
            {usuarios.filter(u => !jaDestinatario.has(u.id)).map(u => (
              <option key={u.id} value={u.id}>{u.username}</option>
            ))}
          </select>
          <button className="btn btn-secondary" type="submit">Incluir destinatário</button>
        </form>
      )}

      <table className="table">
        <thead>
          <tr><th>Usuário</th><th>Visualizou</th><th>Confirmou</th><th>IP</th><th></th></tr>
        </thead>
        <tbody>
          {grd.destinatarios.map(d => (
            <tr key={d.id}>
              <td>{d.usuario}</td>
              <td>{quando(d.visualizado_em)}</td>
              <td>
                {d.confirmado
                  ? <span className="badge badge-green">{quando(d.confirmado_em)}</span>
                  : <span className="muted">pendente</span>}
              </td>
              <td className="muted">{d.confirmado_ip || '—'}</td>
              <td>
                {grd.editavel && (
                  <button className="btn btn-danger btn-sm" onClick={() => removerDestinatario(d)}
                          aria-label={`Remover ${d.usuario}`}>
                    Remover
                  </button>
                )}
              </td>
            </tr>
          ))}
          {grd.destinatarios.length === 0 && (
            <tr><td colSpan={5} className="muted">Nenhum destinatário.</td></tr>
          )}
        </tbody>
      </table>

      {confirmarEmissao && (
        <ConfirmModal
          title="Emitir GRD"
          message={`Emitir ${grd.numero} com ${grd.itens.length} documento(s)? Depois de emitida a lista fica congelada — para corrigir, emite-se outra.`}
          confirmLabel="Confirmar emissão"
          danger={false}
          onConfirm={emitir}
          onCancel={() => setConfirmarEmissao(false)}
        />
      )}

      {cancelando && (
        <ConfirmModal
          title="Cancelar GRD"
          message={`Cancelar ${grd.numero}? O registro do que foi enviado é preservado — cancelar não apaga a evidência de uma entrega que já aconteceu.`}
          confirmLabel="Cancelar GRD"
          cancelLabel="Voltar"
          onConfirm={() => cancelar('Cancelada pela interface')}
          onCancel={() => setCancelando(false)}
        />
      )}
    </section>
  )
}
