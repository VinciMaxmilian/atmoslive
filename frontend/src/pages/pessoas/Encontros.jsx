import { useState } from 'react'
import Layout from '../../components/Layout'
import Modal from '../../components/Modal'
import { Aviso, Campo, Carregando, formatarData, useAviso, useDados } from '../../components/atmos/ui'
import api, { mensagemErro } from '../../api'
import { rotulo, usePlataforma } from '../../lib/plataforma'

const STATUS = [['presente', 'P'], ['ausente', 'F'], ['justificado', 'J']]

export default function Encontros() {
  const plat = usePlataforma()
  const { dados, carregando, recarregar } = useDados('/pessoas/encontros')
  const unidades = useDados('/pessoas/unidades').dados || []
  const grupos = useDados('/pessoas/grupos').dados || []
  const turmas = useDados('/pessoas/turmas').dados || []
  const [novo, setNovo] = useState(false)
  const [chamada, setChamada] = useState(null)
  const { aviso, ok, erro } = useAviso()
  const nomeDe = (lista, id) => lista.find(x => x.id === id)?.nome

  return (
    <Layout>
      <div className="flex justify-between items-center">
        <h1 className="page-title">{rotulo(plat, 'encontro', true)}</h1>
        <button className="btn btn-primary btn-sm" type="button" onClick={() => setNovo(true)}>+ {rotulo(plat, 'encontro')}</button>
      </div>
      <Aviso aviso={aviso} />
      <div className="card">
        {carregando && !dados ? <Carregando /> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>Data</th><th>Título</th><th>De</th><th>Presentes</th><th>Faltas</th><th>Visitantes</th><th /></tr></thead>
              <tbody>
                {dados?.length === 0 && <tr><td colSpan={7} className="muted">Nenhum encontro registrado.</td></tr>}
                {dados?.map(e => (
                  <tr key={e.id}>
                    <td>{formatarData(e.data)}{e.inicio && ` ${e.inicio.slice(0, 5)}`}</td>
                    <td><strong>{e.titulo}</strong></td>
                    <td>{nomeDe(unidades, e.unidade_id) || nomeDe(grupos, e.grupo_id) || nomeDe(turmas, e.turma_id) || '—'}</td>
                    <td>{e.presentes}</td><td>{e.ausentes}</td><td>{e.visitantes}</td>
                    <td><button className="btn btn-secondary btn-sm" type="button" onClick={() => setChamada(e)}>Chamada</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {novo && <NovoEncontro plat={plat} unidades={unidades} grupos={grupos} turmas={turmas} onClose={() => setNovo(false)}
                             onPronto={async e => { setNovo(false); await recarregar(); setChamada(e) }} />}
      {chamada && <Chamada encontro={chamada} onClose={() => setChamada(null)}
                           onSalvo={async () => { setChamada(null); await recarregar(); ok('Chamada salva.') }} onErro={erro} />}
    </Layout>
  )
}

function NovoEncontro({ plat, unidades, grupos, turmas, onClose, onPronto }) {
  const [f, setF] = useState({ titulo: '', data: new Date().toISOString().slice(0, 10), inicio: '', de: '' })
  const [erro, setErro] = useState('')
  async function salvar(e) {
    e.preventDefault()
    const [tipo, id] = f.de.split(':')
    const corpo = { titulo: f.titulo, data: f.data, inicio: f.inicio || null }
    if (tipo) corpo[`${tipo}_id`] = Number(id)
    try { const r = await api.post('/pessoas/encontros', corpo); onPronto(r.data) } catch (err) { setErro(mensagemErro(err)) }
  }
  return (
    <Modal title={`Registrar: ${rotulo(plat, 'encontro').toLowerCase()}`} onClose={onClose}>
      <form onSubmit={salvar}>
        {erro && <div className="alert alert-error">{erro}</div>}
        <div className="grid-2" style={{ gap: 12 }}>
          <Campo rotulo="Título *"><input className="form-control" required value={f.titulo} onChange={e => setF(x => ({ ...x, titulo: e.target.value }))} /></Campo>
          <Campo rotulo="De quem">
            <select className="form-control" value={f.de} onChange={e => setF(x => ({ ...x, de: e.target.value }))}>
              <option value="">—</option>
              <optgroup label={rotulo(plat, 'unidade', true)}>{unidades.map(u => <option key={`u${u.id}`} value={`unidade:${u.id}`}>{u.nome}</option>)}</optgroup>
              <optgroup label={rotulo(plat, 'grupo', true)}>{grupos.map(g => <option key={`g${g.id}`} value={`grupo:${g.id}`}>{g.nome}</option>)}</optgroup>
              <optgroup label={rotulo(plat, 'turma', true)}>{turmas.map(t => <option key={`t${t.id}`} value={`turma:${t.id}`}>{t.nome}</option>)}</optgroup>
            </select>
          </Campo>
          <Campo rotulo="Data *"><input className="form-control" type="date" required value={f.data} onChange={e => setF(x => ({ ...x, data: e.target.value }))} /></Campo>
          <Campo rotulo="Início"><input className="form-control" type="time" value={f.inicio} onChange={e => setF(x => ({ ...x, inicio: e.target.value }))} /></Campo>
        </div>
        <button className="btn btn-primary" type="submit">Criar e fazer a chamada</button>
      </form>
    </Modal>
  )
}

function Chamada({ encontro, onClose, onSalvo, onErro }) {
  const detalhe = useDados(`/pessoas/encontros/${encontro.id}`)
  const sugestao = useDados(`/pessoas/encontros/${encontro.id}/sugestao-chamada`)
  const [marcas, setMarcas] = useState(null)
  const [visitantes, setVisitantes] = useState(null)
  const [novoVis, setNovoVis] = useState({ nome: '', telefone: '' })

  if (detalhe.dados && sugestao.dados && marcas === null) {
    const m = {}
    for (const s of sugestao.dados) m[s.pessoa_id] = { nome: s.pessoa_nome, status: '' }
    for (const p of detalhe.dados.presencas) m[p.pessoa_id] = { nome: p.pessoa_nome, status: p.status }
    setMarcas(m)
    setVisitantes(detalhe.dados.lista_visitantes.filter(v => !v.pessoa_id).map(v => ({ nome: v.nome, telefone: v.telefone || '' })))
  }

  async function salvar() {
    const presencas = Object.entries(marcas).filter(([, v]) => v.status).map(([id, v]) => ({ pessoa_id: Number(id), status: v.status }))
    try {
      await api.put(`/pessoas/encontros/${encontro.id}/chamada`, { presencas, visitantes: visitantes.map(v => ({ nome: v.nome, telefone: v.telefone || null })) })
      onSalvo()
    } catch (e) { onErro(e) }
  }
  const marcar = (id, status) => setMarcas(m => ({ ...m, [id]: { ...m[id], status: m[id].status === status ? '' : status } }))
  const todos = status => setMarcas(m => Object.fromEntries(Object.entries(m).map(([k, v]) => [k, { ...v, status }])))

  return (
    <Modal title={`Chamada — ${encontro.titulo} (${formatarData(encontro.data)})`} onClose={onClose} maxWidth={680}>
      {!marcas ? <Carregando /> : (
        <>
          <div className="flex gap-2" style={{ marginBottom: 8 }}>
            <button className="btn btn-ghost btn-sm" type="button" onClick={() => todos('presente')}>Todos presentes</button>
            <button className="btn btn-ghost btn-sm" type="button" onClick={() => todos('')}>Limpar</button>
          </div>
          {Object.keys(marcas).length === 0 && <p className="muted">Ninguém sugerido: o encontro não está ligado a {''}unidade, grupo ou turma com pessoas.</p>}
          <ul className="lista-simples" style={{ maxHeight: 360, overflow: 'auto' }}>
            {Object.entries(marcas).map(([id, v]) => (
              <li key={id} className="flex justify-between items-center">
                <span>{v.nome}</span>
                <span className="flex gap-1" role="group" aria-label={`Presença de ${v.nome}`}>
                  {STATUS.map(([s, letra]) => (
                    <button key={s} type="button" title={s} aria-pressed={v.status === s}
                            className={`btn btn-sm ${v.status === s ? 'btn-primary' : 'btn-secondary'}`} onClick={() => marcar(id, s)}>{letra}</button>
                  ))}
                </span>
              </li>
            ))}
          </ul>
          <div className="kicker" style={{ marginTop: 12 }}>Visitantes (sem cadastro)</div>
          <ul className="lista-simples">
            {visitantes.map((v, i) => (
              <li key={i} className="flex justify-between">{v.nome} {v.telefone && <span className="muted">{v.telefone}</span>}
                <button className="btn btn-danger-link" type="button" onClick={() => setVisitantes(l => l.filter((_, j) => j !== i))}>×</button></li>
            ))}
          </ul>
          <div className="flex gap-2">
            <input className="input" placeholder="Nome do visitante" aria-label="Nome do visitante" value={novoVis.nome} onChange={e => setNovoVis(x => ({ ...x, nome: e.target.value }))} />
            <input className="input" placeholder="Telefone" aria-label="Telefone do visitante" value={novoVis.telefone} onChange={e => setNovoVis(x => ({ ...x, telefone: e.target.value }))} />
            <button className="btn btn-secondary btn-sm" type="button" disabled={novoVis.nome.trim().length < 2}
                    onClick={() => { setVisitantes(l => [...l, novoVis]); setNovoVis({ nome: '', telefone: '' }) }}>+</button>
          </div>
          <button className="btn btn-primary" type="button" style={{ marginTop: 16 }} onClick={salvar}>Salvar chamada</button>
        </>
      )}
    </Modal>
  )
}
