import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import ConfirmModal from '../components/ConfirmModal'
import api, { mensagemErro } from '../api'

const TIPOS = [
  { valor: 'fornecedor', rotulo: 'Fornecedor' },
  { valor: 'cliente', rotulo: 'Cliente' },
]

export default function AdminPortal() {
  const [organizacoes, setOrganizacoes] = useState([])
  const [selecionada, setSelecionada] = useState(null)
  const [msg, setMsg] = useState({ tipo: '', texto: '' })
  const [form, setForm] = useState({ nome: '', tipo: 'fornecedor', documento: '', contato_email: '' })
  const [confirmDel, setConfirmDel] = useState(null)

  function flash(tipo, texto) {
    setMsg({ tipo, texto })
    setTimeout(() => setMsg({ tipo: '', texto: '' }), 5000)
  }

  useEffect(() => { carregar() }, [])

  async function carregar() {
    try { setOrganizacoes((await api.get('/portal/organizacoes')).data) }
    catch (err) { flash('error', mensagemErro(err, 'Erro ao carregar organizações')) }
  }

  async function criar(e) {
    e.preventDefault()
    try {
      await api.post('/portal/organizacoes', {
        nome: form.nome,
        tipo: form.tipo,
        documento: form.documento || null,
        contato_email: form.contato_email || null,
      })
      setForm({ nome: '', tipo: 'fornecedor', documento: '', contato_email: '' })
      await carregar()
      flash('success', 'Organização criada.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao criar organização'))
    }
  }

  async function alternarAtivo(org) {
    try {
      await api.put(`/portal/organizacoes/${org.id}`, { ativo: !org.ativo })
      await carregar()
      flash('success', org.ativo
        ? 'Organização desativada. Os acessos dela param de valer na próxima requisição.'
        : 'Organização reativada.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao alterar organização'))
    }
  }

  async function excluir(org) {
    try {
      await api.delete(`/portal/organizacoes/${org.id}`)
      if (selecionada?.id === org.id) setSelecionada(null)
      await carregar()
      flash('success', 'Organização excluída.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao excluir organização'))
    } finally {
      setConfirmDel(null)
    }
  }

  return (
    <Layout>
      <h1 className="page-title">Acesso externo</h1>
      <p className="muted">
        Fornecedores e clientes enxergam apenas os projetos liberados aqui —
        nenhuma permissão, nem global, tira um usuário externo desse limite.
      </p>

      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      <section className="card" style={{ marginBottom: 20 }}>
        <h2 className="section-title">Nova organização</h2>
        <form onSubmit={criar} className="form-row" style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          <input
            className="input" placeholder="Nome" required
            value={form.nome} onChange={e => setForm({ ...form, nome: e.target.value })}
          />
          <select
            className="input" value={form.tipo}
            onChange={e => setForm({ ...form, tipo: e.target.value })}
          >
            {TIPOS.map(t => <option key={t.valor} value={t.valor}>{t.rotulo}</option>)}
          </select>
          <input
            className="input" placeholder="CNPJ (opcional)"
            value={form.documento} onChange={e => setForm({ ...form, documento: e.target.value })}
          />
          <input
            className="input" type="email" placeholder="E-mail de contato (opcional)"
            value={form.contato_email}
            onChange={e => setForm({ ...form, contato_email: e.target.value })}
          />
          <button className="btn btn-primary" type="submit">Criar</button>
        </form>
      </section>

      <table className="table">
        <thead>
          <tr>
            <th>Organização</th>
            <th>Tipo</th>
            <th>Projetos</th>
            <th>Usuários</th>
            <th>Situação</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {organizacoes.map(org => (
            <tr key={org.id}>
              <td><strong>{org.nome}</strong></td>
              <td>{TIPOS.find(t => t.valor === org.tipo)?.rotulo || org.tipo}</td>
              <td>{org.total_projetos}</td>
              <td>{org.total_usuarios}</td>
              <td>
                <span className={`badge ${org.ativo ? 'badge-ok' : 'badge-off'}`}>
                  {org.ativo ? 'Ativa' : 'Desativada'}
                </span>
              </td>
              <td style={{ whiteSpace: 'nowrap' }}>
                <button className="btn btn-secondary btn-sm"
                        onClick={() => setSelecionada(selecionada?.id === org.id ? null : org)}>
                  {selecionada?.id === org.id ? 'Fechar' : 'Gerir'}
                </button>{' '}
                <button className="btn btn-secondary btn-sm" onClick={() => alternarAtivo(org)}>
                  {org.ativo ? 'Desativar' : 'Reativar'}
                </button>{' '}
                <button className="btn btn-danger btn-sm" onClick={() => setConfirmDel(org)}>
                  Excluir
                </button>
              </td>
            </tr>
          ))}
          {organizacoes.length === 0 && (
            <tr><td colSpan={6} className="muted">Nenhuma organização externa cadastrada.</td></tr>
          )}
        </tbody>
      </table>

      {selecionada && (
        <Detalhe org={selecionada} flash={flash} aoMudar={carregar} />
      )}

      {confirmDel && (
        <ConfirmModal
          title="Excluir organização"
          message={`Excluir "${confirmDel.nome}"? Organizações com usuários não podem ser excluídas — desative-a.`}
          onConfirm={() => excluir(confirmDel)}
          onCancel={() => setConfirmDel(null)}
        />
      )}
    </Layout>
  )
}

// ────────────────────────── acessos e usuários ──────────────────────────

function Detalhe({ org, flash, aoMudar }) {
  const [acessos, setAcessos] = useState([])
  const [usuarios, setUsuarios] = useState([])
  const [projetos, setProjetos] = useState([])
  const [perfis, setPerfis] = useState([])
  const [novoAcesso, setNovoAcesso] = useState({ projeto_id: '', perfil_id: '' })
  const [novoUsuario, setNovoUsuario] = useState({ username: '', email: '', password: '' })

  useEffect(() => {
    recarregar()
    api.get('/hierarquia/projetos').then(r => setProjetos(r.data)).catch(() => {})
    api.get('/permissoes/perfis').then(r => setPerfis(r.data)).catch(() => {})
  }, [org.id])

  async function recarregar() {
    try {
      const [a, u] = await Promise.all([
        api.get(`/portal/organizacoes/${org.id}/acessos`),
        api.get(`/portal/organizacoes/${org.id}/usuarios`),
      ])
      setAcessos(a.data)
      setUsuarios(u.data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao carregar a organização'))
    }
  }

  async function liberar(e) {
    e.preventDefault()
    try {
      await api.post(`/portal/organizacoes/${org.id}/acessos`, {
        projeto_id: Number(novoAcesso.projeto_id),
        perfil_id: novoAcesso.perfil_id ? Number(novoAcesso.perfil_id) : null,
        ativo: true,
      })
      setNovoAcesso({ projeto_id: '', perfil_id: '' })
      await recarregar()
      await aoMudar()
      flash('success', 'Projeto liberado.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao liberar projeto'))
    }
  }

  async function revogar(acesso) {
    try {
      await api.delete(`/portal/organizacoes/${org.id}/acessos/${acesso.id}`)
      await recarregar()
      await aoMudar()
      flash('success', 'Acesso revogado. O registro fica no histórico.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao revogar acesso'))
    }
  }

  async function criarUsuario(e) {
    e.preventDefault()
    try {
      await api.post(`/portal/organizacoes/${org.id}/usuarios`, novoUsuario)
      setNovoUsuario({ username: '', email: '', password: '' })
      await recarregar()
      await aoMudar()
      flash('success', 'Usuário externo criado.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao criar usuário'))
    }
  }

  async function desvincular(u) {
    try {
      await api.delete(`/portal/organizacoes/${org.id}/usuarios/${u.id}`)
      await recarregar()
      await aoMudar()
      flash('success', 'Usuário desvinculado e desativado.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao desvincular usuário'))
    }
  }

  return (
    <section className="card" style={{ marginTop: 20 }}>
      <h2 className="section-title">{org.nome}</h2>

      <h3 style={{ marginTop: 12 }}>Projetos liberados</h3>
      <form onSubmit={liberar} style={{ display: 'flex', gap: 10, flexWrap: 'wrap', margin: '10px 0' }}>
        <select
          className="input" required value={novoAcesso.projeto_id}
          onChange={e => setNovoAcesso({ ...novoAcesso, projeto_id: e.target.value })}
        >
          <option value="">Projeto…</option>
          {projetos.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
        </select>
        <select
          className="input" value={novoAcesso.perfil_id}
          onChange={e => setNovoAcesso({ ...novoAcesso, perfil_id: e.target.value })}
        >
          {/* Vazio = perfil padrão do tipo da organização. */}
          <option value="">Perfil padrão ({org.tipo})</option>
          {perfis.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
        </select>
        <button className="btn btn-primary" type="submit">Liberar</button>
      </form>
      <p className="muted" style={{ fontSize: 13 }}>
        O perfil vale <strong>naquele projeto</strong>: o mesmo cliente pode ter
        consulta num contrato e aprovação noutro.
      </p>

      <table className="table">
        <thead>
          <tr><th>Projeto</th><th>Perfil</th><th>Situação</th><th></th></tr>
        </thead>
        <tbody>
          {acessos.map(a => (
            <tr key={a.id}>
              <td>{a.projeto_nome}</td>
              <td>{a.perfil_nome || <span className="muted">padrão ({org.tipo})</span>}</td>
              <td>
                <span className={`badge ${a.ativo ? 'badge-ok' : 'badge-off'}`}>
                  {a.ativo ? 'Ativo' : 'Revogado'}
                </span>
              </td>
              <td>
                {a.ativo && (
                  <button className="btn btn-secondary btn-sm" onClick={() => revogar(a)}>
                    Revogar
                  </button>
                )}
              </td>
            </tr>
          ))}
          {acessos.length === 0 && (
            <tr><td colSpan={4} className="muted">Nenhum projeto liberado.</td></tr>
          )}
        </tbody>
      </table>

      <h3 style={{ marginTop: 22 }}>Usuários</h3>
      <form onSubmit={criarUsuario} style={{ display: 'flex', gap: 10, flexWrap: 'wrap', margin: '10px 0' }}>
        <input
          className="input" placeholder="Usuário" required minLength={3}
          value={novoUsuario.username}
          onChange={e => setNovoUsuario({ ...novoUsuario, username: e.target.value })}
        />
        <input
          className="input" type="email" placeholder="E-mail" required
          value={novoUsuario.email}
          onChange={e => setNovoUsuario({ ...novoUsuario, email: e.target.value })}
        />
        <input
          className="input" type="password" placeholder="Senha inicial" required minLength={8}
          value={novoUsuario.password}
          onChange={e => setNovoUsuario({ ...novoUsuario, password: e.target.value })}
        />
        <button className="btn btn-primary" type="submit">Criar</button>
      </form>

      <table className="table">
        <thead>
          <tr><th>Usuário</th><th>E-mail</th><th>Situação</th><th></th></tr>
        </thead>
        <tbody>
          {usuarios.map(u => (
            <tr key={u.id}>
              <td>{u.username}</td>
              <td>{u.email}</td>
              <td>
                <span className={`badge ${u.is_active ? 'badge-ok' : 'badge-off'}`}>
                  {u.is_active ? 'Ativo' : 'Inativo'}
                </span>
              </td>
              <td>
                <button className="btn btn-secondary btn-sm" onClick={() => desvincular(u)}>
                  Desvincular
                </button>
              </td>
            </tr>
          ))}
          {usuarios.length === 0 && (
            <tr><td colSpan={4} className="muted">Nenhum usuário externo.</td></tr>
          )}
        </tbody>
      </table>
    </section>
  )
}
