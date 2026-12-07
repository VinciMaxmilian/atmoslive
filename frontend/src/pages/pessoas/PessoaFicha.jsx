import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import Layout from '../../components/Layout'
import LinkSenha from '../../components/atmos/LinkSenha'
import GlassTabs from '../../components/GlassTabs'
import ConfirmModal from '../../components/ConfirmModal'
import Modal from '../../components/Modal'
import RespostaIA from '../../components/RespostaIA'
import {
  Aviso, Campo, Carregando, SituacaoDocumento, formatarCpf, formatarData, formatarDataHora, formatarTelefone, useAviso, useDados,
} from '../../components/atmos/ui'
import api, { baixarDe, mensagemErro } from '../../api'
import { useAuth } from '../../contexts/AuthContext'
import { iaAtiva, integracaoAtiva, moduloAtivo, pode, rotulo, usePlataforma } from '../../lib/plataforma'

const TIPOS_VINCULO = [
  ['conjuge', 'Cônjuge'], ['pai_mae', 'Pai/mãe'], ['filho', 'Filho(a)'], ['irmao', 'Irmão(ã)'], ['avo', 'Avô/avó'],
  ['neto', 'Neto(a)'], ['responsavel', 'Responsável'], ['dependente', 'Dependente'], ['outro', 'Outro'],
]
const NOME_VINCULO = Object.fromEntries(TIPOS_VINCULO)
const MOTIVO_PENDENCIA = { ausente: 'não entregue', vencido: 'vencido', em_analise: 'em análise', recusado: 'recusado' }

export default function PessoaFicha() {
  const { id } = useParams()
  const navigate = useNavigate()
  const plat = usePlataforma()
  const { aviso, ok, erro } = useAviso()
  const [p, setP] = useState(null)
  const [falha, setFalha] = useState('')
  const [aba, setAba] = useState('dados')
  const [excluir, setExcluir] = useState(false)
  const [resumo, setResumo] = useState(null)
  const [gerando, setGerando] = useState(false)

  const carregar = useCallback(() => api.get(`/pessoas/${id}`).then(r => setP(r.data))
    .catch(e => setFalha(mensagemErro(e, 'Não foi possível carregar'))), [id])
  useEffect(() => { carregar() }, [carregar])

  if (falha) return <Layout><div className="alert alert-error">{falha}</div></Layout>
  if (!p) return <Layout><Carregando /></Layout>

  const editar = pode(plat, 'pessoas:editar')
  const abas = [
    { key: 'dados', label: 'Dados' },
    { key: 'documentos', label: `Documentos${p.pendencias.length ? ` (${p.pendencias.length} pendente)` : ''}` },
    { key: 'familia', label: 'Família e vínculos' },
    { key: 'grupos', label: `${rotulo(plat, 'grupo', true)} e funções` },
    { key: 'presencas', label: 'Presenças' },
    { key: 'cursos', label: `${rotulo(plat, 'curso', true)} e materiais` },
    ...(integracaoAtiva(plat, 'atendimento_pessoas') && pode(plat, 'atendimento:ler') ? [{ key: 'atendimento', label: 'Atendimento' }] : []),
    ...(editar ? [{ key: 'acesso', label: 'Acesso ao sistema' }] : []),
  ]

  async function gerarResumo() {
    setGerando(true)
    try { const r = await api.post(`/pessoas/${id}/ia/resumo`); setResumo(r.data) } catch (e) { erro(e, 'A IA não respondeu') } finally { setGerando(false) }
  }

  async function confirmarExclusao() {
    try { await api.delete(`/pessoas/${id}`); navigate('/pessoas') } catch (e) { erro(e); setExcluir(false) }
  }

  return (
    <Layout>
      <div className="page-head ficha-topo">
        <div className="flex items-center gap-3">
          <Foto pessoa={p} />
          <div>
            <span className="kicker">{[p.categoria_nome, p.unidade_nome].filter(Boolean).join(' · ') || rotulo(plat, 'pessoa')}</span>
            <h1 className="page-title" style={{ margin: '2px 0 4px' }}>{p.nome}</h1>
            <span className={`badge ${p.situacao === 'ativo' ? 'badge-green' : 'badge-gray'}`}>{p.situacao}</span>
            {p.cargo && <span className="muted text-sm"> · {p.cargo}</span>}
          </div>
        </div>
        <div className="flex gap-2" style={{ alignSelf: 'center' }}>
          {iaAtiva(plat) && (
            <button className={`btn btn-secondary btn-sm${gerando ? ' btn-loading' : ''}`} type="button" onClick={gerarResumo} disabled={gerando}>
              Resumo com IA
            </button>
          )}
          {editar && <Link className="btn btn-secondary btn-sm" to={`/pessoas/${id}/editar`}>Editar</Link>}
          {pode(plat, 'pessoas:excluir') && <button className="btn btn-danger btn-sm" type="button" onClick={() => setExcluir(true)}>Excluir</button>}
        </div>
      </div>
      <Aviso aviso={aviso} />
      {resumo && (
        <div className="card ia-resposta" style={{ margin: '12px 0' }}>
          <div className="flex justify-between"><span className="kicker">Resumo gerado por IA</span>
            <button className="btn btn-ghost btn-sm" type="button" onClick={() => setResumo(null)}>Fechar</button></div>
          <RespostaIA resposta={{ resposta: resumo.resposta, fontes: [] }} embutida />
        </div>
      )}

      <GlassTabs tabs={abas} active={aba} onChange={setAba} />
      <div style={{ marginTop: 16 }}>
        {aba === 'dados' && <Dados p={p} plat={plat} editar={editar} recarregar={carregar} ok={ok} erro={erro} />}
        {aba === 'documentos' && <Documentos p={p} plat={plat} recarregar={carregar} ok={ok} erro={erro} />}
        {aba === 'familia' && <Familia p={p} editar={editar} recarregar={carregar} ok={ok} erro={erro} />}
        {aba === 'grupos' && <GruposFuncoes p={p} plat={plat} editar={editar} recarregar={carregar} erro={erro} />}
        {aba === 'presencas' && <Presencas p={p} />}
        {aba === 'cursos' && <CursosMateriais p={p} />}
        {aba === 'atendimento' && <AtendimentoDaPessoa id={id} />}
        {aba === 'acesso' && <Acesso p={p} recarregar={carregar} ok={ok} erro={erro} />}
      </div>

      {excluir && (
        <ConfirmModal title={`Excluir ${p.nome}?`} message="A pessoa sai das listas; o histórico (presenças, lançamentos, auditoria) fica."
                      onConfirm={confirmarExclusao} onCancel={() => setExcluir(false)} />
      )}
    </Layout>
  )
}

function Foto({ pessoa }) {
  const [url, setUrl] = useState(null)
  useEffect(() => {
    if (!pessoa.foto_arquivo_id) { setUrl(null); return undefined }
    let objeto = null
    api.get(`/pessoas/${pessoa.id}/foto`, { responseType: 'blob' })
      .then(r => { objeto = URL.createObjectURL(r.data); setUrl(objeto) }).catch(() => {})
    return () => { if (objeto) URL.revokeObjectURL(objeto) }
  }, [pessoa.id, pessoa.foto_arquivo_id])
  const iniciais = pessoa.nome.split(/\s+/).filter(Boolean).slice(0, 2).map(x => x[0]).join('').toUpperCase()
  return url
    ? <img src={url} alt="" style={{ width: 64, height: 64, borderRadius: '50%', objectFit: 'cover' }} />
    : <div className="chat-avatar chat-avatar-grande" aria-hidden="true">{iniciais}</div>
}

function Linha({ rotulo: r, children }) {
  return <><dt>{r}</dt><dd>{children || '—'}</dd></>
}

function Dados({ p, plat, editar, recarregar, ok, erro }) {
  async function enviarFoto(e) {
    const arquivo = e.target.files[0]
    if (!arquivo) return
    const fd = new FormData()
    fd.append('arquivo', arquivo)
    try { await api.put(`/pessoas/${p.id}/foto`, fd); await recarregar(); ok('Foto atualizada.') } catch (err) { erro(err) }
  }
  const endereco = [p.endereco && `${p.endereco}${p.numero ? `, ${p.numero}` : ''}`, p.complemento, p.bairro,
    [p.cidade, p.uf].filter(Boolean).join('/'), p.cep].filter(Boolean).join(' · ')
  return (
    <div className="grid-2" style={{ gap: 16 }}>
      <div className="card">
        <div className="section-title">Pessoal</div>
        <dl className="detalhe-grid">
          <Linha rotulo="Nome social">{p.nome_social}</Linha>
          <Linha rotulo="Nascimento">{p.data_nascimento && formatarData(p.data_nascimento)}</Linha>
          <Linha rotulo="Gênero">{p.genero}</Linha>
          <Linha rotulo="Estado civil">{p.estado_civil}</Linha>
          <Linha rotulo="CPF">{p.cpf && formatarCpf(p.cpf)}</Linha>
          <Linha rotulo="RG">{p.rg && `${p.rg} ${[p.rg_orgao, p.rg_uf].filter(Boolean).join('/')}`}</Linha>
          <Linha rotulo="Naturalidade">{[p.naturalidade, p.nacionalidade].filter(Boolean).join(' · ')}</Linha>
          <Linha rotulo="Tipo sanguíneo">{p.tipo_sanguineo}</Linha>
          <Linha rotulo="Escolaridade">{p.escolaridade}</Linha>
          <Linha rotulo="Profissão">{p.profissao}</Linha>
          <Linha rotulo="Necessidades">{p.necessidades_especiais}</Linha>
        </dl>
        {editar && (
          <label className="btn btn-secondary btn-sm" style={{ marginTop: 10 }}>
            Trocar foto<input type="file" accept="image/*" hidden onChange={enviarFoto} />
          </label>
        )}
      </div>
      <div className="card">
        <div className="section-title">Contato e vínculo</div>
        <dl className="detalhe-grid">
          <Linha rotulo="E-mail">{p.email}</Linha>
          <Linha rotulo="Telefone">{p.telefone && `${formatarTelefone(p.telefone)}${p.telefone_whatsapp ? ' (WhatsApp)' : ''}`}</Linha>
          <Linha rotulo="Outro telefone">{p.telefone2 && formatarTelefone(p.telefone2)}</Linha>
          <Linha rotulo="Endereço">{endereco}</Linha>
          <Linha rotulo="Matrícula">{p.matricula}</Linha>
          <Linha rotulo={rotulo(plat, 'responsavel')}>{p.responsavel_id && <Link to={`/pessoas/${p.responsavel_id}`}>{p.responsavel_nome}</Link>}</Linha>
          <Linha rotulo="Ingresso">{p.data_ingresso && formatarData(p.data_ingresso)}</Linha>
          <Linha rotulo="Saída">{p.data_saida && formatarData(p.data_saida)}</Linha>
        </dl>
        {p.acompanhados.length > 0 && (
          <>
            <div className="kicker" style={{ marginTop: 12 }}>Acompanha</div>
            <div className="chips">{p.acompanhados.map(a => <Link key={a.id} className="chip" to={`/pessoas/${a.id}`}>{a.nome}</Link>)}</div>
          </>
        )}
      </div>
      {p.observacoes && <div className="card" style={{ gridColumn: '1 / -1' }}><div className="kicker">Observações</div><p>{p.observacoes}</p></div>}
    </div>
  )
}

function Documentos({ p, plat, recarregar, ok, erro }) {
  const navigate = useNavigate()
  const gerir = pode(plat, 'pessoas:documentos')
  const tipos = useDados('/pessoas/tipos-documento').dados || []
  const comPasta = integracaoAtiva(plat, 'pasta_pessoa') && gerir
  const pasta = useDados(comPasta ? `/pessoas/${p.id}/pasta` : null)
  const [novo, setNovo] = useState(null)
  const [remover, setRemover] = useState(null)
  const [recusar, setRecusar] = useState(null)
  const [motivo, setMotivo] = useState('')

  async function analisar(doc, aprovar, motivoRecusa) {
    try {
      await api.post(`/pessoas/${p.id}/documentos/${doc.id}/analise`, { aprovar, motivo: motivoRecusa || null })
      setRecusar(null); setMotivo('')
      await recarregar(); ok(aprovar ? 'Documento aprovado.' : 'Documento recusado; a pessoa foi avisada.')
    } catch (e) { erro(e) }
  }
  async function definirRequisito(tipoId, exigido) {
    try { await api.put(`/pessoas/${p.id}/requisitos/${tipoId}`, { exigido }); await recarregar() } catch (e) { erro(e) }
  }

  async function irParaUpload() {
    try {
      const { data } = await api.post(`/pessoas/${p.id}/pasta`)
      const q = new URLSearchParams({ ambiente_id: data.ambiente_id, area_id: data.area_id, projeto_id: data.projeto_id,
        tipo_documento_id: data.tipo_documento_id })
      navigate(`/documentos/upload?${q}`)
    } catch (e) { erro(e) }
  }
  async function criarPasta() {
    try { await api.post(`/pessoas/${p.id}/pasta`); await Promise.all([pasta.recarregar(), recarregar()]); ok('Pasta criada no Documentos.') } catch (e) { erro(e) }
  }
  async function anexar(doc, arquivo) {
    const fd = new FormData()
    fd.append('arquivo', arquivo)
    try { await api.post(`/pessoas/${p.id}/documentos/${doc.id}/arquivo`, fd); await recarregar(); ok('Arquivo anexado.') } catch (e) { erro(e) }
  }
  async function confirmarRemocao() {
    try { await api.delete(`/pessoas/${p.id}/documentos/${remover.id}`); await recarregar() } catch (e) { erro(e) } finally { setRemover(null) }
  }

  const vigentes = p.documentos.filter(d => d.situacao !== 'substituido')
  const antigos = p.documentos.filter(d => d.situacao === 'substituido')
  return (
    <>
      {p.pendencias.length > 0 && (
        <div className="alert alert-orange">
          Pendências: {p.pendencias.map(x => `${x.tipo} (${MOTIVO_PENDENCIA[x.motivo] || x.motivo})`).join(', ')}
        </div>
      )}
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="flex justify-between items-center">
          <div className="section-title">Documentos e validades</div>
          {gerir && <button className="btn btn-primary btn-sm" type="button" onClick={() => setNovo({})}>+ Documento</button>}
        </div>
        <div className="table-wrap">
          <table>
            <thead><tr><th>Tipo</th><th>Número</th><th>Emissão</th><th>Validade</th><th>Situação</th><th>Arquivo</th><th /></tr></thead>
            <tbody>
              {vigentes.length === 0 && <tr><td colSpan={7} className="muted">Nenhum documento cadastrado.</td></tr>}
              {vigentes.map(d => (
                <tr key={d.id}>
                  <td><strong>{d.tipo}</strong>
                    {d.enviado_pela_pessoa && <div className="muted text-sm">enviado pela pessoa</div>}
                    {d.motivo_recusa && <div className="muted text-sm">Recusado: {d.motivo_recusa}</div>}
                    {d.observacao && <div className="muted text-sm">{d.observacao}</div>}</td>
                  <td>{d.numero || '—'}</td>
                  <td>{formatarData(d.emitido_em)}</td>
                  <td>{formatarData(d.valido_ate)}</td>
                  <td><SituacaoDocumento situacao={d.situacao} dias={d.dias_para_vencer} /></td>
                  <td>
                    {d.arquivo_id && <button className="btn btn-link" type="button" onClick={() => baixarDe(`/pessoas/${p.id}/arquivos/${d.arquivo_id}`, d.tipo)}>baixar</button>}
                    {d.documento_id && moduloAtivo(plat, 'documentos') && <Link to={`/documentos/${d.documento_id}`}> no Documentos</Link>}
                    {gerir && !d.arquivo_id && (
                      <label className="btn btn-link">anexar<input type="file" hidden onChange={e => e.target.files[0] && anexar(d, e.target.files[0])} /></label>
                    )}
                  </td>
                  <td>
                    {gerir && d.status === 'pendente' && <>
                      <button className="btn btn-primary btn-sm" type="button" onClick={() => analisar(d, true)}>Aprovar</button>
                      <button className="btn btn-secondary btn-sm" type="button" onClick={() => setRecusar(d)}>Recusar</button>
                    </>}
                    {gerir && d.status !== 'pendente' && <>
                      <button className="btn btn-ghost btn-sm" type="button" onClick={() => setNovo({ tipo_id: d.tipo_id || '', tipo: d.tipo, substitui_id: d.id })}>Renovar</button>
                      <button className="btn btn-danger-link" type="button" onClick={() => setRemover(d)}>Excluir</button>
                    </>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {antigos.length > 0 && <p className="muted text-sm">{antigos.length} versão(ões) anterior(es) substituída(s) por renovação.</p>}
      </div>

      <Requisitos p={p} tipos={tipos} gerir={gerir} onDefinir={definirRequisito} />

      {comPasta && (
        <div className="card">
          <div className="flex justify-between items-center">
            <div className="section-title">Pasta no Documentos</div>
            {!p.pasta_projeto_id && <button className="btn btn-secondary btn-sm" type="button" onClick={criarPasta}>Criar pasta</button>}
          </div>
          {p.pasta_projeto_id ? (
            <>
              <p className="muted text-sm">Os arquivos entram pelo upload do Documentos, com versionamento, OCR e busca. Só o RH vê esta pasta.</p>
              <ul className="lista-simples">
                {(pasta.dados?.documentos || []).map(d => (
                  <li key={d.id}><Link to={`/documentos/${d.id}`}><code>{d.codigo}</code> {d.nome}</Link>
                    <span className="muted text-sm"> · {formatarDataHora(d.criado_em)}</span></li>
                ))}
                {pasta.dados?.documentos?.length === 0 && <li className="muted">Pasta vazia.</li>}
              </ul>
              <button className="btn btn-secondary btn-sm" type="button" onClick={irParaUpload}>Enviar para a pasta</button>
            </>
          ) : <p className="muted text-sm">Crie a pasta para guardar contrato, ASO e certificados com versionamento.</p>}
        </div>
      )}

      {novo && <NovoDocumento p={p} tipos={tipos} inicial={novo} pasta={pasta.dados?.documentos || []}
                              onClose={() => setNovo(null)} onPronto={async () => { setNovo(null); await recarregar(); ok('Documento salvo.') }} />}
      {remover && <ConfirmModal title={`Excluir ${remover.tipo}?`} onConfirm={confirmarRemocao} onCancel={() => setRemover(null)} />}
      {recusar && (
        <Modal title={`Recusar ${recusar.tipo}`} onClose={() => setRecusar(null)}>
          <form onSubmit={e => { e.preventDefault(); analisar(recusar, false, motivo) }}>
            <Campo rotulo="Motivo (a pessoa vai ver)"><textarea className="form-control" required rows={3} value={motivo} onChange={e => setMotivo(e.target.value)} /></Campo>
            <button className="btn btn-danger" type="submit">Recusar</button>
          </form>
        </Modal>
      )}
    </>
  )
}

function Requisitos({ p, tipos, gerir, onDefinir }) {
  const [tipoExtra, setTipoExtra] = useState('')
  const exigidos = p.requisitos.filter(r => !r.dispensado)
  const dispensados = p.requisitos.filter(r => r.dispensado)
  const ids = new Set(p.requisitos.map(r => r.tipo_id))
  return (
    <div className="card" style={{ marginBottom: 16 }}>
      <div className="section-title">O que esta pessoa precisa entregar</div>
      <p className="muted text-sm">Vem do vínculo e da unidade (configurados pela empresa em Cadastros de pessoas), mais as exceções desta ficha.</p>
      {exigidos.length === 0 && <p className="muted">Nada exigido.</p>}
      <ul className="lista-simples">
        {exigidos.map(r => (
          <li key={r.tipo_id} className="flex justify-between items-center">
            <span>{r.tipo} <span className="badge badge-gray">{r.origem === 'regra' ? 'pelo vínculo/unidade' : 'exigido nesta ficha'}</span></span>
            {gerir && (r.origem === 'regra'
              ? <button className="btn btn-ghost btn-sm" type="button" onClick={() => onDefinir(r.tipo_id, false)}>Dispensar</button>
              : <button className="btn btn-ghost btn-sm" type="button" onClick={() => onDefinir(r.tipo_id, null)}>Não exigir</button>)}
          </li>
        ))}
        {dispensados.map(r => (
          <li key={r.tipo_id} className="flex justify-between items-center muted">
            <span><s>{r.tipo}</s> dispensado{r.observacao ? ` (${r.observacao})` : ''}</span>
            {gerir && <button className="btn btn-ghost btn-sm" type="button" onClick={() => onDefinir(r.tipo_id, null)}>Voltar a exigir</button>}
          </li>
        ))}
      </ul>
      {gerir && (
        <form className="flex gap-2" style={{ marginTop: 8 }} onSubmit={e => { e.preventDefault(); if (tipoExtra) { onDefinir(Number(tipoExtra), true); setTipoExtra('') } }}>
          <select className="input" aria-label="Exigir também" value={tipoExtra} onChange={e => setTipoExtra(e.target.value)}>
            <option value="">Exigir também…</option>
            {tipos.filter(t => !ids.has(t.id)).map(t => <option key={t.id} value={t.id}>{t.nome}</option>)}
          </select>
          <button className="btn btn-secondary btn-sm" type="submit" disabled={!tipoExtra}>Exigir</button>
        </form>
      )}
    </div>
  )
}

function NovoDocumento({ p, tipos, inicial, pasta, onClose, onPronto }) {
  const [f, setF] = useState({ tipo_id: '', tipo: '', numero: '', orgao_emissor: '', emitido_em: '', valido_ate: '', observacao: '', documento_id: '', ...inicial })
  const [erro, setErro] = useState('')
  const tipoSel = tipos.find(t => String(t.id) === String(f.tipo_id))
  const mudar = c => e => setF(x => ({ ...x, [c]: e.target.value }))

  async function salvar(e) {
    e.preventDefault()
    const dados = { ...f, tipo_id: f.tipo_id ? Number(f.tipo_id) : null, documento_id: f.documento_id ? Number(f.documento_id) : null }
    for (const k of Object.keys(dados)) if (dados[k] === '') dados[k] = null
    try { await api.post(`/pessoas/${p.id}/documentos`, dados); onPronto() } catch (err) { setErro(mensagemErro(err)) }
  }
  return (
    <Modal title={inicial.substitui_id ? `Renovar ${inicial.tipo}` : 'Novo documento'} onClose={onClose}>
      <form onSubmit={salvar}>
        {erro && <div className="alert alert-error">{erro}</div>}
        <div className="grid-2" style={{ gap: 12 }}>
          <Campo rotulo="Tipo">
            <select className="form-control" value={f.tipo_id} onChange={mudar('tipo_id')}>
              <option value="">Outro (digitar)</option>
              {tipos.map(t => <option key={t.id} value={t.id}>{t.nome}{t.validade_meses ? ` (${t.validade_meses} meses)` : ''}</option>)}
            </select>
          </Campo>
          {!f.tipo_id && <Campo rotulo="Nome do tipo *"><input className="form-control" required value={f.tipo} onChange={mudar('tipo')} /></Campo>}
          <Campo rotulo="Número"><input className="form-control" value={f.numero} onChange={mudar('numero')} /></Campo>
          <Campo rotulo="Órgão emissor"><input className="form-control" value={f.orgao_emissor} onChange={mudar('orgao_emissor')} /></Campo>
          <Campo rotulo="Emissão"><input className="form-control" type="date" value={f.emitido_em} onChange={mudar('emitido_em')} /></Campo>
          <Campo rotulo="Válido até" ajuda={tipoSel?.validade_meses && !f.valido_ate ? `Calculado: emissão + ${tipoSel.validade_meses} meses` : undefined}>
            <input className="form-control" type="date" value={f.valido_ate} onChange={mudar('valido_ate')} />
          </Campo>
          {pasta.length > 0 && (
            <Campo rotulo="Arquivo na pasta do Documentos">
              <select className="form-control" value={f.documento_id} onChange={mudar('documento_id')}>
                <option value="">—</option>{pasta.map(d => <option key={d.id} value={d.id}>{d.codigo} {d.nome}</option>)}
              </select>
            </Campo>
          )}
        </div>
        <Campo rotulo="Observação"><input className="form-control" value={f.observacao} onChange={mudar('observacao')} /></Campo>
        <button className="btn btn-primary" type="submit">Salvar</button>
      </form>
    </Modal>
  )
}

function SeletorPessoa({ valor, onChange, excluir }) {
  const [busca, setBusca] = useState('')
  const [opcoes, setOpcoes] = useState([])
  useEffect(() => {
    if (busca.trim().length < 2) return undefined
    const t = setTimeout(() => api.get('/pessoas', { params: { busca, limit: 10, situacao: '' } })
      .then(r => setOpcoes(r.data.itens.filter(o => o.id !== excluir))).catch(() => {}), 300)
    return () => clearTimeout(t)
  }, [busca, excluir])
  return (
    <div>
      <input className="form-control" placeholder="Buscar pelo nome…" aria-label="Buscar pessoa" value={busca} onChange={e => setBusca(e.target.value)} />
      <select className="form-control" aria-label="Pessoa" value={valor} onChange={e => onChange(e.target.value)}>
        <option value="">— escolha —</option>{opcoes.map(o => <option key={o.id} value={o.id}>{o.nome}</option>)}
      </select>
    </div>
  )
}

function Familia({ p, editar, recarregar, ok, erro }) {
  const [f, setF] = useState({ relacionada_id: '', tipo: 'conjuge' })
  async function adicionar(e) {
    e.preventDefault()
    try {
      await api.post(`/pessoas/${p.id}/vinculos`, { relacionada_id: Number(f.relacionada_id), tipo: f.tipo })
      setF({ relacionada_id: '', tipo: 'conjuge' })
      await recarregar(); ok('Vínculo salvo nos dois sentidos.')
    } catch (err) { erro(err) }
  }
  async function remover(v) { try { await api.delete(`/pessoas/${p.id}/vinculos/${v.id}`); await recarregar() } catch (err) { erro(err) } }
  return (
    <div className="card">
      <ul className="lista-simples">
        {p.vinculos.length === 0 && <li className="muted">Nenhum vínculo cadastrado.</li>}
        {p.vinculos.map(v => (
          <li key={v.id} className="flex justify-between">
            <span>{NOME_VINCULO[v.tipo] || v.tipo}: <Link to={`/pessoas/${v.relacionada_id}`}>{v.relacionada_nome}</Link></span>
            {editar && <button className="btn btn-danger-link" type="button" onClick={() => remover(v)}>Remover</button>}
          </li>
        ))}
      </ul>
      {editar && (
        <form className="grid-3" style={{ gap: 12, marginTop: 12 }} onSubmit={adicionar}>
          <Campo rotulo="Pessoa"><SeletorPessoa valor={f.relacionada_id} excluir={p.id} onChange={v => setF(x => ({ ...x, relacionada_id: v }))} /></Campo>
          <Campo rotulo={`${p.nome.split(' ')[0]} é…`}>
            <select className="form-control" value={f.tipo} onChange={e => setF(x => ({ ...x, tipo: e.target.value }))}>
              {TIPOS_VINCULO.map(([v, n]) => <option key={v} value={v}>{n}</option>)}
            </select>
          </Campo>
          <div className="form-group" style={{ alignSelf: 'end' }}><button className="btn btn-primary" type="submit" disabled={!f.relacionada_id}>Adicionar</button></div>
        </form>
      )}
    </div>
  )
}

function GruposFuncoes({ p, plat, editar, recarregar, erro }) {
  const [funcao, setFuncao] = useState('')
  const [marco, setMarco] = useState({ marco: '', data: '' })
  async function addFuncao(e) {
    e.preventDefault()
    try { await api.post(`/pessoas/${p.id}/funcoes`, { funcao }); setFuncao(''); await recarregar() } catch (err) { erro(err) }
  }
  async function addMarco(e) {
    e.preventDefault()
    try { await api.post(`/pessoas/${p.id}/marcos`, { marco: marco.marco, data: marco.data || null }); setMarco({ marco: '', data: '' }); await recarregar() } catch (err) { erro(err) }
  }
  async function remover(tipo, item) { try { await api.delete(`/pessoas/${p.id}/${tipo}/${item.id}`); await recarregar() } catch (err) { erro(err) } }
  return (
    <div className="grid-3" style={{ gap: 16 }}>
      <div className="card">
        <div className="section-title">{rotulo(plat, 'grupo', true)}</div>
        <ul className="lista-simples">
          {p.grupos.length === 0 && <li className="muted">Nenhum.</li>}
          {p.grupos.map(g => <li key={g.grupo_id}><Link to={`/pessoas/grupos?grupo=${g.grupo_id}`}>{g.grupo_nome}</Link>{g.funcao && <span className="muted"> · {g.funcao}</span>}</li>)}
        </ul>
      </div>
      <div className="card">
        <div className="section-title">Funções</div>
        <ul className="lista-simples">
          {p.funcoes.map(f => <li key={f.id} className="flex justify-between"><span>{f.funcao}</span>
            {editar && <button className="btn btn-danger-link" type="button" onClick={() => remover('funcoes', f)}>×</button>}</li>)}
        </ul>
        {editar && <form className="flex gap-1" onSubmit={addFuncao}><input className="form-control" aria-label="Nova função" placeholder="Ex.: Brigadista" required value={funcao} onChange={e => setFuncao(e.target.value)} /><button className="btn btn-secondary btn-sm" type="submit">+</button></form>}
      </div>
      <div className="card">
        <div className="section-title">Marcos</div>
        <ul className="timeline">
          {p.marcos.map(m => (
            <li key={m.id} className="timeline-item"><span className="timeline-dot" />
              <div className="timeline-content"><strong>{m.marco}</strong> <span className="timeline-meta">{formatarData(m.data)}</span>
                {editar && <button className="btn btn-danger-link" type="button" onClick={() => remover('marcos', m)}>×</button>}</div>
            </li>
          ))}
        </ul>
        {editar && (
          <form className="flex gap-1 flex-wrap" onSubmit={addMarco}>
            <input className="form-control" aria-label="Marco" placeholder="Ex.: Admissão" required value={marco.marco} onChange={e => setMarco(m => ({ ...m, marco: e.target.value }))} />
            <input className="form-control" aria-label="Data do marco" type="date" value={marco.data} onChange={e => setMarco(m => ({ ...m, data: e.target.value }))} />
            <button className="btn btn-secondary btn-sm" type="submit">+</button>
          </form>
        )}
      </div>
    </div>
  )
}

function Presencas({ p }) {
  const pr = p.presencas
  return (
    <div className="card">
      <div className="flex gap-3 flex-wrap" style={{ marginBottom: 12 }}>
        <span className="chip">Presenças: {pr.presente}</span>
        <span className="chip">Faltas: {pr.ausente}</span>
        <span className="chip">Justificadas: {pr.justificado}</span>
        <span className="chip chip-ativo">Frequência: {pr.taxa}%</span>
      </div>
      <div className="table-wrap">
        <table><thead><tr><th>Data</th><th>Encontro</th><th>Situação</th></tr></thead>
          <tbody>
            {pr.recentes.length === 0 && <tr><td colSpan={3} className="muted">Sem registros.</td></tr>}
            {pr.recentes.map(r => <tr key={r.encontro_id}><td>{formatarData(r.data)}</td><td>{r.titulo}</td><td>{r.status}</td></tr>)}
          </tbody></table>
      </div>
    </div>
  )
}

function CursosMateriais({ p }) {
  return (
    <div className="grid-2" style={{ gap: 16 }}>
      <div className="card">
        <div className="section-title">Cursos e turmas</div>
        <ul className="lista-simples">
          {p.matriculas.length === 0 && <li className="muted">Nenhuma matrícula.</li>}
          {p.matriculas.map(m => <li key={m.id}>{m.turma_nome} · <span className="muted">{m.situacao}{m.concluido_em ? ` em ${formatarData(m.concluido_em)}` : ''}</span></li>)}
        </ul>
      </div>
      <div className="card">
        <div className="section-title">Materiais entregues</div>
        <ul className="lista-simples">
          {p.entregas.length === 0 && <li className="muted">Nenhuma entrega.</li>}
          {p.entregas.map(e => <li key={e.id}>{e.material_nome} × {Number(e.quantidade)} · <span className="muted">{formatarData(e.entregue_em)}{e.devolvido_em ? ` · devolvido ${formatarData(e.devolvido_em)}` : ''}</span></li>)}
        </ul>
      </div>
    </div>
  )
}

function AtendimentoDaPessoa({ id }) {
  const { dados, carregando } = useDados(`/pessoas/${id}/atendimento`)
  if (carregando && !dados) return <Carregando />
  return (
    <div className="grid-2" style={{ gap: 16 }}>
      <div className="card">
        <div className="section-title">Conversas</div>
        <ul className="lista-simples">
          {dados?.conversas.length === 0 && <li className="muted">Nenhuma conversa.</li>}
          {dados?.conversas.map(c => <li key={c.id}><Link to={`/atendimento?conversa=${c.id}`}>#{c.id} · {c.canal}</Link>
            <span className="muted"> · {c.status} · {formatarDataHora(c.criado_em)}{c.avaliacao ? ` · nota ${c.avaliacao}` : ''}</span></li>)}
        </ul>
      </div>
      <div className="card">
        <div className="section-title">Pedidos</div>
        <ul className="lista-simples">
          {dados?.pedidos.length === 0 && <li className="muted">Nenhum pedido.</li>}
          {dados?.pedidos.map(x => <li key={x.id}><strong>{x.tipo}</strong> · {x.descricao} <span className="badge badge-gray">{x.status}</span></li>)}
        </ul>
      </div>
    </div>
  )
}

function Acesso({ p, recarregar, ok, erro }) {
  const { isAdmin } = useAuth()
  const perfis = useDados(isAdmin ? '/permissoes/perfis' : null).dados || []
  const [f, setF] = useState({ username: sugerirUsuario(p.email), email: p.email || '', senha: '', perfis: [] })
  const [modo, setModo] = useState('convite')
  const [gerado, setGerado] = useState(null)
  const [gerando, setGerando] = useState(false)

  if (!isAdmin) {
    return <div className="card"><p className="muted">{p.usuario_id ? 'Esta pessoa já tem login no sistema.' : 'Só administradores criam acessos.'}</p></div>
  }
  // Acabou de criar: mostra o convite antes do ramo "já tem login" (a ficha
  // recarregada já traz o usuario_id).
  if (gerado?.pessoa) {
    return (
      <div className="card" style={{ maxWidth: 680 }}>
        <div className="alert alert-success">Acesso criado. Usuário: <strong>{gerado.username}</strong>.</div>
        {gerado.convite
          ? <LinkSenha tipo="convite" link={gerado.convite.link} enviado={gerado.convite.enviado} email={f.email} expiraEm={gerado.convite.expira_em} />
          : <p>Entregue o usuário e a senha inicial à pessoa. Ela pode trocar a senha depois, em Conta → Trocar senha.</p>}
      </div>
    )
  }
  if (p.usuario_id) {
    async function novoLink() {
      setGerando(true)
      try { const r = await api.post(`/usuarios/${p.usuario_id}/redefinir-senha`); setGerado({ ...r.data, tipo: 'redefinicao' }) } catch (err) { erro(err) }
      setGerando(false)
    }
    return (
      <div className="card" style={{ maxWidth: 680 }}>
        <p>Esta pessoa já tem login no sistema. Perfis e bloqueio ficam em <Link to="/admin/usuarios">Usuários</Link> e <Link to="/admin/permissoes">Permissões</Link>.</p>
        {gerado
          ? <LinkSenha tipo={gerado.tipo} link={gerado.link} enviado={gerado.enviado} email={gerado.email} expiraEm={gerado.expira_em} />
          : <>
              <p className="muted text-sm">Esqueceu a senha ou não usou o convite a tempo? Gere um link novo: os anteriores deixam de valer.</p>
              <button className={`btn btn-secondary${gerando ? ' btn-loading' : ''}`} type="button" disabled={gerando} onClick={novoLink}>Gerar link para nova senha</button>
            </>}
      </div>
    )
  }
  async function conceder(e) {
    e.preventDefault()
    try {
      const corpo = { username: f.username, email: f.email || null, perfis: f.perfis, senha: modo === 'senha' ? f.senha : null }
      const r = await api.post(`/pessoas/${p.id}/acesso`, corpo)
      setGerado(r.data)
      await recarregar()
      ok(r.data.convite ? 'Acesso criado. Falta a pessoa criar a senha pelo convite.' : 'Acesso criado.')
    } catch (err) { erro(err) }
  }
  const alternar = nome => setF(x => ({ ...x, perfis: x.perfis.includes(nome) ? x.perfis.filter(n => n !== nome) : [...x.perfis, nome] }))
  return (
    <form className="card" style={{ maxWidth: 680 }} onSubmit={conceder}>
      <p className="muted text-sm">Cria o login desta pessoa: um só, para todos os módulos que os perfis dela permitirem.</p>
      <div className="grid-2" style={{ gap: 12 }}>
        <Campo rotulo="Usuário *"><input className="form-control" required minLength={3} autoComplete="off" value={f.username} onChange={e => setF(x => ({ ...x, username: e.target.value }))} /></Campo>
        <Campo rotulo="E-mail de login"><input className="form-control" type="email" required={modo === 'convite'} value={f.email} onChange={e => setF(x => ({ ...x, email: e.target.value }))} /></Campo>
      </div>
      <fieldset className="acesso-modo">
        <legend className="form-label">Senha</legend>
        <label className="perm-check"><input type="radio" name="modo" checked={modo === 'convite'} onChange={() => setModo('convite')} /> Enviar convite: a pessoa cria a própria senha <span className="badge badge-blue">recomendado</span></label>
        <label className="perm-check"><input type="radio" name="modo" checked={modo === 'senha'} onChange={() => setModo('senha')} /> Definir uma senha inicial agora</label>
      </fieldset>
      {modo === 'senha' && (
        <Campo rotulo="Senha inicial *"><input className="form-control" type="password" required minLength={8} autoComplete="new-password" value={f.senha} onChange={e => setF(x => ({ ...x, senha: e.target.value }))} /></Campo>
      )}
      <div className="kicker" style={{ margin: '8px 0' }}>Perfis</div>
      <div className="perm-grid">
        {perfis.filter(x => x.ativo !== false).map(x => (
          <label key={x.id} className="perm-check"><input type="checkbox" checked={f.perfis.includes(x.nome)} onChange={() => alternar(x.nome)} /> {x.nome}</label>
        ))}
      </div>
      <p className="muted text-sm">Sem perfil marcado, recebe o perfil padrão.</p>
      <button className="btn btn-primary" type="submit">{modo === 'convite' ? 'Criar acesso e gerar convite' : 'Criar acesso'}</button>
    </form>
  )
}

function sugerirUsuario(email) {
  return (email || '').split('@')[0].normalize('NFKD').replace(/[^\w.-]/g, '').toLowerCase()
}
