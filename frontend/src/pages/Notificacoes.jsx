import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import Layout from '../components/Layout'
import GlassTabs from '../components/GlassTabs'
import api, { mensagemErro } from '../api'

const ABAS = [
  { key: 'lista', label: 'Notificações', icon: '🔔' },
  { key: 'preferencias', label: 'Preferências', icon: '⚙️' },
]

const ROTULO_TIPO = {
  documento_atribuido: 'Documento atribuído a mim',
  documento_enviado: 'Documento enviado',
  aprovacao: 'Aprovação',
  reprovacao: 'Reprovação',
  comentario: 'Novo comentário',
  mencao: 'Fui mencionado',
  prazo_proximo: 'Prazo se aproximando',
  atraso: 'Prazo vencido',
  nova_revisao: 'Nova revisão',
  delegacao: 'Delegação recebida',
  nova_grd: 'Nova GRD',
  assinatura: 'Assinatura',
}

function quando(iso) {
  return iso ? new Date(iso).toLocaleString('pt-BR') : ''
}

export default function Notificacoes() {
  const [aba, setAba] = useState('lista')
  const [msg, setMsg] = useState('')

  return (
    <Layout>
      <h1 className="page-title">Notificações</h1>
      {msg && <div className="alert alert-error">{msg}</div>}
      <GlassTabs tabs={ABAS} active={aba} onChange={setAba} />
      {aba === 'lista' ? <Lista onErro={setMsg} /> : <Preferencias onErro={setMsg} />}
    </Layout>
  )
}

function Lista({ onErro }) {
  const navigate = useNavigate()
  const [pagina, setPagina] = useState({ total: 0, nao_lidas: 0, skip: 0, limit: 20, itens: [] })
  const [estado, setEstado] = useState('')
  const [carregando, setCarregando] = useState(true)

  const carregar = useCallback(async (skip = 0) => {
    setCarregando(true)
    try {
      const params = { skip, limit: 20 }
      if (estado) params.estado = estado
      const r = await api.get('/notificacoes', { params })
      setPagina(r.data)
    } catch (err) {
      onErro(mensagemErro(err, 'Erro ao carregar notificações'))
    } finally {
      setCarregando(false)
    }
  }, [estado, onErro])

  useEffect(() => { carregar(0) }, [carregar])

  async function marcarTodas() {
    await api.post('/notificacoes/marcar-lidas')
    await carregar(pagina.skip)
  }

  async function arquivar(id) {
    await api.put(`/notificacoes/${id}/arquivar`)
    await carregar(pagina.skip)
  }

  return (
    <>
      <div className="card form-inline">
        <select value={estado} onChange={e => setEstado(e.target.value)}>
          <option value="">Não lidas e lidas</option>
          <option value="nao_lida">Só não lidas</option>
          <option value="lida">Só lidas</option>
          <option value="arquivada">Arquivadas</option>
        </select>
        <span className="muted">{pagina.nao_lidas} não lida(s)</span>
        {pagina.nao_lidas > 0 && (
          <button className="btn btn-secondary" onClick={marcarTodas}>
            Marcar todas como lidas
          </button>
        )}
      </div>

      {carregando ? <p>Carregando…</p> : (
        <>
          {pagina.itens.length === 0 && <p className="muted">Nada por aqui.</p>}
          {pagina.itens.map(n => (
            <div key={n.id}
                 className={`card notificacao${n.estado === 'nao_lida' ? ' nao-lida' : ''}`}>
              <div className="card-head">
                <span className="badge badge-gray">{ROTULO_TIPO[n.tipo] || n.tipo}</span>
                <strong>{n.titulo}</strong>
                <div className="spacer" />
                <span className="muted">{quando(n.created_at)}</span>
              </div>
              {n.mensagem && <p className="muted">{n.mensagem}</p>}
              <div className="comentario-acoes">
                {n.link && (
                  <button className="btn btn-link" onClick={() => navigate(n.link)}>
                    Abrir
                  </button>
                )}
                {n.estado !== 'arquivada' && (
                  <button className="btn btn-link" onClick={() => arquivar(n.id)}>
                    Arquivar
                  </button>
                )}
              </div>
            </div>
          ))}

          <div className="pagination">
            <button className="btn btn-secondary" disabled={pagina.skip === 0}
                    onClick={() => carregar(Math.max(0, pagina.skip - 20))}>
              Anterior
            </button>
            <button className="btn btn-secondary"
                    disabled={pagina.skip + pagina.limit >= pagina.total}
                    onClick={() => carregar(pagina.skip + 20)}>
              Próxima
            </button>
          </div>
        </>
      )}
    </>
  )
}

function Preferencias({ onErro }) {
  const [prefs, setPrefs] = useState([])
  const [carregando, setCarregando] = useState(true)

  const carregar = useCallback(async () => {
    setCarregando(true)
    try {
      setPrefs((await api.get('/notificacoes/preferencias')).data)
    } catch (err) {
      onErro(mensagemErro(err, 'Erro ao carregar preferências'))
    } finally {
      setCarregando(false)
    }
  }, [onErro])

  useEffect(() => { carregar() }, [carregar])

  async function alternar(pref, campo) {
    try {
      await api.put('/notificacoes/preferencias', {
        tipo: pref.tipo,
        interna: campo === 'interna' ? !pref.interna : pref.interna,
        email: campo === 'email' ? !pref.email : pref.email,
        digest_diario: campo === 'digest_diario' ? !pref.digest_diario : pref.digest_diario,
      })
      await carregar()
    } catch (err) {
      onErro(mensagemErro(err, 'Erro ao salvar a preferência'))
    }
  }

  if (carregando) return <p>Carregando…</p>

  return (
    <>
      <p className="muted">
        Por padrão você recebe tudo na central interna. Desligue o que não
        interessa. O resumo diário chega por e-mail uma vez por dia com o que
        entrou na central naquele tipo — e, com ele ligado, o e-mail a cada
        evento daquele tipo deixa de ser enviado. E-mail e resumo dependem de o
        administrador ter configurado o envio.
      </p>

      <table className="table">
        <thead>
          <tr><th>Evento</th><th>Central</th><th>E-mail</th><th>Resumo diário</th></tr>
        </thead>
        <tbody>
          {prefs.map(p => (
            <tr key={p.tipo}>
              <td>{ROTULO_TIPO[p.tipo] || p.tipo}</td>
              <td>
                <input type="checkbox" checked={p.interna}
                       onChange={() => alternar(p, 'interna')}
                       aria-label={`Central: ${ROTULO_TIPO[p.tipo] || p.tipo}`} />
              </td>
              <td>
                <input type="checkbox" checked={p.email}
                       onChange={() => alternar(p, 'email')}
                       aria-label={`E-mail: ${ROTULO_TIPO[p.tipo] || p.tipo}`} />
              </td>
              <td>
                {/* FASE 19: o resumo reúne o que chegou na central — sem ela, não há o que resumir. */}
                <input type="checkbox" checked={p.digest_diario} disabled={!p.interna && !p.digest_diario}
                       title={p.interna ? undefined : 'O resumo reúne o que chegou na central; ligue a central'}
                       onChange={() => alternar(p, 'digest_diario')}
                       aria-label={`Resumo diário: ${ROTULO_TIPO[p.tipo] || p.tipo}`} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  )
}
