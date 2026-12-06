import { useCallback, useEffect, useState } from 'react'
import api, { mensagemErro } from '../api'
import { useAuth } from '../contexts/AuthContext'

const STATUS_BADGE = {
  aberto: 'badge-orange',
  respondido: 'badge-blue',
  aceito: 'badge-green',
  rejeitado: 'badge-red',
  encerrado: 'badge-gray',
}

const STATUS = ['aberto', 'respondido', 'aceito', 'rejeitado', 'encerrado']

function quando(iso) {
  return iso ? new Date(iso).toLocaleString('pt-BR') : ''
}

/** Destaca @menções no texto sem usar dangerouslySetInnerHTML. */
function comMencoes(texto) {
  return texto.split(/(@[A-Za-z0-9._-]{3,100})/g).map((parte, i) =>
    parte.startsWith('@')
      ? <strong key={i} className="mencao">{parte}</strong>
      : <span key={i}>{parte}</span>
  )
}

export default function Comentarios({ documentoId, revisoes = [] }) {
  const { user } = useAuth()
  const [comentarios, setComentarios] = useState([])
  const [carregando, setCarregando] = useState(true)
  const [erro, setErro] = useState('')
  const [apenasPendentes, setApenasPendentes] = useState(false)
  const [apenasTecnicos, setApenasTecnicos] = useState(false)
  const [revisaoFiltro, setRevisaoFiltro] = useState('')

  const [texto, setTexto] = useState('')
  const [tecnico, setTecnico] = useState(false)
  const [campos, setCampos] = useState({ codigo: '', pagina: '', item: '' })
  const [respondendo, setRespondendo] = useState(null)
  const [enviando, setEnviando] = useState(false)

  const carregar = useCallback(async () => {
    setCarregando(true)
    try {
      const params = {}
      if (apenasPendentes) params.apenas_pendentes = true
      if (apenasTecnicos) params.apenas_tecnicos = true
      if (revisaoFiltro) params.revisao_id = revisaoFiltro
      const r = await api.get(`/documentos/${documentoId}/comentarios`, { params })
      setComentarios(r.data)
      setErro('')
    } catch (err) {
      setErro(mensagemErro(err, 'Erro ao carregar comentários'))
    } finally {
      setCarregando(false)
    }
  }, [documentoId, apenasPendentes, apenasTecnicos, revisaoFiltro])

  useEffect(() => { carregar() }, [carregar])

  async function enviar(e) {
    e.preventDefault()
    setEnviando(true)
    try {
      const corpo = { texto }
      if (respondendo) corpo.parent_id = respondendo
      if (tecnico) {
        if (campos.codigo) corpo.codigo = campos.codigo
        if (campos.pagina) corpo.pagina = Number(campos.pagina)
        if (campos.item) corpo.item = campos.item
      }
      await api.post(`/documentos/${documentoId}/comentarios`, corpo)
      setTexto(''); setRespondendo(null); setCampos({ codigo: '', pagina: '', item: '' })
      await carregar()
    } catch (err) {
      setErro(mensagemErro(err, 'Erro ao comentar'))
    } finally {
      setEnviando(false)
    }
  }

  async function mudarStatus(id, status) {
    try {
      await api.put(`/comentarios/${id}`, { status })
      await carregar()
    } catch (err) {
      setErro(mensagemErro(err, 'Erro ao alterar o status'))
    }
  }

  async function resolver(id) {
    try {
      await api.put(`/comentarios/${id}`, { resolvido: true })
      await carregar()
    } catch (err) {
      setErro(mensagemErro(err, 'Erro ao resolver'))
    }
  }

  async function remover(id) {
    try {
      await api.delete(`/comentarios/${id}`)
      await carregar()
    } catch (err) {
      setErro(mensagemErro(err, 'Erro ao remover'))
    }
  }

  function Balao({ c, resposta = false }) {
    const meu = c.usuario?.id === user?.id
    return (
      <div className={`comentario${resposta ? ' comentario-resposta' : ''}${c.excluido ? ' comentario-removido' : ''}`}>
        <div className="comentario-topo">
          <strong>{c.usuario?.username || '—'}</strong>
          <span className="muted">{quando(c.created_at)}</span>
          {c.editado_em && <span className="muted">(editado)</span>}
          {c.revisao_rotulo && (
            <span className="badge badge-gray">Rev {c.revisao_rotulo}</span>
          )}
          {!resposta && (
            <span className={`badge ${STATUS_BADGE[c.status] || 'badge-gray'}`}>
              {c.status}
            </span>
          )}
          {c.tecnico && <span className="badge badge-blue">técnico</span>}
        </div>

        {c.tecnico && (
          <div className="comentario-tecnico muted">
            {c.codigo && <span>Código: <code>{c.codigo}</code></span>}
            {c.pagina && <span>Página: {c.pagina}</span>}
            {c.item && <span>Item: {c.item}</span>}
          </div>
        )}

        <p className="comentario-texto">{comMencoes(c.texto)}</p>

        {!c.excluido && (
          <div className="comentario-acoes">
            {!resposta && (
              <button className="btn btn-link"
                      onClick={() => setRespondendo(respondendo === c.id ? null : c.id)}>
                {respondendo === c.id ? 'Cancelar' : 'Responder'}
              </button>
            )}
            {!resposta && !c.resolvido && (
              <>
                <select value={c.status} onChange={e => mudarStatus(c.id, e.target.value)}>
                  {STATUS.map(s => <option key={s} value={s}>{s}</option>)}
                </select>
                <button className="btn btn-link" onClick={() => resolver(c.id)}>
                  Resolver
                </button>
              </>
            )}
            {meu && (
              <button className="btn btn-link btn-danger-link"
                      onClick={() => remover(c.id)}>
                Remover
              </button>
            )}
          </div>
        )}

        {c.resolvido && c.resolvido_por && (
          <p className="muted">
            Resolvido por {c.resolvido_por.username} em {quando(c.resolvido_em)}
          </p>
        )}

        {c.respostas?.map(r => <Balao key={r.id} c={r} resposta />)}
      </div>
    )
  }

  async function baixarFolha(formato) {
    try {
      const params = { formato }
      if (revisaoFiltro) params.revisao_id = revisaoFiltro
      if (apenasPendentes) params.apenas_pendentes = true
      const { data } = await api.get(
        `/documentos/${documentoId}/comentarios/folha`,
        { params, responseType: 'blob' },
      )
      const url = URL.createObjectURL(data)
      const link = document.createElement('a')
      link.href = url
      link.download = `folha-comentarios.${formato}`
      document.body.appendChild(link)
      link.click()
      link.remove()
      setTimeout(() => URL.revokeObjectURL(url), 0)
    } catch (err) {
      setErro(mensagemErro(err, 'Erro ao gerar a folha de comentários'))
    }
  }

  return (
    <div className="comentarios">
      {erro && <div className="alert alert-error">{erro}</div>}

      <form className="card" onSubmit={enviar}>
        {respondendo && (
          <p className="muted">
            Respondendo ao comentário #{respondendo}.{' '}
            <button type="button" className="btn btn-link"
                    onClick={() => setRespondendo(null)}>cancelar</button>
          </p>
        )}
        <textarea
          className="form-control"
          rows={3}
          placeholder="Escreva um comentário. Use @usuario para mencionar alguém."
          value={texto}
          onChange={e => setTexto(e.target.value)}
          required
        />

        <label className="perm-check" style={{ marginTop: 8 }}>
          <input type="checkbox" checked={tecnico}
                 onChange={e => setTecnico(e.target.checked)} />
          Comentário técnico (folha de comentários)
        </label>

        {tecnico && (
          <div className="form-inline" style={{ marginTop: 8 }}>
            <input placeholder="Código (ex.: C-001)" value={campos.codigo}
                   onChange={e => setCampos(c => ({ ...c, codigo: e.target.value }))} />
            <input type="number" min={1} placeholder="Página" style={{ width: 100 }}
                   value={campos.pagina}
                   onChange={e => setCampos(c => ({ ...c, pagina: e.target.value }))} />
            <input placeholder="Item (ex.: 4.2.1)" value={campos.item}
                   onChange={e => setCampos(c => ({ ...c, item: e.target.value }))} />
          </div>
        )}

        <button className="btn btn-primary" style={{ marginTop: 10 }}
                disabled={enviando || !texto.trim()}>
          {respondendo ? 'Responder' : 'Comentar'}
        </button>
      </form>

      <div className="card form-inline">
        <label className="perm-check">
          <input type="checkbox" checked={apenasPendentes}
                 onChange={e => setApenasPendentes(e.target.checked)} />
          Só pendentes
        </label>
        <label className="perm-check">
          <input type="checkbox" checked={apenasTecnicos}
                 onChange={e => setApenasTecnicos(e.target.checked)} />
          Só técnicos
        </label>
        {revisoes.length > 0 && (
          <select value={revisaoFiltro} onChange={e => setRevisaoFiltro(e.target.value)}>
            <option value="">Todas as revisões</option>
            {revisoes.map(r => (
              <option key={r.id} value={r.id}>Rev {r.rotulo}</option>
            ))}
          </select>
        )}
        {/* A folha impressa respeita os filtros da tela: quem está vendo só
            os pendentes quer a folha dos pendentes. */}
        <button type="button" className="btn btn-secondary btn-sm"
                onClick={() => baixarFolha('pdf')}>
          Folha em PDF
        </button>
        <button type="button" className="btn btn-secondary btn-sm"
                onClick={() => baixarFolha('xlsx')}>
          Folha em Excel
        </button>
      </div>

      {carregando ? <p>Carregando…</p> : (
        comentarios.length === 0
          ? <p className="muted">Nenhum comentário ainda.</p>
          : comentarios.map(c => <Balao key={c.id} c={c} />)
      )}
    </div>
  )
}
