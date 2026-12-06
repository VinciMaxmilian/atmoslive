import { useCallback, useEffect, useState } from 'react'
import api, { baixarDe, mensagemErro } from '../api'

const COM_MARCA = /\.(pdf|png|jpe?g)$/i

/**
 * Cópias controladas do documento (FASE 37): numeradas, com detentor, e
 * marcadas como desatualizadas quando o documento ganha revisão nova.
 */
export default function CopiasControladas({ documentoId, arquivos = [] }) {
  const [copias, setCopias] = useState([])
  const [detentor, setDetentor] = useState('')
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  const carregar = useCallback(async () => {
    try {
      setCopias((await api.get(`/documentos/${documentoId}/copias-controladas`)).data)
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Erro ao carregar cópias') })
    }
  }, [documentoId])

  useEffect(() => { carregar() }, [carregar])

  async function acao(fn, sucesso) {
    try {
      await fn()
      await carregar()
      if (sucesso) setMsg({ tipo: 'success', texto: sucesso })
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Operação não realizada') })
    }
  }

  async function emitir(e) {
    e.preventDefault()
    await acao(() => api.post(`/documentos/${documentoId}/copias-controladas`, { detentor }),
               'Cópia controlada registrada.')
    setDetentor('')
  }

  function baixar(copia, arquivo) {
    return acao(() => baixarDe(`/copias-controladas/${copia.id}/arquivos/${arquivo.id}`,
                               arquivo.arquivo_nome))
  }

  return (
    <div>
      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}
      <p className="muted" style={{ fontSize: 13 }}>
        Cópia controlada é registrada e numerada: quando o documento ganha revisão
        nova, ela fica desatualizada até ser substituída. Para uma cópia avulsa,
        use “Não controlada” na aba Arquivos.
      </p>

      <form onSubmit={emitir} style={{ display: 'flex', gap: 8, margin: '10px 0' }}>
        <input className="input" aria-label="Detentor da cópia" required minLength={2}
               placeholder="Detentor (pessoa ou local)" value={detentor}
               onChange={e => setDetentor(e.target.value)} style={{ minWidth: 280 }} />
        <button className="btn btn-primary" type="submit">Emitir cópia controlada</button>
      </form>

      <table className="table">
        <thead>
          <tr><th>Nº</th><th>Detentor</th><th>Revisão</th><th>Situação</th><th></th></tr>
        </thead>
        <tbody>
          {copias.map(c => (
            <tr key={c.id}>
              <td>{String(c.numero).padStart(3, '0')}</td>
              <td>{c.detentor}</td>
              <td>
                Rev {c.revisao}
                {c.desatualizada && <span className="muted"> (atual: {c.revisao_atual})</span>}
              </td>
              <td>
                {c.status === 'recolhida'
                  ? <span className="badge badge-gray">recolhida</span>
                  : c.desatualizada
                    ? <span className="badge badge-orange">desatualizada</span>
                    : <span className="badge badge-green">em dia</span>}
              </td>
              <td style={{ whiteSpace: 'nowrap' }}>
                {c.status === 'ativa' && c.desatualizada && (
                  <button className="btn btn-primary btn-sm"
                          onClick={() => acao(() => api.post(`/copias-controladas/${c.id}/atualizar`),
                                              `Cópia ${c.numero} substituída pela revisão atual.`)}>
                    Substituir
                  </button>
                )}{' '}
                {c.status === 'ativa' && !c.desatualizada && arquivos
                  .filter(a => a.revisao_id === c.revisao_id && COM_MARCA.test(a.arquivo_nome))
                  .map(a => (
                    <button key={a.id} className="btn btn-secondary btn-sm" onClick={() => baixar(c, a)}
                            title={`Baixar ${a.arquivo_nome} carimbado com o número da cópia`}>
                      ↓ {a.arquivo_nome}
                    </button>
                  ))}{' '}
                {c.status === 'ativa' && (
                  <button className="btn btn-danger btn-sm"
                          onClick={() => acao(() => api.post(`/copias-controladas/${c.id}/recolher`),
                                              `Cópia ${c.numero} recolhida.`)}>
                    Recolher
                  </button>
                )}
              </td>
            </tr>
          ))}
          {copias.length === 0 && <tr><td colSpan={5} className="muted">Nenhuma cópia controlada.</td></tr>}
        </tbody>
      </table>
    </div>
  )
}
