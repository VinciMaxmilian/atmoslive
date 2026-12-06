import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../../components/Layout'
import { Aviso, Campo, Carregando, formatarTelefone, useAviso, useDados } from '../../components/atmos/ui'
import api, { mensagemErro } from '../../api'
import { iaAtiva, usePlataforma } from '../../lib/plataforma'
import { UFS, formatarCnae, formatarCnpj } from './comum'

const POR_PAGINA = 50

/** Empresas da região por CNAE, a partir da base local da Receita Federal. */
export default function Prospeccao() {
  const plat = usePlataforma()
  const base = useDados('/comercial/base').dados
  const [f, setF] = useState({ uf: 'SP', municipio: '', bairro: '', cep: '', busca: '', com_telefone: false, ocultar_carteira: true, incluir_secundario: false })
  const [cnaes, setCnaes] = useState([])
  const [municipios, setMunicipios] = useState([])
  const [res, setRes] = useState(null)
  const [pagina, setPagina] = useState(0)
  const [sel, setSel] = useState(new Set())
  const [carregando, setCarregando] = useState(false)
  const { aviso, ok, erro } = useAviso()

  useEffect(() => {
    api.get('/comercial/municipios', { params: { uf: f.uf, limit: 1000 } }).then(r => setMunicipios(r.data)).catch(() => setMunicipios([]))
  }, [f.uf])

  async function buscar(p = 0) {
    setCarregando(true)
    setPagina(p)
    try {
      const params = { ...f, cnaes: cnaes.map(c => c.codigo).join(',') || undefined, skip: p * POR_PAGINA, limit: POR_PAGINA }
      for (const k of Object.keys(params)) if (params[k] === '' || params[k] === false) delete params[k]
      const r = await api.get('/comercial/prospeccao', { params })
      setRes(r.data)
      setSel(new Set())
    } catch (e) { erro(e) } finally { setCarregando(false) }
  }

  async function adicionar() {
    try {
      const r = await api.post('/comercial/prospeccao/adicionar', { cnpjs: [...sel] })
      ok(`${r.data.adicionados} empresa(s) na carteira${r.data.ja_na_carteira ? ` (${r.data.ja_na_carteira} já estavam)` : ''}.`)
      await buscar(pagina)
    } catch (e) { erro(e) }
  }

  const todasMarcadas = res?.itens.length > 0 && res.itens.filter(i => !i.na_carteira).every(i => sel.has(i.cnpj))
  return (
    <Layout>
      <h1 className="page-title">Prospecção</h1>
      <p className="muted">Empresas ativas da região pela atividade (CNAE), com endereço e contato dos dados públicos do CNPJ.
        {base && <> Base local: <strong>{base.total.toLocaleString('pt-BR')}</strong> estabelecimentos
          {Object.keys(base.por_uf).length > 0 && ` (${Object.keys(base.por_uf).join(', ')})`}.</>}</p>
      {base?.total === 0 && <div className="alert alert-info">A base está vazia. {plat?.usuario?.admin || base ? <Link to="/comercial/base">Importar da Receita</Link> : 'Peça ao gestor para importar a região.'}</div>}
      <Aviso aviso={aviso} />

      <form className="card" style={{ marginBottom: 16 }} onSubmit={e => { e.preventDefault(); buscar(0) }}>
        <div className="grid-3" style={{ gap: 12 }}>
          <Campo rotulo="Estado"><select className="form-control" value={f.uf} onChange={e => setF(x => ({ ...x, uf: e.target.value, municipio: '' }))}>
            {UFS.map(u => <option key={u}>{u}</option>)}</select></Campo>
          <Campo rotulo="Cidade"><select className="form-control" value={f.municipio} onChange={e => setF(x => ({ ...x, municipio: e.target.value }))}>
            <option value="">Todas do estado</option>{municipios.map(m => <option key={m.codigo} value={m.codigo}>{m.nome}</option>)}</select></Campo>
          <Campo rotulo="Bairro"><input className="form-control" value={f.bairro} onChange={e => setF(x => ({ ...x, bairro: e.target.value }))} /></Campo>
          <Campo rotulo="CEP (começo)"><input className="form-control" inputMode="numeric" value={f.cep} onChange={e => setF(x => ({ ...x, cep: e.target.value }))} /></Campo>
          <Campo rotulo="Nome"><input className="form-control" value={f.busca} onChange={e => setF(x => ({ ...x, busca: e.target.value }))} /></Campo>
        </div>
        <SeletorCnae cnaes={cnaes} setCnaes={setCnaes} ia={iaAtiva(plat)} erro={erro} />
        <div className="flex gap-3 flex-wrap items-center" style={{ margin: '8px 0 12px' }}>
          <label className="perm-check"><input type="checkbox" checked={f.com_telefone} onChange={e => setF(x => ({ ...x, com_telefone: e.target.checked }))} /> Só com telefone</label>
          <label className="perm-check"><input type="checkbox" checked={f.ocultar_carteira} onChange={e => setF(x => ({ ...x, ocultar_carteira: e.target.checked }))} /> Esconder quem já está na carteira</label>
          <label className="perm-check"><input type="checkbox" checked={f.incluir_secundario} onChange={e => setF(x => ({ ...x, incluir_secundario: e.target.checked }))} /> Incluir atividade secundária</label>
        </div>
        <button className={`btn btn-primary${carregando ? ' btn-loading' : ''}`} type="submit" disabled={carregando}>Buscar empresas</button>
      </form>

      {res && (
        <div className="card">
          <div className="flex justify-between items-center flex-wrap gap-2">
            <span><strong>{res.total.toLocaleString('pt-BR')}</strong> empresa(s)</span>
            <button className="btn btn-primary btn-sm" type="button" disabled={!sel.size} onClick={adicionar}>Adicionar {sel.size || ''} à carteira</button>
          </div>
          <div className="table-wrap">
            <table>
              <thead><tr>
                <th><input type="checkbox" aria-label="Marcar todas" checked={todasMarcadas}
                           onChange={() => setSel(todasMarcadas ? new Set() : new Set(res.itens.filter(i => !i.na_carteira).map(i => i.cnpj)))} /></th>
                <th>Empresa</th><th>Atividade</th><th>Endereço</th><th>Contato</th></tr></thead>
              <tbody>
                {res.itens.length === 0 && <tr><td colSpan={5} className="muted">Nada encontrado com esses filtros.</td></tr>}
                {res.itens.map(i => (
                  <tr key={i.cnpj} className={i.na_carteira ? 'linha-inativa' : undefined}>
                    <td><input type="checkbox" aria-label={`Marcar ${i.nome}`} disabled={i.na_carteira} checked={sel.has(i.cnpj)}
                               onChange={() => setSel(s => { const n = new Set(s); if (n.has(i.cnpj)) n.delete(i.cnpj); else n.add(i.cnpj); return n })} /></td>
                    <td><strong>{i.nome}</strong>{i.razao_social && i.razao_social !== i.nome && <div className="muted text-sm">{i.razao_social}</div>}
                      <div className="muted text-sm">{formatarCnpj(i.cnpj)}{i.na_carteira && ' · na carteira'}</div></td>
                    <td className="text-sm">{formatarCnae(i.cnae)}<div className="muted">{i.cnae_descricao}</div></td>
                    <td className="text-sm">{[i.endereco, i.numero].filter(Boolean).join(', ')}<div className="muted">{[i.bairro, i.municipio].filter(Boolean).join(' · ')}</div></td>
                    <td className="text-sm">{i.telefone1 ? formatarTelefone(i.telefone1) : '—'}{i.email && <div className="muted">{i.email}</div>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {res.total > POR_PAGINA && (
            <div className="pagination">
              <button className="pagination-btn" type="button" disabled={pagina === 0} onClick={() => buscar(pagina - 1)}>‹</button>
              <span className="pagination-info">{pagina * POR_PAGINA + 1}–{Math.min((pagina + 1) * POR_PAGINA, res.total)} de {res.total}</span>
              <button className="pagination-btn" type="button" disabled={(pagina + 1) * POR_PAGINA >= res.total} onClick={() => buscar(pagina + 1)}>›</button>
            </div>
          )}
          <p className="muted text-sm" style={{ marginTop: 8 }}>Dados públicos da Receita: telefone e e-mail podem estar desatualizados. Quem pedir para não ser contatado, marque na carteira — some da prospecção (LGPD).</p>
        </div>
      )}
      {carregando && !res && <Carregando />}
    </Layout>
  )
}

function SeletorCnae({ cnaes, setCnaes, ia, erro }) {
  const [busca, setBusca] = useState('')
  const [opcoes, setOpcoes] = useState([])
  const [descricao, setDescricao] = useState('')
  const [sugerindo, setSugerindo] = useState(false)
  const [sugestoes, setSugestoes] = useState([])
  useEffect(() => {
    if (busca.trim().length < 2) { setOpcoes([]); return undefined }
    const t = setTimeout(() => api.get('/comercial/cnaes', { params: { busca } }).then(r => setOpcoes(r.data)).catch(() => {}), 250)
    return () => clearTimeout(t)
  }, [busca])
  const adicionar = c => { if (!cnaes.some(x => x.codigo === c.codigo)) setCnaes([...cnaes, c]); setBusca(''); setOpcoes([]) }
  async function sugerir() {
    setSugerindo(true)
    try { const r = await api.post('/comercial/ia/sugerir-cnaes', { descricao }); setSugestoes(r.data.cnaes) } catch (e) { erro(mensagemErro(e, 'A IA não respondeu')) } finally { setSugerindo(false) }
  }
  return (
    <div style={{ marginTop: 8 }}>
      <label className="form-label" htmlFor="cnae-busca">Atividade (CNAE)</label>
      <div className="chips" style={{ marginBottom: 6 }}>
        {cnaes.length === 0 && <span className="muted text-sm">Todas as atividades</span>}
        {cnaes.map(c => (
          <button key={c.codigo} type="button" className="chip chip-ativo" title="Remover" onClick={() => setCnaes(cnaes.filter(x => x.codigo !== c.codigo))}>
            {formatarCnae(c.codigo)} {c.descricao.slice(0, 50)} ×
          </button>
        ))}
      </div>
      <input id="cnae-busca" className="form-control" placeholder="Ex.: supermercado, farmácia, restaurante, 4711…" value={busca} onChange={e => setBusca(e.target.value)} />
      {opcoes.length > 0 && (
        <ul className="lista-simples card" style={{ maxHeight: 220, overflow: 'auto', marginTop: 4, padding: 8 }}>
          {opcoes.map(o => <li key={o.codigo}><button type="button" className="btn btn-link" onClick={() => adicionar(o)}>{formatarCnae(o.codigo)} — {o.descricao}</button></li>)}
        </ul>
      )}
      {ia && (
        <div className="flex gap-2 items-center flex-wrap" style={{ marginTop: 8 }}>
          <input className="input" style={{ flex: 1, minWidth: 260 }} aria-label="O que você vende" placeholder="Com IA: descreva o que você vende (ex.: produtos de limpeza)"
                 value={descricao} onChange={e => setDescricao(e.target.value)} />
          <button className={`btn btn-secondary btn-sm${sugerindo ? ' btn-loading' : ''}`} type="button" disabled={descricao.trim().length < 3 || sugerindo} onClick={sugerir}>Sugerir atividades</button>
        </div>
      )}
      {sugestoes.length > 0 && (
        <div className="chips" style={{ marginTop: 6 }}>
          {sugestoes.map(s => <button key={s.codigo} type="button" className="chip" title={s.motivo || ''} onClick={() => adicionar(s)}>+ {formatarCnae(s.codigo)} {s.descricao.slice(0, 45)}</button>)}
        </div>
      )}
    </div>
  )
}
