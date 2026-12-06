import { useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../../components/Layout'
import { Aviso, Campo, formatarData, formatarMoeda, useAviso, useDados } from '../../components/atmos/ui'
import api from '../../api'
import { rotulo, usePlataforma } from '../../lib/plataforma'

const HOJE = new Date().toISOString().slice(0, 10)
const INICIO_MES = `${HOJE.slice(0, 8)}01`

export default function Financeiro() {
  const plat = usePlataforma()
  const [periodo, setPeriodo] = useState({ de: INICIO_MES, ate: HOJE })
  const lista = useDados('/pessoas/lancamentos', periodo)
  const resumo = useDados('/pessoas/lancamentos/resumo', periodo)
  const pessoas = useDados('/pessoas', { situacao: '', limit: 500 }).dados?.itens || []
  const unidades = useDados('/pessoas/unidades').dados || []
  const vazio = { tipo: 'entrada', categoria: '', valor: '', data: HOJE, descricao: '', forma_pagamento: '', pessoa_id: '', unidade_id: '' }
  const [f, setF] = useState(vazio)
  const { aviso, ok, erro } = useAviso()

  async function lancar(e) {
    e.preventDefault()
    try {
      await api.post('/pessoas/lancamentos', { ...f, pessoa_id: f.pessoa_id ? Number(f.pessoa_id) : null,
        unidade_id: f.unidade_id ? Number(f.unidade_id) : null, descricao: f.descricao || null, forma_pagamento: f.forma_pagamento || null })
      setF(vazio); await Promise.all([lista.recarregar(), resumo.recarregar()]); ok('Lançado.')
    } catch (err) { erro(err) }
  }
  async function excluir(l) {
    try { await api.delete(`/pessoas/lancamentos/${l.id}`); await Promise.all([lista.recarregar(), resumo.recarregar()]) } catch (err) { erro(err) }
  }
  const mudar = c => e => setF(x => ({ ...x, [c]: e.target.value }))
  const r = resumo.dados

  return (
    <Layout>
      <h1 className="page-title">{rotulo(plat, 'contribuicao', true)}</h1>
      <Aviso aviso={aviso} />
      <div className="flex gap-2 items-center flex-wrap" style={{ marginBottom: 12 }}>
        <input className="input" type="date" aria-label="De" value={periodo.de} onChange={e => setPeriodo(p => ({ ...p, de: e.target.value }))} />
        <span className="muted">a</span>
        <input className="input" type="date" aria-label="Até" value={periodo.ate} onChange={e => setPeriodo(p => ({ ...p, ate: e.target.value }))} />
      </div>
      {r && (
        <div className="flex flex-wrap gap-3" style={{ marginBottom: 16 }}>
          <div className="card" style={{ flex: '1 1 160px' }}><div className="kicker">Entradas</div><div style={{ fontSize: 26, fontWeight: 600 }}>{formatarMoeda(r.entradas)}</div></div>
          <div className="card" style={{ flex: '1 1 160px' }}><div className="kicker">Saídas</div><div style={{ fontSize: 26, fontWeight: 600 }}>{formatarMoeda(r.saidas)}</div></div>
          <div className="card" style={{ flex: '1 1 160px' }}><div className="kicker">Saldo</div><div style={{ fontSize: 26, fontWeight: 600 }}>{formatarMoeda(r.saldo)}</div></div>
        </div>
      )}
      <form className="card" style={{ marginBottom: 16 }} onSubmit={lancar}>
        <div className="section-title">Novo lançamento</div>
        <div className="grid-3" style={{ gap: 12 }}>
          <Campo rotulo="Tipo"><select className="form-control" value={f.tipo} onChange={mudar('tipo')}><option value="entrada">Entrada</option><option value="saida">Saída</option></select></Campo>
          <Campo rotulo="Categoria *"><input className="form-control" required list="cats-fin" value={f.categoria} onChange={mudar('categoria')} /></Campo>
          <Campo rotulo="Valor *"><input className="form-control" type="number" min="0.01" step="0.01" required value={f.valor} onChange={mudar('valor')} /></Campo>
          <Campo rotulo="Data *"><input className="form-control" type="date" required value={f.data} onChange={mudar('data')} /></Campo>
          <Campo rotulo="Pessoa"><select className="form-control" value={f.pessoa_id} onChange={mudar('pessoa_id')}><option value="" />{pessoas.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}</select></Campo>
          <Campo rotulo={rotulo(plat, 'unidade')}><select className="form-control" value={f.unidade_id} onChange={mudar('unidade_id')}><option value="" />{unidades.map(u => <option key={u.id} value={u.id}>{u.nome}</option>)}</select></Campo>
          <Campo rotulo="Forma de pagamento"><input className="form-control" list="formas-fin" value={f.forma_pagamento} onChange={mudar('forma_pagamento')} /></Campo>
          <Campo rotulo="Descrição" largura={2}><input className="form-control" value={f.descricao} onChange={mudar('descricao')} /></Campo>
        </div>
        <datalist id="cats-fin">{[...new Set((r?.por_categoria || []).map(c => c.categoria))].map(c => <option key={c} value={c} />)}</datalist>
        <datalist id="formas-fin">{['PIX', 'Dinheiro', 'Cartão', 'Boleto', 'Transferência'].map(c => <option key={c} value={c} />)}</datalist>
        <button className="btn btn-primary" type="submit">Lançar</button>
      </form>
      <div className="card">
        <div className="table-wrap">
          <table><thead><tr><th>Data</th><th>Categoria</th><th>Pessoa</th><th>Descrição</th><th style={{ textAlign: 'right' }}>Valor</th><th /></tr></thead>
            <tbody>
              {lista.dados?.length === 0 && <tr><td colSpan={6} className="muted">Nada no período.</td></tr>}
              {lista.dados?.map(l => (
                <tr key={l.id}>
                  <td>{formatarData(l.data)}</td><td>{l.categoria}</td>
                  <td>{l.pessoa_id ? <Link to={`/pessoas/${l.pessoa_id}`}>{l.pessoa_nome}</Link> : '—'}</td>
                  <td className="muted">{l.descricao || ''}</td>
                  <td style={{ textAlign: 'right' }}>{l.tipo === 'saida' ? '−' : ''}{formatarMoeda(l.valor)}</td>
                  <td><button className="btn btn-danger-link" type="button" onClick={() => excluir(l)}>Excluir</button></td>
                </tr>
              ))}
            </tbody></table>
        </div>
      </div>
    </Layout>
  )
}
