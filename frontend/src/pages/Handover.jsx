import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import Layout from '../components/Layout'
import ConfirmModal from '../components/ConfirmModal'
import SeletorDocumento from '../components/SeletorDocumento'
import api, { mensagemErro } from '../api'

const STATUS_BADGE = { aberto: 'badge-orange', concluido: 'badge-green' }

const REQUISITO_VAZIO = {
  descricao: '', criterio: 'filtro', documento_id: null, tipo_documental_id: '',
  disciplina_id: '', ativo_id: '', papel: '', quantidade_minima: 1, exige_vigente: true,
  exige_revisao_aprovada: true, exige_as_built: false, secao: '',
}

function data(iso) {
  return iso ? new Date(iso).toLocaleDateString('pt-BR') : '—'
}

/** "tipo DT · disciplina Civil · ativo P-101 (datasheet) · mín. 2" */
export function descreverCriterio(r) {
  if (r.documento_id) {
    return r.documento ? `documento ${r.documento.codigo}` : 'documento sem acesso'
  }
  const partes = []
  if (r.tipo_documental) partes.push(`tipo ${r.tipo_documental.nome}`)
  if (r.disciplina) partes.push(`disciplina ${r.disciplina.nome}`)
  if (r.ativo) partes.push(`ativo ${r.ativo.tag}${r.papel ? ` (${r.papel})` : ''}`)
  if (!partes.length) partes.push('todos os documentos do projeto')
  partes.push(`mín. ${r.quantidade_minima}`)
  return partes.join(' · ')
}

function exigencias(r) {
  const e = []
  if (r.exige_vigente) e.push('vigente')
  if (r.exige_revisao_aprovada) e.push('revisão aprovada')
  if (r.exige_as_built) e.push('as-built')
  return e.length ? e.join(', ') : 'sem exigência'
}

/**
 * Handover / as-built (FASE 53).
 *
 * O fechamento documental do projeto: requisitos (o que precisa estar
 * entregue), a avaliação calculada agora — nunca gravada, porque o acervo
 * muda — e as pendências manuais (punch list). Sem pendência, concluir monta
 * o pacote de entrega emitido e enfileira o ZIP, que aparece em Databooks.
 * Documento que o usuário não lê aparece só como contagem.
 */
export default function Handover() {
  const [params, setParams] = useSearchParams()
  const [lista, setLista] = useState([])
  const [projetos, setProjetos] = useState([])
  const [filtros, setFiltros] = useState({ projeto_id: '', status: '' })
  const [novo, setNovo] = useState(null)
  const [msg, setMsg] = useState({ tipo: '', texto: '' })
  const aberto = params.get('handover') ? Number(params.get('handover')) : null

  function flash(tipo, texto) {
    setMsg({ tipo, texto })
    setTimeout(() => setMsg({ tipo: '', texto: '' }), 6000)
  }

  function abrir(id) {
    setParams(id ? { handover: String(id) } : {})
  }

  useEffect(() => {
    api.get('/hierarquia/projetos').then(r => setProjetos(r.data)).catch(() => {})
  }, [])

  useEffect(() => { carregar() }, [filtros.projeto_id, filtros.status])

  async function carregar() {
    try {
      const p = Object.fromEntries(Object.entries(filtros).filter(([, v]) => v))
      const r = await api.get('/engenharia/handovers', { params: p })
      setLista(r.data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao carregar os handovers'))
    }
  }

  async function criar(e) {
    e.preventDefault()
    try {
      const r = await api.post('/engenharia/handovers', {
        projeto_id: Number(novo.projeto_id), nome: novo.nome, descricao: novo.descricao || null,
      })
      setNovo(null)
      await carregar()
      abrir(r.data.id)
      flash('success', 'Handover aberto. Cadastre os requisitos de fechamento.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao abrir o handover'))
    }
  }

  return (
    <Layout>
      <p className="kicker">Engenharia</p>
      <h1 className="page-title">Handover e as-built</h1>
      <p className="muted">
        O que precisa estar entregue para fechar o projeto. A situação é calculada
        a cada consulta; sem pendências, a conclusão gera o pacote de entrega com
        as revisões fixadas.
      </p>

      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', margin: '12px 0' }}>
        <select className="input" aria-label="Projeto" value={filtros.projeto_id}
                onChange={e => setFiltros({ ...filtros, projeto_id: e.target.value })}>
          <option value="">Todos os projetos</option>
          {projetos.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
        </select>
        <select className="input" aria-label="Status" value={filtros.status}
                onChange={e => setFiltros({ ...filtros, status: e.target.value })}>
          <option value="">Todos os status</option>
          <option value="aberto">aberto</option>
          <option value="concluido">concluído</option>
        </select>
        <button className="btn btn-primary" onClick={() => setNovo({ projeto_id: '', nome: '', descricao: '' })}>
          Novo handover
        </button>
      </div>

      {novo && (
        <form className="card" onSubmit={criar} style={{ marginBottom: 20 }}>
          <h2 className="section-title">Novo handover</h2>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', margin: '10px 0' }}>
            <select className="input" required aria-label="Projeto do handover" value={novo.projeto_id}
                    onChange={e => setNovo({ ...novo, projeto_id: e.target.value })}>
              <option value="">Projeto…</option>
              {projetos.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
            </select>
            <input className="input" required placeholder="Nome (ex.: Entrega final da unidade 100)"
                   aria-label="Nome" value={novo.nome} style={{ minWidth: 280 }}
                   onChange={e => setNovo({ ...novo, nome: e.target.value })} />
            <input className="input" placeholder="Descrição (opcional)" aria-label="Descrição"
                   value={novo.descricao} onChange={e => setNovo({ ...novo, descricao: e.target.value })} />
          </div>
          <div style={{ display: 'flex', gap: 10 }}>
            <button className="btn btn-primary" type="submit">Abrir</button>
            <button className="btn btn-secondary" type="button" onClick={() => setNovo(null)}>Cancelar</button>
          </div>
        </form>
      )}

      <table className="table">
        <thead>
          <tr><th>Nome</th><th>Projeto</th><th>Status</th><th>Requisitos</th><th>Pendências abertas</th><th>Concluído</th><th></th></tr>
        </thead>
        <tbody>
          {lista.map(h => (
            <tr key={h.id}>
              <td><strong>{h.nome}</strong></td>
              <td>{h.projeto || '—'}</td>
              <td><span className={`badge ${STATUS_BADGE[h.status] || 'badge-gray'}`}>{h.status}</span></td>
              <td>{h.total_requisitos}</td>
              <td>{h.pendencias_abertas}</td>
              <td>{data(h.concluido_em)}</td>
              <td>
                <button className="btn btn-secondary btn-sm" onClick={() => abrir(aberto === h.id ? null : h.id)}>
                  {aberto === h.id ? 'Fechar' : 'Abrir'}
                </button>
              </td>
            </tr>
          ))}
          {lista.length === 0 && (
            <tr><td colSpan={7} className="muted">Nenhum handover para estes filtros.</td></tr>
          )}
        </tbody>
      </table>

      {aberto && <DetalheHandover handoverId={aberto} flash={flash} onMudou={carregar} />}
    </Layout>
  )
}

function DetalheHandover({ handoverId, flash, onMudou }) {
  const [h, setH] = useState(null)
  const [requisito, setRequisito] = useState(null)
  const [pendencia, setPendencia] = useState(null)
  const [confirmar, setConfirmar] = useState(false)
  const [resolvendo, setResolvendo] = useState(null)   // { id, texto }

  useEffect(() => { recarregar() }, [handoverId])

  async function recarregar() {
    try {
      const r = await api.get(`/engenharia/handovers/${handoverId}`)
      setH(r.data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao abrir o handover'))
    }
  }

  async function acao(fn, sucesso, falha) {
    try {
      const r = await fn()
      if (r?.data?.id === handoverId) setH(r.data)
      else await recarregar()
      await onMudou()
      if (sucesso) flash('success', sucesso)
      return true
    } catch (err) {
      flash('error', mensagemErro(err, falha))
      return false
    }
  }

  async function concluir() {
    setConfirmar(false)
    await acao(() => api.post(`/engenharia/handovers/${handoverId}/concluir`),
      'Handover concluído. O pacote de entrega está sendo gerado.', 'Não foi possível concluir')
  }

  async function resolver(e) {
    e.preventDefault()
    const { id, texto } = resolvendo
    const ok = await acao(() => api.post(`/engenharia/handovers/${handoverId}/pendencias/${id}/resolver`,
      { resolucao: texto || null }), 'Pendência resolvida.', 'Erro ao resolver a pendência')
    if (ok) setResolvendo(null)
  }

  async function reabrir(p) {
    await acao(() => api.post(`/engenharia/handovers/${handoverId}/pendencias/${p.id}/reabrir`, {}),
      'Pendência reaberta.', 'Erro ao reabrir a pendência')
  }

  if (!h) return null

  const sit = h.situacao
  const porRequisito = Object.fromEntries(sit.requisitos.map(r => [r.requisito_id, r]))
  const pendentes = sit.requisitos_total - sit.requisitos_atendidos

  return (
    <section className="card" style={{ marginTop: 20 }} aria-label={`Handover ${h.nome}`}>
      <p className="kicker">{h.projeto}</p>
      <h2 className="section-title">
        {h.nome}{' '}
        <span className={`badge ${STATUS_BADGE[h.status] || 'badge-gray'}`}>{h.status}</span>
      </h2>
      {h.descricao && <p>{h.descricao}</p>}

      <div className="card" role="status" style={{ margin: '12px 0' }}>
        <p className="kicker">Situação agora</p>
        <p style={{ margin: 0 }}>
          <strong>{sit.requisitos_atendidos} de {sit.requisitos_total}</strong> requisito(s) atendido(s)
          {' · '}{sit.pendencias_manuais_abertas} pendência(s) manual(is) aberta(s)
        </p>
        {h.status === 'aberto' && (
          <p className="muted" style={{ margin: '4px 0 0' }}>
            {sit.pronto
              ? 'Pronto para concluir.'
              : sit.requisitos_total === 0
                ? 'Cadastre ao menos um requisito.'
                : `Faltam ${pendentes} requisito(s) e ${sit.pendencias_manuais_abertas} pendência(s).`}
          </p>
        )}
        {h.status === 'concluido' && h.pacote_id && (
          <p style={{ margin: '4px 0 0' }}>
            Concluído em {data(h.concluido_em)}.{' '}
            <Link to={`/databooks?pacote=${h.pacote_id}`}>Abrir o pacote de entrega</Link>
          </p>
        )}
        {h.status === 'aberto' && h.pode_concluir && (
          <button className="btn btn-primary btn-sm" style={{ marginTop: 8 }}
                  disabled={!sit.pronto} onClick={() => setConfirmar(true)}>
            Concluir e gerar pacote de entrega
          </button>
        )}
      </div>

      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <h3 className="section-title">Requisitos</h3>
        {h.pode_editar && !requisito && (
          <button className="btn btn-secondary btn-sm" onClick={() => setRequisito({ ...REQUISITO_VAZIO })}>
            Novo requisito
          </button>
        )}
      </div>

      {requisito && (
        <FormRequisito h={h} valor={requisito} onChange={setRequisito}
                       onCancelar={() => setRequisito(null)}
                       onSalvar={async corpo => {
                         const ok = await acao(() => api.post(`/engenharia/handovers/${handoverId}/requisitos`, corpo),
                           'Requisito incluído.', 'Erro ao incluir o requisito')
                         if (ok) setRequisito(null)
                       }} />
      )}

      <table className="table">
        <thead>
          <tr><th>Requisito</th><th>Critério</th><th>Exige</th><th>Situação</th><th></th></tr>
        </thead>
        <tbody>
          {h.requisitos.map(r => {
            const s = porRequisito[r.id]
            return (
              <tr key={r.id}>
                <td>
                  <strong>{r.descricao}</strong>
                  {r.secao && <div className="muted" style={{ fontSize: 12 }}>seção: {r.secao}</div>}
                </td>
                <td>{descreverCriterio(r)}</td>
                <td className="muted">{exigencias(r)}</td>
                <td>
                  {s && (
                    <>
                      <span className={`badge ${s.atendido ? 'badge-green' : 'badge-red'}`}>
                        {s.atendido ? 'atendido' : 'pendente'}
                      </span>
                      <span className="muted" style={{ fontSize: 12 }}>
                        {' '}{s.conformes}/{Math.max(s.quantidade_minima, s.encontrados)} conforme(s)
                      </span>
                      {s.pendencias.length > 0 && (
                        <ul style={{ fontSize: 12, margin: '4px 0 0', paddingLeft: 16 }}>
                          {s.pendencias.map((p, k) => (
                            <li key={k}>
                              {p.documento && (
                                <><Link to={`/documentos/${p.documento.id}`}>{p.documento.codigo}</Link>: </>
                              )}
                              {p.motivos.join('; ')}
                            </li>
                          ))}
                        </ul>
                      )}
                    </>
                  )}
                </td>
                <td>
                  {h.pode_editar && (
                    <button className="btn btn-ghost btn-sm" aria-label={`Remover requisito ${r.descricao}`}
                            onClick={() => acao(() => api.delete(`/engenharia/handovers/${handoverId}/requisitos/${r.id}`),
                              null, 'Erro ao remover o requisito')}>
                      Remover
                    </button>
                  )}
                </td>
              </tr>
            )
          })}
          {h.requisitos.length === 0 && (
            <tr><td colSpan={5} className="muted">Nenhum requisito cadastrado.</td></tr>
          )}
        </tbody>
      </table>

      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 20 }}>
        <h3 className="section-title">Pendências (punch list)</h3>
        {h.pode_editar && !pendencia && (
          <button className="btn btn-secondary btn-sm"
                  onClick={() => setPendencia({ descricao: '', documento_id: null, responsavel_id: '', prazo: '' })}>
            Nova pendência
          </button>
        )}
      </div>

      {pendencia && (
        <FormPendencia h={h} valor={pendencia} onChange={setPendencia}
                       onCancelar={() => setPendencia(null)}
                       onSalvar={async corpo => {
                         const ok = await acao(() => api.post(`/engenharia/handovers/${handoverId}/pendencias`, corpo),
                           'Pendência registrada.', 'Erro ao registrar a pendência')
                         if (ok) setPendencia(null)
                       }} />
      )}

      <table className="table">
        <thead>
          <tr><th>Pendência</th><th>Documento</th><th>Responsável</th><th>Prazo</th><th>Situação</th><th></th></tr>
        </thead>
        <tbody>
          {h.pendencias.map(p => (
            <tr key={p.id}>
              <td>{p.descricao}</td>
              <td>{p.documento_id ? <Link to={`/documentos/${p.documento_id}`}>{p.documento_codigo || `#${p.documento_id}`}</Link> : '—'}</td>
              <td>{p.responsavel || '—'}</td>
              <td>{data(p.prazo)}</td>
              <td>
                <span className={`badge ${p.resolvida ? 'badge-green' : 'badge-orange'}`}>
                  {p.resolvida ? 'resolvida' : 'aberta'}
                </span>
                {p.resolucao && <div className="muted" style={{ fontSize: 12 }}>{p.resolucao}</div>}
              </td>
              <td>
                {h.status === 'aberto' && !p.resolvida && resolvendo?.id !== p.id && (
                  <button className="btn btn-ghost btn-sm" onClick={() => setResolvendo({ id: p.id, texto: '' })}>
                    Resolver
                  </button>
                )}
                {resolvendo?.id === p.id && (
                  <form onSubmit={resolver} style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                    <input className="input" placeholder="Como foi resolvida (opcional)" aria-label="Resolução"
                           value={resolvendo.texto}
                           onChange={e => setResolvendo({ ...resolvendo, texto: e.target.value })} />
                    <button className="btn btn-secondary btn-sm" type="submit">Confirmar</button>
                    <button className="btn btn-ghost btn-sm" type="button" onClick={() => setResolvendo(null)}>
                      Cancelar
                    </button>
                  </form>
                )}
                {h.pode_editar && p.resolvida && (
                  <button className="btn btn-ghost btn-sm" onClick={() => reabrir(p)}>Reabrir</button>
                )}
              </td>
            </tr>
          ))}
          {h.pendencias.length === 0 && (
            <tr><td colSpan={6} className="muted">Nenhuma pendência registrada.</td></tr>
          )}
        </tbody>
      </table>

      {confirmar && (
        <ConfirmModal title="Concluir handover" confirmLabel="Concluir" danger={false}
                      message="O handover não poderá mais ser alterado. O pacote de entrega será criado já emitido, com as revisões fixadas, e o ZIP gerado em seguida. Confirmar?"
                      onConfirm={concluir} onCancel={() => setConfirmar(false)} />
      )}
    </section>
  )
}

function FormRequisito({ h, valor, onChange, onSalvar, onCancelar }) {
  const [tipos, setTipos] = useState([])
  const [disciplinas, setDisciplinas] = useState([])
  const [ativos, setAtivos] = useState([])
  const [papeis, setPapeis] = useState([])
  const v = valor
  const set = campos => onChange({ ...v, ...campos })

  useEffect(() => {
    api.get('/taxonomias/tipo_documental/itens').then(r => setTipos(r.data)).catch(() => {})
    api.get('/taxonomias/disciplina/itens').then(r => setDisciplinas(r.data)).catch(() => {})
    api.get('/engenharia/ativos', { params: { projeto_id: h.projeto_id } })
      .then(r => setAtivos(r.data)).catch(() => {})
    api.get('/engenharia/ativos/catalogo').then(r => setPapeis(r.data.papeis || [])).catch(() => {})
  }, [h.projeto_id])

  function enviar(e) {
    e.preventDefault()
    const num = x => (x === '' || x == null ? null : Number(x))
    const porDocumento = v.criterio === 'documento'
    onSalvar({
      descricao: v.descricao,
      documento_id: porDocumento ? v.documento_id : null,
      tipo_documental_id: porDocumento ? null : num(v.tipo_documental_id),
      disciplina_id: porDocumento ? null : num(v.disciplina_id),
      ativo_id: porDocumento ? null : num(v.ativo_id),
      papel: !porDocumento && v.ativo_id && v.papel ? v.papel : null,
      quantidade_minima: Number(v.quantidade_minima) || 0,
      exige_vigente: v.exige_vigente,
      exige_revisao_aprovada: v.exige_revisao_aprovada,
      exige_as_built: v.exige_as_built,
      secao: v.secao || null,
    })
  }

  return (
    <form className="card" onSubmit={enviar} style={{ margin: '10px 0' }} aria-label="Novo requisito">
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
        <input className="input" required placeholder="Descrição (ex.: Datasheets dos equipamentos)"
               aria-label="Descrição do requisito" value={v.descricao} style={{ minWidth: 300 }}
               onChange={e => set({ descricao: e.target.value })} />
        <input className="input" placeholder="Seção no pacote (opcional)" aria-label="Seção no pacote"
               value={v.secao} onChange={e => set({ secao: e.target.value })} />
      </div>

      <div style={{ display: 'flex', gap: 16, margin: '10px 0' }} role="radiogroup" aria-label="Critério">
        <label style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
          <input type="radio" name="criterio" checked={v.criterio === 'filtro'}
                 onChange={() => set({ criterio: 'filtro' })} />
          Filtro sobre os documentos
        </label>
        <label style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
          <input type="radio" name="criterio" checked={v.criterio === 'documento'}
                 onChange={() => set({ criterio: 'documento' })} />
          Documento específico
        </label>
      </div>

      {v.criterio === 'documento' ? (
        <SeletorDocumento valor={v.documento_id} projetoId={h.projeto_id}
                          onChange={id => set({ documento_id: id })} />
      ) : (
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <select className="input" aria-label="Tipo documental" value={v.tipo_documental_id}
                  onChange={e => set({ tipo_documental_id: e.target.value })}>
            <option value="">Qualquer tipo</option>
            {tipos.map(t => <option key={t.id} value={t.id}>{t.nome}</option>)}
          </select>
          <select className="input" aria-label="Disciplina" value={v.disciplina_id}
                  onChange={e => set({ disciplina_id: e.target.value })}>
            <option value="">Qualquer disciplina</option>
            {disciplinas.map(d => <option key={d.id} value={d.id}>{d.nome}</option>)}
          </select>
          <select className="input" aria-label="Ativo do requisito" value={v.ativo_id}
                  onChange={e => set({ ativo_id: e.target.value, papel: e.target.value ? v.papel : '' })}>
            <option value="">Qualquer ativo</option>
            {ativos.map(a => <option key={a.id} value={a.id}>{a.tag}</option>)}
          </select>
          {v.ativo_id && (
            <select className="input" aria-label="Papel do documento" value={v.papel}
                    onChange={e => set({ papel: e.target.value })}>
              <option value="">Qualquer papel</option>
              {papeis.map(p => <option key={p.valor} value={p.valor}>{p.rotulo}</option>)}
            </select>
          )}
          <label className="label" style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
            Mínimo
            <input className="input" type="number" min={0} aria-label="Quantidade mínima"
                   value={v.quantidade_minima} style={{ width: 80 }}
                   onChange={e => set({ quantidade_minima: e.target.value })} />
          </label>
        </div>
      )}

      <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', margin: '10px 0' }}>
        {[
          ['exige_vigente', 'Vigente'],
          ['exige_revisao_aprovada', 'Revisão atual aprovada'],
          ['exige_as_built', 'As-built vigente e aprovado'],
        ].map(([campo, rotulo]) => (
          <label key={campo} style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
            <input type="checkbox" checked={v[campo]} onChange={e => set({ [campo]: e.target.checked })} />
            {rotulo}
          </label>
        ))}
      </div>

      <div style={{ display: 'flex', gap: 10 }}>
        <button className="btn btn-primary btn-sm" type="submit">Incluir</button>
        <button className="btn btn-secondary btn-sm" type="button" onClick={onCancelar}>Cancelar</button>
      </div>
    </form>
  )
}

function FormPendencia({ h, valor, onChange, onSalvar, onCancelar }) {
  const [usuarios, setUsuarios] = useState([])
  const v = valor

  useEffect(() => {
    api.get('/usuarios').then(r => setUsuarios(r.data)).catch(() => {})
  }, [])

  function enviar(e) {
    e.preventDefault()
    onSalvar({
      descricao: v.descricao, documento_id: v.documento_id,
      responsavel_id: v.responsavel_id ? Number(v.responsavel_id) : null,
      prazo: v.prazo || null,
    })
  }

  return (
    <form className="card" onSubmit={enviar} style={{ margin: '10px 0' }} aria-label="Nova pendência">
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
        <input className="input" required placeholder="O que falta (ex.: certificado do motor)"
               aria-label="Descrição da pendência" value={v.descricao} style={{ minWidth: 300 }}
               onChange={e => onChange({ ...v, descricao: e.target.value })} />
        <SeletorDocumento valor={v.documento_id} projetoId={h.projeto_id} rotulo="Documento (opcional)"
                          onChange={id => onChange({ ...v, documento_id: id })} />
        <select className="input" aria-label="Responsável" value={v.responsavel_id}
                onChange={e => onChange({ ...v, responsavel_id: e.target.value })}>
          <option value="">Sem responsável</option>
          {usuarios.map(u => <option key={u.id} value={u.id}>{u.username}</option>)}
        </select>
        <input className="input" type="date" aria-label="Prazo" value={v.prazo}
               onChange={e => onChange({ ...v, prazo: e.target.value })} />
      </div>
      <div style={{ display: 'flex', gap: 10, marginTop: 10 }}>
        <button className="btn btn-primary btn-sm" type="submit">Registrar</button>
        <button className="btn btn-secondary btn-sm" type="button" onClick={onCancelar}>Cancelar</button>
      </div>
    </form>
  )
}
