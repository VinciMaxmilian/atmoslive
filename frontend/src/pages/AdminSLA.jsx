import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import api, { mensagemErro } from '../api'

const DESTINOS = [
  { valor: 'responsavel_atividade', rotulo: 'Quem detém a atividade' },
  { valor: 'responsavel_documento', rotulo: 'Responsável pelo documento' },
  { valor: 'usuario', rotulo: 'Usuário específico' },
  { valor: 'grupo', rotulo: 'Grupo' },
  { valor: 'perfil', rotulo: 'Perfil' },
]

const PRECISA_ALVO = { usuario: 'usuario_id', grupo: 'grupo_id', perfil: 'perfil_id' }

export default function AdminSLA() {
  const [atividades, setAtividades] = useState([])
  const [fluxos, setFluxos] = useState([])
  const [aberta, setAberta] = useState(null)
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  function flash(tipo, texto) {
    setMsg({ tipo, texto })
    setTimeout(() => setMsg({ tipo: '', texto: '' }), 5000)
  }

  useEffect(() => { carregar() }, [])

  async function carregar() {
    try {
      const [a, f] = await Promise.all([
        api.get('/workflow/atividades'),
        api.get('/workflow/fluxos'),
      ])
      setAtividades(a.data)
      setFluxos(f.data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao carregar atividades'))
    }
  }

  async function salvarPrazo(ativ, campos) {
    try {
      await api.put(`/workflow/atividades/${ativ.id}`, campos)
      await carregar()
      flash('success', 'Prazo atualizado.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao salvar o prazo'))
    }
  }

  const nomeFluxo = id => fluxos.find(f => f.id === id)?.nome || id

  return (
    <Layout>
      <h1 className="page-title">Prazos e escalonamento</h1>
      <p className="muted">
        O prazo é contado em horas pelo calendário da atividade. O escalonamento
        é uma escala: cada degrau avisa <strong>uma vez</strong>, depois de tantas
        horas <em>de atraso</em>. Sem degrau configurado, nada é notificado — o
        documento apenas aparece como atrasado nas tarefas.
      </p>

      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      <table className="table">
        <thead>
          <tr>
            <th>Fluxo</th>
            <th>Atividade</th>
            <th>Prazo (h)</th>
            <th>Avisar antes (h)</th>
            <th>Degraus</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {atividades.map(a => (
            <LinhaAtividade
              key={a.id} ativ={a} fluxo={nomeFluxo(a.fluxo_id)}
              onSalvar={salvarPrazo}
              aberta={aberta === a.id}
              onAlternar={() => setAberta(aberta === a.id ? null : a.id)}
            />
          ))}
          {atividades.length === 0 && (
            <tr><td colSpan={6} className="muted">Nenhuma atividade configurada.</td></tr>
          )}
        </tbody>
      </table>

      {aberta && (
        <Degraus
          atividade={atividades.find(a => a.id === aberta)}
          flash={flash}
        />
      )}
    </Layout>
  )
}

function LinhaAtividade({ ativ, fluxo, onSalvar, aberta, onAlternar }) {
  const [prazo, setPrazo] = useState(ativ.prazo_horas ?? '')
  const [aviso, setAviso] = useState(ativ.aviso_antecedencia_horas ?? '')

  useEffect(() => {
    setPrazo(ativ.prazo_horas ?? '')
    setAviso(ativ.aviso_antecedencia_horas ?? '')
  }, [ativ.prazo_horas, ativ.aviso_antecedencia_horas])

  return (
    <tr>
      <td className="muted">{fluxo}</td>
      <td><strong>{ativ.nome}</strong></td>
      <td>
        <input
          className="input" type="number" min={1} style={{ width: 90 }}
          value={prazo} onChange={e => setPrazo(e.target.value)}
          aria-label={`Prazo de ${ativ.nome}`}
        />
      </td>
      <td>
        <input
          className="input" type="number" min={1} style={{ width: 90 }}
          value={aviso} onChange={e => setAviso(e.target.value)}
          aria-label={`Aviso antecipado de ${ativ.nome}`}
        />
      </td>
      <td>
        {ativ.prazo_horas
          ? <button className="btn btn-secondary btn-sm" onClick={onAlternar}>
              {aberta ? 'Fechar' : 'Configurar'}
            </button>
          : <span className="muted">defina um prazo</span>}
      </td>
      <td>
        <button
          className="btn btn-primary btn-sm"
          onClick={() => onSalvar(ativ, {
            prazo_horas: prazo === '' ? null : Number(prazo),
            aviso_antecedencia_horas: aviso === '' ? null : Number(aviso),
          })}
        >
          Salvar
        </button>
      </td>
    </tr>
  )
}

function Degraus({ atividade, flash }) {
  const [degraus, setDegraus] = useState([])
  const [usuarios, setUsuarios] = useState([])
  const [grupos, setGrupos] = useState([])
  const [perfis, setPerfis] = useState([])
  const [form, setForm] = useState({ apos_horas: '', destino: 'responsavel_atividade', alvo: '' })

  useEffect(() => {
    recarregar()
    api.get('/usuarios').then(r => setUsuarios(r.data)).catch(() => {})
    api.get('/permissoes/grupos').then(r => setGrupos(r.data)).catch(() => {})
    api.get('/permissoes/perfis').then(r => setPerfis(r.data)).catch(() => {})
  }, [atividade.id])

  async function recarregar() {
    try {
      const r = await api.get(`/workflow/atividades/${atividade.id}/escalonamentos`)
      setDegraus(r.data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao carregar os degraus'))
    }
  }

  async function adicionar(e) {
    e.preventDefault()
    const campoAlvo = PRECISA_ALVO[form.destino]
    try {
      await api.post(`/workflow/atividades/${atividade.id}/escalonamentos`, {
        apos_horas: Number(form.apos_horas),
        destino: form.destino,
        ...(campoAlvo ? { [campoAlvo]: Number(form.alvo) } : {}),
        ativo: true,
      })
      setForm({ apos_horas: '', destino: 'responsavel_atividade', alvo: '' })
      await recarregar()
      flash('success', 'Degrau salvo.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao salvar o degrau'))
    }
  }

  async function remover(d) {
    try {
      await api.delete(`/workflow/escalonamentos/${d.id}`)
      await recarregar()
      flash('success', 'Degrau removido.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao remover o degrau'))
    }
  }

  const opcoesAlvo = { usuario: usuarios, grupo: grupos, perfil: perfis }[form.destino] || []
  const rotuloAlvo = o => o.username || o.nome

  return (
    <section className="card" style={{ marginTop: 20 }}>
      <h2 className="section-title">Escalonamento — {atividade.nome}</h2>

      <form onSubmit={adicionar} style={{ display: 'flex', gap: 10, flexWrap: 'wrap', margin: '10px 0' }}>
        <input
          className="input" type="number" min={0} required placeholder="Horas de atraso"
          value={form.apos_horas}
          onChange={e => setForm({ ...form, apos_horas: e.target.value })}
          aria-label="Horas de atraso"
        />
        <select
          className="input" value={form.destino}
          onChange={e => setForm({ ...form, destino: e.target.value, alvo: '' })}
          aria-label="Destino do aviso"
        >
          {DESTINOS.map(d => <option key={d.valor} value={d.valor}>{d.rotulo}</option>)}
        </select>
        {PRECISA_ALVO[form.destino] && (
          <select
            className="input" required value={form.alvo}
            onChange={e => setForm({ ...form, alvo: e.target.value })}
            aria-label="Quem recebe"
          >
            <option value="">Escolha…</option>
            {opcoesAlvo.map(o => <option key={o.id} value={o.id}>{rotuloAlvo(o)}</option>)}
          </select>
        )}
        <button className="btn btn-primary" type="submit">Adicionar degrau</button>
      </form>

      <p className="muted" style={{ fontSize: 13 }}>
        Zero hora significa “assim que vencer”. Redefinir o mesmo número de horas
        substitui o degrau existente.
      </p>

      <table className="table">
        <thead>
          <tr><th>Após</th><th>Avisa</th><th></th></tr>
        </thead>
        <tbody>
          {degraus.map((d, i) => (
            <tr key={d.id}>
              <td>
                <strong>{d.apos_horas}h</strong> de atraso
                <span className="muted"> (degrau {i + 1})</span>
              </td>
              <td>{DESTINOS.find(x => x.valor === d.destino)?.rotulo || d.destino}</td>
              <td>
                <button className="btn btn-danger btn-sm" onClick={() => remover(d)}>
                  Remover
                </button>
              </td>
            </tr>
          ))}
          {degraus.length === 0 && (
            <tr>
              <td colSpan={3} className="muted">
                Nenhum degrau. O atraso não será notificado a ninguém.
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </section>
  )
}
