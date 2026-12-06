import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import GlassTabs from '../components/GlassTabs'
import { Aviso, Campo, Carregando, formatarData, formatarMoeda, useAviso, useDados } from '../components/atmos/ui'
import api from '../api'
import { invalidarPlataforma, usePlataforma } from '../lib/plataforma'

const ABAS = [
  { key: 'plano', label: 'Plano' },
  { key: 'organizacao', label: 'Organização' },
  { key: 'rotulos', label: 'Rótulos' },
  { key: 'uso', label: 'Uso e fatura' },
  { key: 'licenca', label: 'Licença' },
]

const NOMES_MODULO = { pessoas: 'Pessoas', documentos: 'Documentos', atendimento: 'Atendimento', comercial: 'Comercial' }

const ROTULOS = [
  ['pessoa', 'Pessoa'], ['unidade', 'Unidade'], ['grupo', 'Grupo'], ['encontro', 'Encontro'],
  ['categoria', 'Categoria (vínculo)'], ['curso', 'Curso'], ['turma', 'Turma'],
  ['contribuicao', 'Lançamento financeiro'], ['comunicado', 'Comunicado'],
  ['responsavel', 'Responsável'], ['conversa', 'Conversa'], ['equipe', 'Equipe'],
]

export default function AdminPlataforma() {
  const [aba, setAba] = useState('plano')
  const { aviso, ok, erro } = useAviso()
  return (
    <Layout>
      <h1 className="page-title">Plano e organização</h1>
      <p className="muted">Uma plataforma, um login: o plano define os módulos e a IA desta instalação.</p>
      <Aviso aviso={aviso} />
      <GlassTabs tabs={ABAS} active={aba} onChange={setAba} />
      <div style={{ marginTop: 16 }}>
        {aba === 'plano' && <Planos ok={ok} erro={erro} />}
        {aba === 'organizacao' && <Organizacao ok={ok} erro={erro} />}
        {aba === 'rotulos' && <Rotulos ok={ok} erro={erro} />}
        {aba === 'uso' && <UsoFatura ok={ok} erro={erro} />}
        {aba === 'licenca' && <Licenca ok={ok} erro={erro} />}
      </div>
    </Layout>
  )
}

function Planos({ ok, erro }) {
  const plat = usePlataforma()
  const { dados: planos, recarregar, carregando } = useDados('/plataforma/planos')
  const [salvando, setSalvando] = useState(null)
  const livre = plat?.modo_livre

  async function escolher(chave) {
    setSalvando(chave)
    try {
      await api.put('/plataforma/plano', { plano: chave })
      invalidarPlataforma()
      await recarregar()
      ok('Plano alterado.')
    } catch (e) { erro(e, 'Erro ao trocar o plano') } finally { setSalvando(null) }
  }

  if (carregando && !planos) return <Carregando />
  return (
    <>
      {!livre && <div className="alert alert-info">Instalação licenciada: o plano vem da licença (aba Licença).</div>}
      <div className="grid-2" style={{ gap: 16 }}>
        {planos?.map(p => (
          <div key={p.chave} className="card" style={p.atual ? { boxShadow: '0 0 0 2px rgb(var(--c-accent))' } : undefined}>
            <div className="flex justify-between items-center">
              <span className="kicker">{p.chave === 'comercial' ? 'Plano para representantes' : `Nível ${p.nivel}`}</span>
              {p.atual && <span className="badge badge-blue">Plano atual</span>}
            </div>
            <h3 className="section-title" style={{ margin: '6px 0' }}>{p.nome}</h3>
            <p className="muted text-sm">{p.descricao}</p>
            <div className="chips" style={{ margin: '10px 0' }}>
              {p.modulos.map(m => <span key={m} className="chip">{NOMES_MODULO[m]}</span>)}
              {p.ia && <span className="chip chip-ativo">IA em tudo</span>}
            </div>
            <div className="flex justify-between items-center">
              <span className="muted text-sm">{Number(p.valor_mensal) > 0 ? `${formatarMoeda(p.valor_mensal)}/mês` : 'Preço a definir'}</span>
              {livre && !p.atual && (
                <button type="button" className={`btn btn-primary btn-sm${salvando === p.chave ? ' btn-loading' : ''}`}
                        disabled={!!salvando} onClick={() => escolher(p.chave)}>
                  Usar este plano
                </button>
              )}
            </div>
          </div>
        ))}
      </div>
      <IntegracoesDoPlano plat={plat} />
    </>
  )
}

function IntegracoesDoPlano({ plat }) {
  if (!plat) return null
  return (
    <div className="card" style={{ marginTop: 16 }}>
      <div className="section-title">Integrações entre módulos</div>
      <div className="table-wrap">
        <table>
          <thead><tr><th>Integração</th><th>Situação</th></tr></thead>
          <tbody>
            {plat.integracoes.map(i => (
              <tr key={i.chave}>
                <td><strong>{i.nome}</strong><div className="muted text-sm">{i.descricao}</div></td>
                <td>{i.ativa ? <span className="badge badge-green">Ativa</span>
                  : <span className="badge badge-gray">{i.motivo}</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function Organizacao({ ok, erro }) {
  const plat = usePlataforma()
  const [form, setForm] = useState(null)
  const [salvando, setSalvando] = useState(false)
  useEffect(() => { if (plat && !form) setForm({ ...plat.organizacao }) }, [plat, form])
  if (!form) return <Carregando />
  const mudar = campo => e => setForm(f => ({ ...f, [campo]: e.target.value }))

  async function salvar(e) {
    e.preventDefault()
    setSalvando(true)
    try {
      const { nome, documento, segmento, email_contato, telefone } = form
      await api.put('/plataforma/organizacao', { nome, documento: documento || null, segmento,
        email_contato: email_contato || null, telefone: telefone || null })
      invalidarPlataforma()
      ok('Organização salva.')
    } catch (err) { erro(err, 'Erro ao salvar') } finally { setSalvando(false) }
  }

  return (
    <form className="card" style={{ maxWidth: 720 }} onSubmit={salvar}>
      <div className="grid-2" style={{ gap: 14 }}>
        <Campo rotulo="Nome *"><input className="form-control" required value={form.nome || ''} onChange={mudar('nome')} /></Campo>
        <Campo rotulo="CNPJ/CPF"><input className="form-control" value={form.documento || ''} onChange={mudar('documento')} /></Campo>
        <Campo rotulo="Segmento" ajuda="Escolhe os nomes padrão (Colaborador, Membro, Aluno, Associado).">
          <select className="form-control" value={form.segmento} onChange={mudar('segmento')}>
            <option value="empresa">Empresa</option>
            <option value="igreja">Igreja</option>
            <option value="escola">Escola</option>
            <option value="associacao">Associação</option>
            <option value="outro">Outro</option>
          </select>
        </Campo>
        <Campo rotulo="E-mail de contato"><input className="form-control" type="email" value={form.email_contato || ''} onChange={mudar('email_contato')} /></Campo>
        <Campo rotulo="Telefone"><input className="form-control" value={form.telefone || ''} onChange={mudar('telefone')} /></Campo>
      </div>
      <button className={`btn btn-primary${salvando ? ' btn-loading' : ''}`} disabled={salvando} type="submit">Salvar</button>
    </form>
  )
}

function Rotulos({ ok, erro }) {
  const { dados, setDados, carregando } = useDados('/plataforma/rotulos')
  const [salvando, setSalvando] = useState(false)
  if (carregando && !dados) return <Carregando />

  function mudar(chave, campo, valor) {
    setDados(d => ({ ...d, [chave]: { ...d[chave], [campo]: valor } }))
  }
  async function salvar(e) {
    e.preventDefault()
    setSalvando(true)
    try {
      const r = await api.put('/plataforma/rotulos', dados)
      setDados(r.data)
      invalidarPlataforma()
      ok('Rótulos salvos.')
    } catch (err) { erro(err, 'Erro ao salvar') } finally { setSalvando(false) }
  }
  async function restaurar() {
    try {
      const r = await api.delete('/plataforma/rotulos')
      setDados(r.data)
      invalidarPlataforma()
      ok('Rótulos do segmento restaurados.')
    } catch (err) { erro(err) }
  }

  return (
    <form className="card" onSubmit={salvar}>
      <p className="muted text-sm">Como a sua organização chama cada coisa. Aparece nos menus e nas telas.</p>
      <div className="table-wrap">
        <table>
          <thead><tr><th>Conceito</th><th>Singular</th><th>Plural</th></tr></thead>
          <tbody>
            {ROTULOS.map(([chave, nome]) => (
              <tr key={chave}>
                <td>{nome}</td>
                <td><input className="form-control" aria-label={`${nome} — singular`} value={dados?.[chave]?.singular || ''}
                           onChange={e => mudar(chave, 'singular', e.target.value)} /></td>
                <td><input className="form-control" aria-label={`${nome} — plural`} value={dados?.[chave]?.plural || ''}
                           onChange={e => mudar(chave, 'plural', e.target.value)} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex gap-2" style={{ marginTop: 12 }}>
        <button className={`btn btn-primary${salvando ? ' btn-loading' : ''}`} disabled={salvando} type="submit">Salvar</button>
        <button className="btn btn-secondary" type="button" onClick={restaurar}>Restaurar padrão do segmento</button>
      </div>
    </form>
  )
}

function UsoFatura({ ok, erro }) {
  const plat = usePlataforma()
  const uso = useDados('/plataforma/uso')
  const fatura = useDados('/plataforma/fatura')
  const precos = useDados('/plataforma/precos')
  const [edit, setEdit] = useState(null)

  useEffect(() => { if (precos.dados && !edit) setEdit(JSON.parse(JSON.stringify(precos.dados))) }, [precos.dados, edit])

  async function salvarPrecos(e) {
    e.preventDefault()
    try {
      for (const [plano, valor] of Object.entries(edit.planos)) {
        await api.put(`/plataforma/precos/planos/${plano}`, { valor_mensal: valor || 0 })
      }
      for (const [modulo, p] of Object.entries(edit.modulos)) {
        await api.put(`/plataforma/precos/modulos/${modulo}`, { valor_unidade: p.valor_unidade || 0, franquia: Number(p.franquia) || 0 })
      }
      await Promise.all([precos.recarregar(), fatura.recarregar()])
      ok('Preços salvos.')
    } catch (err) { erro(err, 'Erro ao salvar preços') }
  }

  const f = fatura.dados
  return (
    <>
      <div className="flex flex-wrap gap-3" style={{ marginBottom: 16 }}>
        {uso.dados?.map(u => (
          <div key={u.metrica} className="card" style={{ flex: '1 1 180px' }}>
            <div className="kicker">{u.nome}</div>
            <div style={{ fontSize: 28, fontWeight: 600 }}>{u.valor}</div>
            <div className="muted text-sm">{u.limite ? `limite da licença: ${u.limite}` : 'sem limite'}</div>
          </div>
        ))}
      </div>

      {f && (
        <div className="card" style={{ marginBottom: 16 }}>
          <div className="section-title">Fatura estimada — {f.competencia}</div>
          <div className="table-wrap">
            <table>
              <thead><tr><th>Item</th><th>Uso</th><th>Franquia</th><th>Excedente</th><th style={{ textAlign: 'right' }}>Valor</th></tr></thead>
              <tbody>
                <tr><td>Mensalidade do plano {f.plano}</td><td /><td /><td /><td style={{ textAlign: 'right' }}>{formatarMoeda(f.mensalidade)}</td></tr>
                {f.itens.map(i => (
                  <tr key={i.modulo}>
                    <td>{i.nome} <span className="muted text-sm">({i.metrica})</span></td>
                    <td>{i.quantidade}</td><td>{i.franquia}</td><td>{i.excedente}</td>
                    <td style={{ textAlign: 'right' }}>{formatarMoeda(i.valor)}</td>
                  </tr>
                ))}
                <tr><td colSpan={4}><strong>Total</strong></td><td style={{ textAlign: 'right' }}><strong>{formatarMoeda(f.total)}</strong></td></tr>
              </tbody>
            </table>
          </div>
        </div>
      )}

      {plat?.modo_livre && edit && (
        <form className="card" onSubmit={salvarPrecos}>
          <div className="section-title">Tabela de preços</div>
          <p className="muted text-sm">Proposta comercial: mensalidade por plano e excedente por módulo, na métrica com que ele cobra.</p>
          <div className="grid-2" style={{ gap: 14 }}>
            {Object.keys(edit.planos).map(plano => (
              <Campo key={plano} rotulo={`Mensalidade — ${plano}`}>
                <input className="form-control" type="number" min="0" step="0.01" value={edit.planos[plano]}
                       onChange={e => setEdit(x => ({ ...x, planos: { ...x.planos, [plano]: e.target.value } }))} />
              </Campo>
            ))}
            {Object.keys(edit.modulos).map(modulo => (
              <div key={modulo} className="flex gap-2">
                <Campo rotulo={`${NOMES_MODULO[modulo]} — franquia`}>
                  <input className="form-control" type="number" min="0" value={edit.modulos[modulo].franquia}
                         onChange={e => setEdit(x => ({ ...x, modulos: { ...x.modulos, [modulo]: { ...x.modulos[modulo], franquia: e.target.value } } }))} />
                </Campo>
                <Campo rotulo="valor por unidade excedente">
                  <input className="form-control" type="number" min="0" step="0.01" value={edit.modulos[modulo].valor_unidade}
                         onChange={e => setEdit(x => ({ ...x, modulos: { ...x.modulos, [modulo]: { ...x.modulos[modulo], valor_unidade: e.target.value } } }))} />
                </Campo>
              </div>
            ))}
          </div>
          <button className="btn btn-primary" type="submit">Salvar preços</button>
        </form>
      )}
    </>
  )
}

function Licenca({ ok, erro }) {
  const { dados, recarregar, carregando } = useDados('/plataforma/licenca')
  const [token, setToken] = useState('')
  const [salvando, setSalvando] = useState(false)
  if (carregando && !dados) return <Carregando />

  async function instalar(e) {
    e.preventDefault()
    setSalvando(true)
    try {
      await api.put('/plataforma/licenca', { token })
      setToken('')
      invalidarPlataforma()
      await recarregar()
      ok('Licença instalada.')
    } catch (err) { erro(err, 'Licença recusada') } finally { setSalvando(false) }
  }

  if (dados?.modo_livre) {
    return (
      <div className="card">
        <p><strong>Modo livre.</strong> Esta instalação não valida licença: o administrador escolhe o plano na aba Plano.</p>
        <p className="muted text-sm">Para exigir licença, configure <code>ATMOS_LICENCA_CHAVE_PUBLICA</code> no servidor.</p>
      </div>
    )
  }
  const l = dados?.licenca
  return (
    <>
      {dados?.erro && <div className="alert alert-error">{dados.erro}</div>}
      <div className="card" style={{ marginBottom: 16 }}>
        {l ? (
          <dl className="detalhe-grid">
            <dt>Organização</dt><dd>{l.organizacao}</dd>
            <dt>Plano</dt><dd>{l.plano}{l.ia ? ' (com IA)' : ''}</dd>
            <dt>Módulos</dt><dd>{l.modulos.map(m => NOMES_MODULO[m]).join(', ')}</dd>
            <dt>Limites</dt><dd>{Object.entries(l.limites).map(([k, v]) => `${k}: ${v}`).join(' · ') || 'sem limites'}</dd>
            <dt>Válida até</dt><dd>{formatarData(l.expira_em)}</dd>
          </dl>
        ) : <p>Nenhuma licença válida instalada. Só o núcleo (login, usuários, esta tela) funciona.</p>}
      </div>
      <form className="card" onSubmit={instalar}>
        <Campo rotulo="Token da licença">
          <textarea className="form-control" rows={4} required value={token} onChange={e => setToken(e.target.value)} />
        </Campo>
        <button className={`btn btn-primary${salvando ? ' btn-loading' : ''}`} disabled={salvando} type="submit">Instalar licença</button>
      </form>
    </>
  )
}
