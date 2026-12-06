import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../components/Layout'
import ConfirmModal from '../components/ConfirmModal'
import api, { baixarDe, mensagemErro } from '../api'

const STATUS_BADGE = {
  rascunho: 'badge-gray', validado: 'badge-blue', na_fila: 'badge-orange', processando: 'badge-orange',
  concluido: 'badge-green', concluido_com_erros: 'badge-orange', erro: 'badge-red',
}
const ROTULO_STATUS = {
  rascunho: 'rascunho', validado: 'validado', na_fila: 'na fila', processando: 'processando',
  concluido: 'concluído', concluido_com_erros: 'concluído com erros', erro: 'erro',
}
const EM_EXECUCAO = ['na_fila', 'processando']
const LINHA_BADGE = { valida: 'badge-blue', ok: 'badge-green', erro: 'badge-red', pendente: 'badge-gray' }

function quando(iso) {
  return iso ? new Date(iso).toLocaleString('pt-BR') : '—'
}

/**
 * Importação em massa (FASE 57) e migração de sistema anterior (FASE 83).
 *
 * Quatro passos, na ordem que o servidor exige: enviar o arquivo (CSV, XLSX
 * ou ZIP com a planilha e os arquivos), mapear colunas para campos do Thoth,
 * pré-visualizar (validação linha a linha, nada é gravado) e executar em
 * segundo plano. A migração é a mesma tela com `tipo="migracao"` (admin):
 * linhas com o mesmo código viram revisões, e datas, autoria e status da
 * origem são preservados.
 */
export default function Importacao({ tipo = 'importacao' }) {
  const migracao = tipo === 'migracao'
  const [lotes, setLotes] = useState([])
  const [aberto, setAberto] = useState(null)
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  function flash(t, texto) {
    setMsg({ tipo: t, texto })
    setTimeout(() => setMsg({ tipo: '', texto: '' }), 7000)
  }

  async function carregar() {
    try {
      const r = await api.get('/importacoes', { params: { tipo, limit: 50 } })
      setLotes(r.data.itens || [])
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao carregar os lotes'))
    }
  }

  useEffect(() => { carregar() }, [tipo])

  return (
    <Layout>
      <p className="kicker">{migracao ? 'Administração' : 'Documentos'}</p>
      <h1 className="page-title">{migracao ? 'Migração de sistema anterior' : 'Importação em massa'}</h1>
      <p className="muted">
        {migracao
          ? 'Traga o acervo de um GED antigo: cada linha é uma revisão; linhas com o mesmo código formam '
            + 'o histórico do documento. Datas, autores, rótulos de revisão e status de origem são '
            + 'preservados, e o relatório lista cada inconsistência encontrada.'
          : 'Crie documentos a partir de uma planilha CSV ou XLSX — ou de um ZIP com a planilha '
            + '(metadados.csv) e os arquivos que ela cita. Nada é gravado até você executar.'}
      </p>

      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      <Envio tipo={tipo} flash={flash} onEnviado={async lote => { await carregar(); setAberto(lote.id) }} />

      <h2 className="section-title" style={{ marginTop: 24 }}>Lotes</h2>
      <table className="table">
        <thead>
          <tr><th>#</th><th>Arquivo</th><th>Status</th><th>Linhas</th><th>Documentos</th><th>Criado em</th><th></th></tr>
        </thead>
        <tbody>
          {lotes.map(l => (
            <tr key={l.id}>
              <td>{l.id}</td>
              <td>{l.nome_arquivo}</td>
              <td><span className={`badge ${STATUS_BADGE[l.status] || 'badge-gray'}`}>{ROTULO_STATUS[l.status] || l.status}</span></td>
              <td>{l.total_linhas}</td>
              <td>{l.documentos_criados}</td>
              <td>{quando(l.criado_em)}</td>
              <td>
                <button className="btn btn-secondary btn-sm" onClick={() => setAberto(aberto === l.id ? null : l.id)}>
                  {aberto === l.id ? 'Fechar' : 'Abrir'}
                </button>
              </td>
            </tr>
          ))}
          {lotes.length === 0 && <tr><td colSpan={7} className="muted">Nenhum lote ainda.</td></tr>}
        </tbody>
      </table>

      {aberto && (
        <DetalheLote key={aberto} loteId={aberto} migracao={migracao} flash={flash}
                     onMudou={carregar} onFechar={() => { setAberto(null); carregar() }} />
      )}
    </Layout>
  )
}

function Envio({ tipo, flash, onEnviado }) {
  const [arquivo, setArquivo] = useState(null)
  const [perfis, setPerfis] = useState([])
  const [perfil, setPerfil] = useState('')
  const [enviando, setEnviando] = useState(false)
  const entrada = useRef(null)

  useEffect(() => {
    api.get('/importacoes/mapeamentos', { params: { tipo } }).then(r => setPerfis(r.data)).catch(() => {})
  }, [tipo])

  async function enviar(e) {
    e.preventDefault()
    if (!arquivo) return
    const form = new FormData()
    form.append('arquivo', arquivo)
    form.append('tipo', tipo)
    if (perfil) form.append('perfil_id', perfil)
    setEnviando(true)
    try {
      const r = await api.post('/importacoes', form)
      flash('success', `Arquivo lido: ${r.data.lote.total_linhas} linha(s). Confira o mapeamento.`)
      setArquivo(null)
      if (entrada.current) entrada.current.value = ''
      await onEnviado(r.data.lote)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao enviar o arquivo'))
    } finally {
      setEnviando(false)
    }
  }

  return (
    <form className="card" onSubmit={enviar} style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'flex-end' }}>
      <label className="form-label" style={{ flex: '1 1 260px' }}>
        Arquivo (CSV, XLSX ou ZIP)
        <input ref={entrada} className="input" type="file" accept=".csv,.txt,.xlsx,.zip"
               onChange={e => setArquivo(e.target.files?.[0] || null)} />
      </label>
      <label className="form-label" style={{ flex: '1 1 220px' }}>
        Perfil de mapeamento
        <select className="input" value={perfil} onChange={e => setPerfil(e.target.value)}>
          <option value="">Sugerir pelos cabeçalhos</option>
          {perfis.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
        </select>
      </label>
      <button className="btn btn-primary" type="submit" disabled={!arquivo || enviando}>
        {enviando ? 'Lendo…' : 'Enviar e ler'}
      </button>
      <button className="btn btn-ghost" type="button"
              onClick={() => baixarDe(`/importacoes/modelo.csv?tipo=${tipo}`, `modelo-${tipo}.csv`)}>
        Baixar planilha modelo
      </button>
    </form>
  )
}

function DetalheLote({ loteId, migracao, flash, onMudou, onFechar }) {
  const [lote, setLote] = useState(null)
  const [destinos, setDestinos] = useState([])
  const [dinamicos, setDinamicos] = useState([])
  const [amostra, setAmostra] = useState([])
  const [projetos, setProjetos] = useState([])
  const [tipos, setTipos] = useState([])
  const [mapa, setMapa] = useState({})
  const [padroes, setPadroes] = useState({ projeto: '', tipo_documento: '' })
  const [traducoes, setTraducoes] = useState('')
  const [ignorarTaxonomia, setIgnorarTaxonomia] = useState(false)
  const [previa, setPrevia] = useState(null)
  const [linhas, setLinhas] = useState([])
  const [filtro, setFiltro] = useState('')
  const [relatorio, setRelatorio] = useState(null)
  const [ocupado, setOcupado] = useState(false)
  const [confirmar, setConfirmar] = useState(false)
  const [nomePerfil, setNomePerfil] = useState('')

  const executado = lote && !['rascunho', 'validado'].includes(lote.status)

  async function carregarLote() {
    const r = await api.get(`/importacoes/${loteId}`)
    setLote(r.data)
    return r.data
  }

  useEffect(() => {
    let vivo = true
    ;(async () => {
      try {
        const l = await carregarLote()
        if (!vivo) return
        setMapa(l.mapeamento || {})
        setPadroes({ projeto: l.padroes?.projeto || '', tipo_documento: l.padroes?.tipo_documento || '' })
        setTraducoes(traducoesParaTexto(l.mapa_valores || {}))
        setIgnorarTaxonomia(l.opcoes?.taxonomia_desconhecida === 'ignorar')
        const [d, a] = await Promise.all([
          api.get('/importacoes/destinos', { params: { tipo: l.tipo } }),
          api.get(`/importacoes/${loteId}/amostra`, { params: { n: 5 } }),
        ])
        if (!vivo) return
        setDestinos(d.data.destinos)
        setDinamicos(d.data.campos_dinamicos || [])
        setAmostra(a.data.linhas || [])
        if (['validado', 'concluido', 'concluido_com_erros'].includes(l.status)) carregarLinhas('')
      } catch (err) {
        flash('error', mensagemErro(err, 'Erro ao abrir o lote'))
      }
    })()
    api.get('/hierarquia/projetos').then(r => setProjetos(r.data)).catch(() => {})
    api.get('/hierarquia/tipos-documento').then(r => setTipos(r.data)).catch(() => {})
    return () => { vivo = false }
  }, [loteId])

  // Acompanha a execução em segundo plano.
  useEffect(() => {
    if (!lote || !EM_EXECUCAO.includes(lote.status)) return undefined
    const t = setInterval(async () => {
      const l = await carregarLote().catch(() => null)
      if (l && !EM_EXECUCAO.includes(l.status)) {
        onMudou()
        carregarLinhas(filtro)
      }
    }, 2000)
    return () => clearInterval(t)
  }, [lote?.status])

  async function carregarLinhas(status) {
    try {
      const r = await api.get(`/importacoes/${loteId}/linhas`, { params: { status: status || undefined, limit: 100 } })
      setLinhas(r.data.itens || [])
    } catch { /* lista vazia */ }
  }

  function payload() {
    return {
      mapeamento: Object.fromEntries(Object.entries(mapa).filter(([, d]) => d)),
      padroes,
      mapa_valores: textoParaTraducoes(traducoes),
      opcoes: ignorarTaxonomia ? { taxonomia_desconhecida: 'ignorar' } : {},
    }
  }

  async function validar() {
    setOcupado(true)
    try {
      await api.put(`/importacoes/${loteId}/mapeamento`, payload())
      const r = await api.post(`/importacoes/${loteId}/validar`)
      setPrevia(r.data.totais)
      setLote(r.data.lote)
      setLinhas(r.data.linhas || [])
      setFiltro('')
      onMudou()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao validar'))
    } finally {
      setOcupado(false)
    }
  }

  async function executar() {
    setConfirmar(false)
    try {
      const r = await api.post(`/importacoes/${loteId}/executar`)
      setLote(r.data)
      flash('success', 'Execução enfileirada. Acompanhe o andamento aqui.')
      onMudou()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao executar'))
    }
  }

  async function verRelatorio() {
    try {
      const r = await api.get(`/importacoes/${loteId}/relatorio`)
      setRelatorio(r.data)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao gerar o relatório'))
    }
  }

  async function salvarPerfil() {
    if (!nomePerfil.trim()) return
    try {
      await api.post('/importacoes/mapeamentos', { nome: nomePerfil.trim(), tipo: lote.tipo, ...payload() })
      flash('success', 'Perfil de mapeamento salvo.')
      setNomePerfil('')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao salvar o perfil'))
    }
  }

  async function remover() {
    try {
      await api.delete(`/importacoes/${loteId}`)
      flash('success', 'Lote removido. Documentos já criados permanecem.')
      onFechar()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao remover'))
    }
  }

  if (!lote) return <div className="card" aria-busy="true">Carregando…</div>

  const opcoesDestino = [
    ...destinos.map(d => ({ valor: d.destino, rotulo: d.rotulo })),
    ...dinamicos.map(n => ({ valor: `campo:${n}`, rotulo: `Campo: ${n}` })),
  ]

  return (
    <section className="card" style={{ marginTop: 16 }} aria-label={`Lote ${lote.id}`}>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
        <div>
          <p className="kicker">Lote {lote.id} · {lote.formato.toUpperCase()}{lote.planilha ? ` · ${lote.planilha}` : ''}</p>
          <h2 className="section-title">{lote.nome_arquivo}</h2>
        </div>
        <span className={`badge ${STATUS_BADGE[lote.status] || 'badge-gray'}`}>{ROTULO_STATUS[lote.status] || lote.status}</span>
      </div>
      {lote.erro && <div className="alert alert-error">{lote.erro}</div>}

      <h3 className="label" style={{ marginTop: 16 }}>1. Mapeamento de colunas</h3>
      <table className="table">
        <thead><tr><th>Coluna no arquivo</th><th>Exemplo</th><th>Campo no Atmos Live</th></tr></thead>
        <tbody>
          {(lote.colunas || []).map(c => (
            <tr key={c}>
              <td><strong>{c}</strong></td>
              <td className="muted">{amostra[0]?.valores?.[c] || '—'}</td>
              <td>
                <select className="input" aria-label={`Destino de ${c}`} value={mapa[c] || ''} disabled={executado}
                        onChange={e => setMapa({ ...mapa, [c]: e.target.value })}>
                  <option value="">(ignorar)</option>
                  {opcoesDestino.map(o => <option key={o.valor} value={o.valor}>{o.rotulo}</option>)}
                </select>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <h3 className="label" style={{ marginTop: 16 }}>2. Valores padrão e tradução</h3>
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
        <label className="form-label" style={{ flex: '1 1 220px' }}>
          Projeto (quando a coluna não vier)
          <select className="input" value={padroes.projeto} disabled={executado}
                  onChange={e => setPadroes({ ...padroes, projeto: e.target.value })}>
            <option value="">—</option>
            {projetos.map(p => <option key={p.id} value={String(p.id)}>{p.nome}</option>)}
          </select>
        </label>
        <label className="form-label" style={{ flex: '1 1 220px' }}>
          Tipo de documento
          <select className="input" value={padroes.tipo_documento} disabled={executado}
                  onChange={e => setPadroes({ ...padroes, tipo_documento: e.target.value })}>
            <option value="">—</option>
            {tipos.map(t => <option key={t.id} value={String(t.id)}>{t.nome}</option>)}
          </select>
        </label>
      </div>
      <label className="form-label" style={{ display: 'block', marginTop: 8 }}>
        Tradução de valores da origem — uma por linha, <code>campo: origem = thoth</code>
        <textarea className="input" rows={3} value={traducoes} disabled={executado}
                  placeholder={'status_documental: Aprovado = VIG\ndisciplina: Tubulação = TUB'}
                  onChange={e => setTraducoes(e.target.value)} />
      </label>
      <label style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 8 }}>
        <input type="checkbox" checked={ignorarTaxonomia} disabled={executado}
               onChange={e => setIgnorarTaxonomia(e.target.checked)} />
        Classificação desconhecida vira aviso (campo em branco) em vez de erro
      </label>

      {!executado && (
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginTop: 12 }}>
          <button className="btn btn-primary" onClick={validar} disabled={ocupado}>
            {ocupado ? 'Validando…' : '3. Pré-visualizar'}
          </button>
          <button className="btn btn-success" onClick={() => setConfirmar(true)}
                  disabled={lote.status !== 'validado' || !lote.linhas_validas}>
            4. Executar
          </button>
          <input className="input" style={{ maxWidth: 220 }} placeholder="Nome do perfil"
                 aria-label="Nome do perfil" value={nomePerfil} onChange={e => setNomePerfil(e.target.value)} />
          <button className="btn btn-ghost" onClick={salvarPerfil} disabled={!nomePerfil.trim()}>
            Salvar mapeamento como perfil
          </button>
        </div>
      )}

      {(previa || lote.status !== 'rascunho') && (
        <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', marginTop: 16 }} aria-label="Totais">
          <span><strong>{lote.linhas_validas}</strong> válidas</span>
          <span><strong>{lote.linhas_erro}</strong> com erro</span>
          <span><strong>{lote.linhas_aviso}</strong> com aviso</span>
          {previa && <span><strong>{previa.documentos_previstos}</strong> documento(s) previsto(s)</span>}
          {executado && <span><strong>{lote.documentos_criados}</strong> criados · {lote.revisoes_criadas} revisões · {lote.arquivos_importados} arquivos</span>}
        </div>
      )}

      {(linhas.length > 0 || lote.status !== 'rascunho') && (
        <>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center', marginTop: 16 }}>
            <select className="input" aria-label="Filtrar linhas" value={filtro}
                    onChange={e => { setFiltro(e.target.value); carregarLinhas(e.target.value) }}>
              <option value="">Todas as linhas</option>
              <option value="erro">Com erro</option>
              <option value="com_aviso">Com aviso</option>
              <option value="valida">Válidas</option>
              <option value="ok">Criadas</option>
            </select>
            <button className="btn btn-secondary btn-sm" onClick={verRelatorio}>Relatório de inconsistências</button>
            <button className="btn btn-ghost btn-sm"
                    onClick={() => baixarDe(`/importacoes/${loteId}/relatorio?formato=csv`, `inconsistencias-lote-${loteId}.csv`)}>
              Baixar CSV
            </button>
            {!EM_EXECUCAO.includes(lote.status) && (
              <button className="btn btn-danger btn-sm" onClick={remover}>Remover lote</button>
            )}
          </div>
          <table className="table" style={{ marginTop: 8 }}>
            <thead><tr><th>Linha</th>{migracao && <th>Código</th>}<th>Título</th><th>Situação</th><th>Erros e avisos</th></tr></thead>
            <tbody>
              {linhas.map(li => (
                <tr key={li.numero}>
                  <td>{li.numero}</td>
                  {migracao && <td>{li.dados.codigo}{li.dados.revisao ? ` · Rev ${li.dados.revisao}` : ''}</td>}
                  <td>{li.dados.nome || '—'}</td>
                  <td>
                    <span className={`badge ${LINHA_BADGE[li.status] || 'badge-gray'}`}>{li.status}</span>
                    {li.documento_id && <> <Link to={`/documentos/${li.documento_id}`}>abrir</Link></>}
                  </td>
                  <td>
                    {li.erros.map((e, i) => <div key={`e${i}`} style={{ color: 'rgb(var(--c-perigo))' }}>{e}</div>)}
                    {li.avisos.map((a, i) => <div key={`a${i}`} className="muted">{a}</div>)}
                  </td>
                </tr>
              ))}
              {linhas.length === 0 && <tr><td colSpan={migracao ? 5 : 4} className="muted">Nenhuma linha neste filtro.</td></tr>}
            </tbody>
          </table>
        </>
      )}

      {relatorio && (
        <div style={{ marginTop: 16 }} aria-label="Relatório de inconsistências">
          <h3 className="label">Inconsistências agrupadas</h3>
          {[...relatorio.erros.map(g => ({ ...g, nivel: 'erro' })), ...relatorio.avisos.map(g => ({ ...g, nivel: 'aviso' }))]
            .map(g => (
              <div key={`${g.nivel}${g.mensagem}`} style={{ display: 'flex', gap: 10 }}>
                <span className={`badge ${g.nivel === 'erro' ? 'badge-red' : 'badge-orange'}`}>{g.linhas}</span>
                <span>{g.mensagem} <span className="muted">(linhas {g.exemplos.join(', ')}{g.linhas > g.exemplos.length ? '…' : ''})</span></span>
              </div>
            ))}
          {relatorio.erros.length + relatorio.avisos.length === 0 && <p className="muted">Nenhuma inconsistência.</p>}
        </div>
      )}

      {confirmar && (
        <ConfirmModal
          title="Executar importação" confirmLabel="Executar" danger={false}
          message={`${lote.linhas_validas} linha(s) válida(s) serão importadas em segundo plano. `
            + `${lote.linhas_erro ? `${lote.linhas_erro} linha(s) com erro ficam de fora.` : ''}`}
          onConfirm={executar} onCancel={() => setConfirmar(false)} />
      )}
    </section>
  )
}

/** `{status_documental: {Aprovado: 'VIG'}}` ⇄ "status_documental: Aprovado = VIG". */
export function traducoesParaTexto(mapa) {
  return Object.entries(mapa)
    .flatMap(([destino, pares]) => Object.entries(pares || {}).map(([o, v]) => `${destino}: ${o} = ${v ?? ''}`))
    .join('\n')
}

export function textoParaTraducoes(texto) {
  const mapa = {}
  for (const linha of (texto || '').split('\n')) {
    const m = linha.match(/^\s*([^:]+?)\s*:\s*(.+?)\s*=\s*(.*?)\s*$/)
    if (!m) continue
    mapa[m[1]] = { ...(mapa[m[1]] || {}), [m[2]]: m[3] }
  }
  return mapa
}
