import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import Layout from '../../components/Layout'
import Modal from '../../components/Modal'
import AcessoLote from '../../components/atmos/AcessoLote'
import { Aviso, formatarTelefone, useAviso, useDados } from '../../components/atmos/ui'
import api, { baixarDe, mensagemErro } from '../../api'
import { pode, rotulo, usePlataforma } from '../../lib/plataforma'
import { useAuth } from '../../contexts/AuthContext'

const SITUACOES = [['', 'Todas'], ['ativo', 'Ativos'], ['inativo', 'Inativos'], ['desligado', 'Desligados']]
const POR_PAGINA = 50

export default function PessoasLista() {
  const plat = usePlataforma()
  const [params, setParams] = useSearchParams()
  const [busca, setBusca] = useState(params.get('busca') || '')
  const filtros = {
    busca: params.get('busca') || undefined,
    situacao: params.get('situacao') ?? 'ativo',
    categoria_id: params.get('categoria_id') || undefined,
    unidade_id: params.get('unidade_id') || undefined,
    skip: Number(params.get('pagina') || 0) * POR_PAGINA,
    limit: POR_PAGINA,
  }
  const { dados, carregando, erro, recarregar } = useDados('/pessoas', filtros)
  const categorias = useDados('/pessoas/categorias').dados || []
  const unidades = useDados('/pessoas/unidades').dados || []
  const [importar, setImportar] = useState(false)
  const [lote, setLote] = useState(false)
  const { isAdmin } = useAuth()
  const { aviso, ok, erro: falha } = useAviso()
  const pagina = Number(params.get('pagina') || 0)

  useEffect(() => { setBusca(params.get('busca') || '') }, [params])

  function filtrar(chave, valor) {
    const p = new URLSearchParams(params)
    if (valor === '' || valor === undefined) { if (chave === 'situacao') p.set(chave, ''); else p.delete(chave) } else p.set(chave, valor)
    p.delete('pagina')
    setParams(p)
  }

  const plural = rotulo(plat, 'pessoa', true)
  return (
    <Layout>
      <div className="page-head">
        <h1 className="page-title">{plural}</h1>
        <div className="flex gap-2">
          <button className="btn btn-secondary btn-sm" type="button"
                  onClick={() => baixarDe('/pessoas/exportar.csv', 'pessoas.csv').catch(e => falha(e))}>Exportar CSV</button>
          {pode(plat, 'pessoas:editar') && <>
            <button className="btn btn-secondary btn-sm" type="button" onClick={() => setImportar(true)}>Importar planilha</button>
            {isAdmin && <button className="btn btn-secondary btn-sm" type="button" onClick={() => setLote(true)}>Dar acesso em lote</button>}
            <Link className="btn btn-primary btn-sm" to="/pessoas/nova">+ {rotulo(plat, 'pessoa')}</Link>
          </>}
        </div>
      </div>
      <Aviso aviso={aviso} />

      <div className="filter-bar card" style={{ marginBottom: 16 }}>
        <form className="flex gap-2 flex-wrap items-center" onSubmit={e => { e.preventDefault(); filtrar('busca', busca.trim()) }}>
          <input className="input" type="search" placeholder="Nome, CPF, telefone, e-mail, matrícula…" aria-label="Buscar"
                 value={busca} onChange={e => setBusca(e.target.value)} style={{ minWidth: 260, flex: 1 }} />
          <select className="input" aria-label="Situação" value={filtros.situacao} onChange={e => filtrar('situacao', e.target.value)}>
            {SITUACOES.map(([v, n]) => <option key={v} value={v}>{n}</option>)}
          </select>
          <select className="input" aria-label={rotulo(plat, 'categoria')} value={filtros.categoria_id || ''} onChange={e => filtrar('categoria_id', e.target.value)}>
            <option value="">{rotulo(plat, 'categoria', true)}: todas</option>
            {categorias.map(c => <option key={c.id} value={c.id}>{c.nome}</option>)}
          </select>
          <select className="input" aria-label={rotulo(plat, 'unidade')} value={filtros.unidade_id || ''} onChange={e => filtrar('unidade_id', e.target.value)}>
            <option value="">{rotulo(plat, 'unidade', true)}: todas</option>
            {unidades.map(u => <option key={u.id} value={u.id}>{u.nome}</option>)}
          </select>
          <button className="btn btn-secondary btn-sm" type="submit">Buscar</button>
        </form>
      </div>

      {erro && <div className="alert alert-error">{erro}</div>}
      <div className="card">
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>Nome</th><th>{rotulo(plat, 'categoria')}</th><th>{rotulo(plat, 'unidade')}</th><th>Cargo</th><th>Telefone</th><th>Situação</th></tr>
            </thead>
            <tbody>
              {carregando && !dados ? (
                <tr><td colSpan={6} className="muted">Carregando…</td></tr>
              ) : dados?.itens.length === 0 ? (
                <tr><td colSpan={6} className="muted">Ninguém encontrado.</td></tr>
              ) : dados?.itens.map(p => (
                <tr key={p.id}>
                  <td><Link to={`/pessoas/${p.id}`} style={{ fontWeight: 600 }}>{p.nome}</Link>
                    {p.matricula && <span className="muted text-sm"> · {p.matricula}</span>}</td>
                  <td>{p.categoria_nome || '—'}</td>
                  <td>{p.unidade_nome || '—'}</td>
                  <td>{p.cargo || '—'}</td>
                  <td>{formatarTelefone(p.telefone)}</td>
                  <td><span className={`badge ${p.situacao === 'ativo' ? 'badge-green' : 'badge-gray'}`}>{p.situacao}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {dados && dados.total > POR_PAGINA && (
          <div className="pagination">
            <button className="pagination-btn" type="button" disabled={pagina === 0} onClick={() => filtrar('pagina', String(pagina - 1))}>‹</button>
            <span className="pagination-info">{pagina * POR_PAGINA + 1}–{Math.min((pagina + 1) * POR_PAGINA, dados.total)} de {dados.total}</span>
            <button className="pagination-btn" type="button" disabled={(pagina + 1) * POR_PAGINA >= dados.total} onClick={() => filtrar('pagina', String(pagina + 1))}>›</button>
          </div>
        )}
        {dados && <p className="muted text-sm" style={{ marginTop: 8 }}>{dados.total} {plural.toLowerCase()}</p>}
      </div>

      {lote && <AcessoLote categorias={categorias} unidades={unidades} rotuloPessoas={plural.toLowerCase()}
                           onClose={() => setLote(false)} onPronto={n => { if (n) ok(`${n} acesso(s) criado(s) por convite.`); recarregar() }} />}
      {importar && <Importar onClose={() => setImportar(false)} onPronto={n => { setImportar(false); ok(`${n} cadastro(s) importado(s).${isAdmin ? " Para dar login a eles, use \"Dar acesso em lote\"." : ""}`); recarregar() }} />}
    </Layout>
  )
}

function Importar({ onClose, onPronto }) {
  const [arquivo, setArquivo] = useState(null)
  const [previa, setPrevia] = useState(null)
  const [erro, setErro] = useState('')
  const [enviando, setEnviando] = useState(false)

  async function enviar(aplicar) {
    if (!arquivo) return
    setEnviando(true)
    setErro('')
    const fd = new FormData()
    fd.append('arquivo', arquivo)
    fd.append('aplicar', aplicar ? 'true' : 'false')
    try {
      const r = await api.post('/pessoas/importar', fd)
      if (aplicar) onPronto(r.data.criadas)
      else setPrevia(r.data)
    } catch (e) { setErro(mensagemErro(e, 'Erro na importação')) } finally { setEnviando(false) }
  }

  return (
    <Modal title="Importar planilha" onClose={onClose} maxWidth={640}>
      <p className="muted text-sm">CSV (separado por ;) ou XLSX. Colunas reconhecidas: nome, cpf, email, telefone, nascimento,
        genero, matricula, cargo, categoria, unidade, cidade, uf, endereco, numero, bairro, cep, admissao, observacoes.
        Categorias e unidades que não existirem são criadas.</p>
      <input type="file" accept=".csv,.xlsx" aria-label="Arquivo" onChange={e => { setArquivo(e.target.files[0]); setPrevia(null) }} />
      {erro && <div className="alert alert-error" style={{ marginTop: 12 }}>{erro}</div>}
      {previa && (
        <div style={{ marginTop: 12 }}>
          <p><strong>{previa.validas}</strong> de {previa.linhas} linha(s) válidas.</p>
          {previa.erros.length > 0 && (
            <div className="table-wrap" style={{ maxHeight: 220, overflow: 'auto' }}>
              <table><thead><tr><th>Linha</th><th>Erro</th></tr></thead>
                <tbody>{previa.erros.map(e => <tr key={e.linha}><td>{e.linha}</td><td>{e.erro}</td></tr>)}</tbody></table>
            </div>
          )}
        </div>
      )}
      <div className="flex gap-2" style={{ marginTop: 16 }}>
        <button className="btn btn-secondary" type="button" disabled={!arquivo || enviando} onClick={() => enviar(false)}>Conferir</button>
        <button className={`btn btn-primary${enviando ? ' btn-loading' : ''}`} type="button"
                disabled={!previa || !previa.validas || enviando} onClick={() => enviar(true)}>
          Importar {previa ? previa.validas : ''}
        </button>
      </div>
    </Modal>
  )
}
