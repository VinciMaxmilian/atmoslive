import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import ConfirmModal from '../components/ConfirmModal'
import api, { mensagemErro } from '../api'

const TIPOS = [
  { valor: 'grupo', rotulo: 'Grupo' },
  { valor: 'usuario', rotulo: 'Usuário' },
  { valor: 'organizacao', rotulo: 'Organização externa' },
]

const ROTULO_TIPO = Object.fromEntries(TIPOS.map(t => [t.valor, t.rotulo]))

/**
 * Matriz de distribuição: "documentos desta disciplina/tipo vão para este
 * destinatário". Critério vazio casa com tudo. Um projeto com matriz própria
 * NÃO soma a global — usa só a sua. A matriz sugere destinatários na GRD em
 * rascunho; quem decide o envio continua sendo o controle documental.
 */
export default function AdminDistribuicao() {
  const [projetos, setProjetos] = useState([])
  const [projetoId, setProjetoId] = useState('')
  const [matriz, setMatriz] = useState({ herdada: false, regras: [] })
  const [opcoes, setOpcoes] = useState({
    disciplinas: [], tipos: [], finalidades: [], usuarios: [], grupos: [], organizacoes: [],
  })
  const [excluindo, setExcluindo] = useState(null)
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  function flash(tipo, texto) {
    setMsg({ tipo, texto })
    setTimeout(() => setMsg({ tipo: '', texto: '' }), 6000)
  }

  useEffect(() => {
    api.get('/hierarquia/projetos').then(r => setProjetos(r.data)).catch(() => {})
    const lista = url => api.get(url).then(r => r.data).catch(() => [])
    Promise.all([
      lista('/taxonomias/disciplina/itens'),
      lista('/taxonomias/tipo_documental/itens'),
      lista('/taxonomias/finalidade/itens'),
      lista('/usuarios'),
      lista('/permissoes/grupos'),
      lista('/portal/organizacoes'),
    ]).then(([disciplinas, tipos, finalidades, usuarios, grupos, organizacoes]) =>
      setOpcoes({ disciplinas, tipos, finalidades, usuarios, grupos, organizacoes }))
  }, [])

  useEffect(() => { carregar() }, [projetoId])

  async function carregar() {
    try {
      const params = { efetiva: true, incluir_inativas: true }
      if (projetoId) params.projeto_id = projetoId
      const r = await api.get('/distribuicao/regras', { params })
      setMatriz(r.data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao carregar a matriz'))
    }
  }

  async function alternar(regra) {
    try {
      await api.put(`/distribuicao/regras/${regra.id}`, { ativo: !regra.ativo })
      await carregar()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao alterar a linha'))
    }
  }

  async function excluir() {
    const regra = excluindo
    setExcluindo(null)
    try {
      await api.delete(`/distribuicao/regras/${regra.id}`)
      await carregar()
      flash('success', 'Linha removida. GRDs já montadas não mudam.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao excluir a linha'))
    }
  }

  // Herdada = o projeto não tem matriz própria ativa e está vendo a global.
  // Editar uma linha global daqui alteraria todos os projetos, por isso ela
  // fica só leitura. Linhas próprias inativas continuam editáveis.
  const somenteLeitura = r => matriz.herdada && r.projeto_id === null

  return (
    <Layout>
      <h1 className="page-title">Matriz de distribuição</h1>
      <p className="muted">
        Cada linha diz para quem vão os documentos de uma disciplina e tipo.
        Critério vazio vale para todos. Grupos e organizações são resolvidos no
        momento da GRD — quem entrar no grupo depois passa a receber.
      </p>

      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      <div style={{ display: 'flex', gap: 10, margin: '12px 0' }}>
        <select
          className="input" value={projetoId} aria-label="Escopo da matriz"
          onChange={e => setProjetoId(e.target.value)}
        >
          <option value="">Matriz global</option>
          {projetos.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
        </select>
      </div>

      {matriz.herdada && (
        <div className="alert alert-info">
          Este projeto não tem matriz própria e usa a <strong>global</strong>,
          mostrada abaixo. Ao adicionar a primeira linha aqui, o projeto passa a
          usar <strong>só</strong> a matriz dele — as linhas globais deixam de
          valer para este projeto.
        </div>
      )}

      <NovaLinha projetoId={projetoId} opcoes={opcoes} flash={flash} onCriada={carregar} />

      <table className="table">
        <thead>
          <tr>
            <th>Disciplina</th>
            <th>Tipo documental</th>
            <th>Destinatário</th>
            <th>Finalidade</th>
            <th>Pessoas</th>
            <th>Situação</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {matriz.regras.map(r => (
            <tr key={r.id} style={r.ativo ? undefined : { opacity: 0.55 }}>
              <td>{r.disciplina || <span className="muted">qualquer</span>}</td>
              <td>{r.tipo_documental || <span className="muted">qualquer</span>}</td>
              <td>
                <span className="badge badge-gray">{ROTULO_TIPO[r.destinatario_tipo]}</span>{' '}
                <strong>{r.destinatario || `#${r.destinatario_id} (removido)`}</strong>
              </td>
              <td className="muted">{r.finalidade || '—'}</td>
              <td>
                {r.total_usuarios === 0
                  ? <span style={{ color: 'rgb(var(--c-perigo))' }} title="Esta linha não entrega a ninguém">0</span>
                  : r.total_usuarios}
              </td>
              <td>
                <span className={`badge ${r.ativo ? 'badge-green' : 'badge-gray'}`}>
                  {r.ativo ? 'ativa' : 'inativa'}
                </span>
              </td>
              <td style={{ whiteSpace: 'nowrap' }}>
                {somenteLeitura(r)
                  ? <span className="muted">global</span>
                  : (
                  <>
                    <button className="btn btn-secondary btn-sm" onClick={() => alternar(r)}>
                      {r.ativo ? 'Desativar' : 'Reativar'}
                    </button>{' '}
                    <button className="btn btn-danger btn-sm" onClick={() => setExcluindo(r)}
                            aria-label={`Excluir linha de ${r.destinatario}`}>
                      Excluir
                    </button>
                  </>
                )}
              </td>
            </tr>
          ))}
          {matriz.regras.length === 0 && (
            <tr><td colSpan={7} className="muted">
              Matriz vazia. Sem ela, os destinatários da GRD são escolhidos à mão.
            </td></tr>
          )}
        </tbody>
      </table>

      {excluindo && (
        <ConfirmModal
          title="Excluir linha da matriz"
          message={`Deixar de distribuir para ${excluindo.destinatario}? GRDs já montadas não são alteradas.`}
          onConfirm={excluir}
          onCancel={() => setExcluindo(null)}
        />
      )}
    </Layout>
  )
}

function NovaLinha({ projetoId, opcoes, flash, onCriada }) {
  const vazio = {
    disciplina_id: '', tipo_documental_id: '', destinatario_tipo: 'grupo',
    destinatario_id: '', finalidade_id: '',
  }
  const [form, setForm] = useState(vazio)

  const alvos = {
    grupo: opcoes.grupos.map(g => ({ id: g.id, nome: g.nome })),
    usuario: opcoes.usuarios.map(u => ({ id: u.id, nome: u.username })),
    organizacao: opcoes.organizacoes.map(o => ({ id: o.id, nome: o.nome })),
  }[form.destinatario_tipo]

  function campo(nome) {
    return e => setForm({ ...form, [nome]: e.target.value })
  }

  const numero = v => (v === '' ? null : Number(v))

  async function adicionar(e) {
    e.preventDefault()
    try {
      await api.post('/distribuicao/regras', {
        projeto_id: numero(projetoId),
        disciplina_id: numero(form.disciplina_id),
        tipo_documental_id: numero(form.tipo_documental_id),
        destinatario_tipo: form.destinatario_tipo,
        destinatario_id: Number(form.destinatario_id),
        finalidade_id: numero(form.finalidade_id),
      })
      setForm({ ...vazio, destinatario_tipo: form.destinatario_tipo })
      await onCriada()
      flash('success', 'Linha adicionada à matriz.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao adicionar a linha'))
    }
  }

  return (
    <form className="card" onSubmit={adicionar}
          style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginBottom: 16 }}>
      <select className="input" aria-label="Disciplina" value={form.disciplina_id}
              onChange={campo('disciplina_id')}>
        <option value="">Qualquer disciplina</option>
        {opcoes.disciplinas.map(d => <option key={d.id} value={d.id}>{d.caminho || d.nome}</option>)}
      </select>
      <select className="input" aria-label="Tipo documental" value={form.tipo_documental_id}
              onChange={campo('tipo_documental_id')}>
        <option value="">Qualquer tipo</option>
        {opcoes.tipos.map(t => <option key={t.id} value={t.id}>{t.nome}</option>)}
      </select>
      <select className="input" aria-label="Tipo de destinatário" value={form.destinatario_tipo}
              onChange={e => setForm({ ...form, destinatario_tipo: e.target.value, destinatario_id: '' })}>
        {TIPOS.map(t => <option key={t.valor} value={t.valor}>{t.rotulo}</option>)}
      </select>
      <select className="input" required aria-label="Destinatário" value={form.destinatario_id}
              onChange={campo('destinatario_id')}>
        <option value="">Destinatário…</option>
        {alvos.map(a => <option key={a.id} value={a.id}>{a.nome}</option>)}
      </select>
      <select className="input" aria-label="Finalidade" value={form.finalidade_id}
              onChange={campo('finalidade_id')}>
        <option value="">Finalidade (opcional)</option>
        {opcoes.finalidades.map(f => <option key={f.id} value={f.id}>{f.nome}</option>)}
      </select>
      <button className="btn btn-primary" type="submit">Adicionar</button>
    </form>
  )
}
