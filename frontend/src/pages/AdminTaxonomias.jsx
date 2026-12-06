import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import ConfirmModal from '../components/ConfirmModal'
import api, { mensagemErro } from '../api'

/** Achata a árvore para um select, indentando pelo nível. */
function achatar(nos, nivel = 0, saida = []) {
  for (const no of nos) {
    saida.push({ ...no, nivel })
    if (no.filhos?.length) achatar(no.filhos, nivel + 1, saida)
  }
  return saida
}

export default function AdminTaxonomias() {
  const [taxonomias, setTaxonomias] = useState([])
  const [slug, setSlug] = useState('')
  const [arvore, setArvore] = useState([])
  const [msg, setMsg] = useState({ tipo: '', texto: '' })
  const [incluirInativos, setIncluirInativos] = useState(false)
  const [novoItem, setNovoItem] = useState({ codigo: '', nome: '', parent_id: '' })
  const [novaTax, setNovaTax] = useState({ slug: '', nome: '', hierarquica: false })
  const [confirmDel, setConfirmDel] = useState(null)

  useEffect(() => { carregarTaxonomias() }, [])
  useEffect(() => { if (slug) carregarItens() }, [slug, incluirInativos])

  function flash(tipo, texto) {
    setMsg({ tipo, texto })
    setTimeout(() => setMsg({ tipo: '', texto: '' }), 4000)
  }

  async function carregarTaxonomias() {
    try {
      const r = await api.get('/taxonomias')
      setTaxonomias(r.data)
      if (!slug && r.data.length) setSlug(r.data[0].slug)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao carregar taxonomias'))
    }
  }

  async function carregarItens() {
    try {
      // A árvore já vem aninhada do backend — evita N requisições para montar.
      const r = await api.get(`/taxonomias/${slug}/arvore`)
      setArvore(r.data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao carregar itens'))
    }
  }

  const atual = taxonomias.find(t => t.slug === slug)
  const planos = achatar(arvore).filter(i => incluirInativos || i.ativo)

  async function criarTaxonomia(e) {
    e.preventDefault()
    try {
      await api.post('/taxonomias', {
        slug: novaTax.slug, nome: novaTax.nome, hierarquica: novaTax.hierarquica,
      })
      setNovaTax({ slug: '', nome: '', hierarquica: false })
      await carregarTaxonomias()
      flash('success', 'Taxonomia criada.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao criar taxonomia'))
    }
  }

  async function criarItem(e) {
    e.preventDefault()
    try {
      await api.post(`/taxonomias/${slug}/itens`, {
        codigo: novoItem.codigo,
        nome: novoItem.nome,
        parent_id: novoItem.parent_id ? Number(novoItem.parent_id) : null,
      })
      setNovoItem({ codigo: '', nome: '', parent_id: '' })
      await carregarItens()
      await carregarTaxonomias()
      flash('success', 'Item criado.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao criar item'))
    }
  }

  async function alternarAtivo(item) {
    try {
      await api.put(`/taxonomias/itens/${item.id}`, { ativo: !item.ativo })
      await carregarItens()
      await carregarTaxonomias()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao alterar o item'))
    }
  }

  async function excluirItem() {
    try {
      await api.delete(`/taxonomias/itens/${confirmDel.id}`)
      flash('success', 'Item excluído.')
      await carregarItens()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao excluir'))
    } finally {
      setConfirmDel(null)
    }
  }

  return (
    <Layout>
      <h1 className="page-title">Taxonomias</h1>
      <p className="muted">
        Classificações configuráveis — disciplina, tipo documental, categoria.
        Criar ou renomear não exige alteração no sistema.
      </p>

      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      <form className="card form-inline" onSubmit={criarTaxonomia}>
        <input placeholder="slug (ex.: fase_obra)" value={novaTax.slug}
               onChange={e => setNovaTax(t => ({ ...t, slug: e.target.value }))} required />
        <input placeholder="Nome exibido" value={novaTax.nome}
               onChange={e => setNovaTax(t => ({ ...t, nome: e.target.value }))} required />
        <label className="perm-check">
          <input type="checkbox" checked={novaTax.hierarquica}
                 onChange={e => setNovaTax(t => ({ ...t, hierarquica: e.target.checked }))} />
          Hierárquica
        </label>
        <button className="btn btn-primary">Nova taxonomia</button>
      </form>

      <div className="card form-inline">
        <select value={slug} onChange={e => setSlug(e.target.value)}>
          {taxonomias.map(t => (
            <option key={t.slug} value={t.slug}>
              {t.nome} ({t.total_itens})
            </option>
          ))}
        </select>
        {atual?.sistema && <span className="badge badge-blue">sistema</span>}
        {atual?.hierarquica && <span className="badge badge-gray">hierárquica</span>}
        <label className="perm-check">
          <input type="checkbox" checked={incluirInativos}
                 onChange={e => setIncluirInativos(e.target.checked)} />
          Mostrar inativos
        </label>
      </div>

      {slug && (
        <form className="card form-inline" onSubmit={criarItem}>
          <input placeholder="Código (ex.: MEC)" value={novoItem.codigo}
                 onChange={e => setNovoItem(i => ({ ...i, codigo: e.target.value }))} required />
          <input placeholder="Nome" value={novoItem.nome}
                 onChange={e => setNovoItem(i => ({ ...i, nome: e.target.value }))} required />
          {atual?.hierarquica && (
            <select value={novoItem.parent_id}
                    onChange={e => setNovoItem(i => ({ ...i, parent_id: e.target.value }))}>
              <option value="">Sem pai (raiz)</option>
              {planos.map(i => (
                <option key={i.id} value={i.id}>
                  {' '.repeat(i.nivel * 3)}{i.nome}
                </option>
              ))}
            </select>
          )}
          <button className="btn btn-primary">Adicionar item</button>
        </form>
      )}

      <table className="table">
        <thead>
          <tr><th>Código</th><th>Nome</th><th>Situação</th><th></th></tr>
        </thead>
        <tbody>
          {planos.length === 0 && (
            <tr><td colSpan={4}><em>Nenhum item.</em></td></tr>
          )}
          {planos.map(item => (
            <tr key={item.id} className={item.ativo ? '' : 'linha-inativa'}>
              <td><code>{item.codigo}</code></td>
              <td style={{ paddingLeft: 12 + item.nivel * 20 }}>
                {item.nivel > 0 && <span className="muted">└ </span>}
                {item.nome}
              </td>
              <td>
                <span className={`badge ${item.ativo ? 'badge-green' : 'badge-gray'}`}>
                  {item.ativo ? 'ativo' : 'inativo'}
                </span>
              </td>
              <td>
                <button className="btn btn-secondary btn-sm"
                        onClick={() => alternarAtivo(item)}>
                  {item.ativo ? 'Desativar' : 'Reativar'}
                </button>
                <button className="btn btn-danger btn-sm"
                        onClick={() => setConfirmDel(item)}>
                  Excluir
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {confirmDel && (
        <ConfirmModal
          title={`Excluir "${confirmDel.nome}"?`}
          message="Só é possível excluir itens que nenhum documento usa. Se o item já foi usado, desative-o — o histórico precisa continuar legível."
          onCancel={() => setConfirmDel(null)}
          onConfirm={excluirItem}
        />
      )}
    </Layout>
  )
}
