import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import Layout from '../../components/Layout'
import Modal from '../../components/Modal'
import Cadastro from '../../components/atmos/Cadastro'
import { Aviso, Campo, formatarData, formatarDataHora, useAviso, useDados } from '../../components/atmos/ui'
import api from '../../api'
import { pode, rotulo, usePlataforma } from '../../lib/plataforma'

const DIAS = [[0, 'Seg'], [1, 'Ter'], [2, 'Qua'], [3, 'Qui'], [4, 'Sex'], [5, 'Sáb'], [6, 'Dom']]
const NOME_DIA = Object.fromEntries(DIAS)

/** Pessoas para os selects (responsável, instrutor…). */
function usePessoasAtivas() {
  const { dados } = useDados('/pessoas', { situacao: 'ativo', limit: 500 })
  return (dados?.itens || []).map(p => [p.id, p.nome])
}

export function Unidades() {
  const plat = usePlataforma()
  const pessoas = usePessoasAtivas()
  const { dados: unidades } = useDados('/pessoas/unidades', { incluir_inativas: true })
  const plural = rotulo(plat, 'unidade', true)
  return (
    <Layout>
      <h1 className="page-title">{plural}</h1>
      <p className="muted">Filiais, congregações, núcleos — com {rotulo(plat, 'responsavel').toLowerCase()} e hierarquia. Quem é responsável vê as pessoas da sua {rotulo(plat, 'unidade').toLowerCase()} (e das de baixo) e faz a chamada dos encontros dela.</p>
      <Cadastro url="/pessoas/unidades" params={{ incluir_inativas: true }} podeEditar={pode(plat, 'pessoas:configurar')}
        rotuloNovo={`+ ${rotulo(plat, 'unidade')}`}
        colunas={[
          { rotulo: 'Nome', valor: u => <Link to={`/pessoas?unidade_id=${u.id}&situacao=ativo`}><strong>{u.nome}</strong></Link> },
          { rotulo: 'Tipo', valor: u => u.tipo || '—' },
          { rotulo: 'Acima', valor: u => unidades?.find(x => x.id === u.unidade_pai_id)?.nome || '—' },
          { rotulo: rotulo(plat, 'responsavel'), valor: u => u.responsavel_nome || '—' },
          { rotulo: 'Encontros', valor: u => [(u.dias_encontro || []).map(d => NOME_DIA[d]).join(', '), u.horario?.slice(0, 5)].filter(Boolean).join(' · ') || '—' },
          { rotulo: rotulo(plat, 'pessoa', true), valor: u => u.total_pessoas },
        ]}
        campos={[
          { nome: 'nome', rotulo: 'Nome', obrigatorio: true },
          { nome: 'codigo', rotulo: 'Código' },
          { nome: 'tipo', rotulo: 'Tipo', ajuda: 'Texto livre: filial, célula, núcleo…' },
          { nome: 'unidade_pai_id', rotulo: 'Fica abaixo de', tipo: 'select', numerico: true, opcoes: (unidades || []).map(u => [u.id, u.nome]) },
          { nome: 'responsavel_id', rotulo: rotulo(plat, 'responsavel'), tipo: 'select', numerico: true, opcoes: pessoas },
          { nome: 'anfitriao_id', rotulo: 'Anfitrião', tipo: 'select', numerico: true, opcoes: pessoas },
          { nome: 'cep', rotulo: 'CEP' }, { nome: 'endereco', rotulo: 'Endereço' }, { nome: 'numero', rotulo: 'Número' },
          { nome: 'bairro', rotulo: 'Bairro' }, { nome: 'cidade', rotulo: 'Cidade' }, { nome: 'uf', rotulo: 'UF' },
          { nome: 'dias_encontro', rotulo: 'Dias de encontro', tipo: 'multi', opcoes: DIAS },
          { nome: 'horario', rotulo: 'Horário', tipo: 'hora' },
          { nome: 'ativo', rotulo: 'Ativa', tipo: 'bool' },
        ]} />
    </Layout>
  )
}

export function Grupos() {
  const plat = usePlataforma()
  const pessoas = usePessoasAtivas()
  const unidades = useDados('/pessoas/unidades').dados || []
  const [params, setParams] = useSearchParams()
  const grupoAberto = params.get('grupo')
  return (
    <Layout>
      <h1 className="page-title">{rotulo(plat, 'grupo', true)}</h1>
      <Cadastro url="/pessoas/grupos" params={{ incluir_inativos: true }} podeEditar={pode(plat, 'pessoas:configurar')}
        rotuloNovo={`+ ${rotulo(plat, 'grupo')}`}
        colunas={[
          { rotulo: 'Nome', valor: g => <strong>{g.nome}</strong> },
          { rotulo: rotulo(plat, 'responsavel'), valor: g => g.responsavel_nome || '—' },
          { rotulo: 'Membros', valor: g => g.total_membros },
        ]}
        acoes={g => <button className="btn btn-ghost btn-sm" type="button" onClick={() => setParams({ grupo: g.id })}>Membros</button>}
        campos={[
          { nome: 'nome', rotulo: 'Nome', obrigatorio: true },
          { nome: 'responsavel_id', rotulo: rotulo(plat, 'responsavel'), tipo: 'select', numerico: true, opcoes: pessoas },
          { nome: 'unidade_id', rotulo: rotulo(plat, 'unidade'), tipo: 'select', numerico: true, opcoes: unidades.map(u => [u.id, u.nome]) },
          { nome: 'descricao', rotulo: 'Descrição', tipo: 'area' },
          { nome: 'ativo', rotulo: 'Ativo', tipo: 'bool' },
        ]} />
      {grupoAberto && <Membros grupoId={grupoAberto} pessoas={pessoas} onClose={() => setParams({})} podeEditar={pode(plat, 'pessoas:editar')} />}
    </Layout>
  )
}

function Membros({ grupoId, pessoas, onClose, podeEditar }) {
  const { dados, recarregar } = useDados(`/pessoas/grupos/${grupoId}/membros`)
  const [f, setF] = useState({ pessoa_id: '', funcao: '' })
  const { aviso, erro } = useAviso()
  async function adicionar(e) {
    e.preventDefault()
    try { await api.post(`/pessoas/grupos/${grupoId}/membros`, { pessoa_id: Number(f.pessoa_id), funcao: f.funcao || null }); setF({ pessoa_id: '', funcao: '' }); await recarregar() } catch (err) { erro(err) }
  }
  async function remover(m) { try { await api.delete(`/pessoas/grupos/${grupoId}/membros/${m.pessoa_id}`); await recarregar() } catch (err) { erro(err) } }
  return (
    <Modal title="Membros" onClose={onClose} maxWidth={620}>
      <Aviso aviso={aviso} />
      <ul className="lista-simples">
        {dados?.length === 0 && <li className="muted">Sem membros.</li>}
        {dados?.map(m => (
          <li key={m.id} className="flex justify-between">
            <span><Link to={`/pessoas/${m.pessoa_id}`}>{m.pessoa_nome}</Link>{m.funcao && <span className="muted"> · {m.funcao}</span>}</span>
            {podeEditar && <button className="btn btn-danger-link" type="button" onClick={() => remover(m)}>Remover</button>}
          </li>
        ))}
      </ul>
      {podeEditar && (
        <form className="flex gap-2 flex-wrap" style={{ marginTop: 12 }} onSubmit={adicionar}>
          <select className="input" required aria-label="Pessoa" value={f.pessoa_id} onChange={e => setF(x => ({ ...x, pessoa_id: e.target.value }))}>
            <option value="">Pessoa…</option>{pessoas.map(([id, nome]) => <option key={id} value={id}>{nome}</option>)}
          </select>
          <input className="input" placeholder="Função no grupo" aria-label="Função" value={f.funcao} onChange={e => setF(x => ({ ...x, funcao: e.target.value }))} />
          <button className="btn btn-primary btn-sm" type="submit">Adicionar</button>
        </form>
      )}
    </Modal>
  )
}

export function Cursos() {
  const plat = usePlataforma()
  const pessoas = usePessoasAtivas()
  const cursos = useDados('/pessoas/cursos', { incluir_inativos: true })
  const unidades = useDados('/pessoas/unidades').dados || []
  const [turma, setTurma] = useState(null)
  const configurar = pode(plat, 'pessoas:configurar')
  return (
    <Layout>
      <h1 className="page-title">{rotulo(plat, 'curso', true)}</h1>
      <p className="muted">Com validade em meses, concluir a turma gera o certificado com vencimento na ficha da pessoa (ex.: NR-35 a cada 24 meses).</p>
      <Cadastro titulo={rotulo(plat, 'curso', true)} url="/pessoas/cursos" params={{ incluir_inativos: true }} podeEditar={configurar}
        onSalvo={cursos.recarregar}
        colunas={[
          { rotulo: 'Nome', valor: c => <strong>{c.nome}</strong> },
          { rotulo: 'Carga horária', valor: c => c.carga_horaria ? `${c.carga_horaria} h` : '—' },
          { rotulo: 'Validade', valor: c => c.validade_meses ? `${c.validade_meses} meses` : 'não vence' },
        ]}
        campos={[
          { nome: 'nome', rotulo: 'Nome', obrigatorio: true },
          { nome: 'carga_horaria', rotulo: 'Carga horária (h)', tipo: 'numero', minimo: 0 },
          { nome: 'validade_meses', rotulo: 'Validade do certificado (meses)', tipo: 'numero', minimo: 1 },
          { nome: 'descricao', rotulo: 'Descrição', tipo: 'area' },
          { nome: 'ativo', rotulo: 'Ativo', tipo: 'bool' },
        ]} />
      <Cadastro titulo={rotulo(plat, 'turma', true)} url="/pessoas/turmas" params={{ incluir_inativas: true }} podeEditar={configurar}
        rotuloNovo={`+ ${rotulo(plat, 'turma')}`}
        colunas={[
          { rotulo: 'Turma', valor: t => <strong>{t.nome}</strong> },
          { rotulo: rotulo(plat, 'curso'), valor: t => t.curso_nome },
          { rotulo: 'Período', valor: t => `${formatarData(t.inicio)} – ${formatarData(t.fim)}` },
          { rotulo: 'Matrículas', valor: t => t.total_matriculas },
        ]}
        acoes={t => <button className="btn btn-ghost btn-sm" type="button" onClick={() => setTurma(t)}>Matrículas</button>}
        campos={[
          { nome: 'curso_id', rotulo: rotulo(plat, 'curso'), tipo: 'select', numerico: true, obrigatorio: true, opcoes: (cursos.dados || []).map(c => [c.id, c.nome]) },
          { nome: 'nome', rotulo: 'Nome', obrigatorio: true },
          { nome: 'inicio', rotulo: 'Início', tipo: 'data' }, { nome: 'fim', rotulo: 'Fim', tipo: 'data' },
          { nome: 'instrutor_id', rotulo: 'Instrutor', tipo: 'select', numerico: true, opcoes: pessoas },
          { nome: 'unidade_id', rotulo: rotulo(plat, 'unidade'), tipo: 'select', numerico: true, opcoes: unidades.map(u => [u.id, u.nome]) },
          { nome: 'ativo', rotulo: 'Ativa', tipo: 'bool' },
        ]} />
      {turma && <Matriculas turma={turma} pessoas={pessoas} podeEditar={pode(plat, 'pessoas:editar')} onClose={() => setTurma(null)} />}
    </Layout>
  )
}

function Matriculas({ turma, pessoas, podeEditar, onClose }) {
  const { dados, recarregar } = useDados(`/pessoas/turmas/${turma.id}/matriculas`)
  const [pessoaId, setPessoaId] = useState('')
  const { aviso, ok, erro } = useAviso()
  async function matricular(e) {
    e.preventDefault()
    try { await api.post(`/pessoas/turmas/${turma.id}/matriculas`, { pessoa_id: Number(pessoaId) }); setPessoaId(''); await recarregar() } catch (err) { erro(err) }
  }
  async function situacao(m, s) {
    try {
      await api.put(`/pessoas/matriculas/${m.id}`, { situacao: s })
      await recarregar()
      if (s === 'concluido') ok('Concluído. Se o curso tem validade, o certificado foi para a ficha.')
    } catch (err) { erro(err) }
  }
  return (
    <Modal title={`Matrículas — ${turma.nome}`} onClose={onClose} maxWidth={720}>
      <Aviso aviso={aviso} />
      <div className="table-wrap">
        <table><thead><tr><th>Pessoa</th><th>Situação</th><th /></tr></thead>
          <tbody>
            {dados?.length === 0 && <tr><td colSpan={3} className="muted">Ninguém matriculado.</td></tr>}
            {dados?.map(m => (
              <tr key={m.id}>
                <td><Link to={`/pessoas/${m.pessoa_id}`}>{m.pessoa_nome}</Link></td>
                <td>{m.situacao}{m.concluido_em && ` em ${formatarData(m.concluido_em)}`}</td>
                <td>{podeEditar && m.situacao === 'matriculado' && <>
                  <button className="btn btn-primary btn-sm" type="button" onClick={() => situacao(m, 'concluido')}>Concluir</button>
                  <button className="btn btn-ghost btn-sm" type="button" onClick={() => situacao(m, 'desistente')}>Desistiu</button>
                </>}</td>
              </tr>
            ))}
          </tbody></table>
      </div>
      {podeEditar && (
        <form className="flex gap-2" style={{ marginTop: 12 }} onSubmit={matricular}>
          <select className="input" required aria-label="Pessoa" value={pessoaId} onChange={e => setPessoaId(e.target.value)}>
            <option value="">Pessoa…</option>{pessoas.map(([id, nome]) => <option key={id} value={id}>{nome}</option>)}
          </select>
          <button className="btn btn-primary btn-sm" type="submit">Matricular</button>
        </form>
      )}
    </Modal>
  )
}

export function Materiais() {
  const plat = usePlataforma()
  const pessoas = usePessoasAtivas()
  const materiais = useDados('/pessoas/materiais')
  const entregas = useDados('/pessoas/entregas')
  const [f, setF] = useState({ material_id: '', pessoa_id: '', quantidade: 1, entregue_em: new Date().toISOString().slice(0, 10) })
  const { aviso, ok, erro } = useAviso()
  const editar = pode(plat, 'pessoas:editar')

  async function entregar(e) {
    e.preventDefault()
    try {
      await api.post('/pessoas/entregas', { ...f, material_id: Number(f.material_id), pessoa_id: Number(f.pessoa_id) })
      await entregas.recarregar(); ok('Entrega registrada.')
    } catch (err) { erro(err) }
  }
  async function devolver(en) { try { await api.post(`/pessoas/entregas/${en.id}/devolucao`); await entregas.recarregar() } catch (err) { erro(err) } }

  return (
    <Layout>
      <h1 className="page-title">Materiais e entregas</h1>
      <Aviso aviso={aviso} />
      <Cadastro titulo="Materiais" url="/pessoas/materiais" params={{ incluir_inativos: true }} podeEditar={pode(plat, 'pessoas:configurar')}
        onSalvo={materiais.recarregar}
        colunas={[{ rotulo: 'Material', valor: m => <strong>{m.nome}</strong> }, { rotulo: 'Código/CA', valor: m => m.codigo || '—' },
          { rotulo: 'Unidade', valor: m => m.unidade_medida || '—' }]}
        campos={[{ nome: 'nome', rotulo: 'Nome', obrigatorio: true }, { nome: 'codigo', rotulo: 'Código / CA do EPI' },
          { nome: 'unidade_medida', rotulo: 'Unidade de medida' }, { nome: 'descricao', rotulo: 'Descrição', tipo: 'area' },
          { nome: 'ativo', rotulo: 'Ativo', tipo: 'bool' }]} />
      {editar && (
        <form className="card" style={{ marginBottom: 16 }} onSubmit={entregar}>
          <div className="section-title">Registrar entrega</div>
          <div className="grid-3" style={{ gap: 12 }}>
            <Campo rotulo="Material *"><select className="form-control" required value={f.material_id} onChange={e => setF(x => ({ ...x, material_id: e.target.value }))}>
              <option value="" />{(materiais.dados || []).map(m => <option key={m.id} value={m.id}>{m.nome}</option>)}</select></Campo>
            <Campo rotulo="Para *"><select className="form-control" required value={f.pessoa_id} onChange={e => setF(x => ({ ...x, pessoa_id: e.target.value }))}>
              <option value="" />{pessoas.map(([id, nome]) => <option key={id} value={id}>{nome}</option>)}</select></Campo>
            <Campo rotulo="Quantidade"><input className="form-control" type="number" min="0.01" step="0.01" value={f.quantidade} onChange={e => setF(x => ({ ...x, quantidade: e.target.value }))} /></Campo>
            <Campo rotulo="Data"><input className="form-control" type="date" required value={f.entregue_em} onChange={e => setF(x => ({ ...x, entregue_em: e.target.value }))} /></Campo>
          </div>
          <button className="btn btn-primary" type="submit">Registrar</button>
        </form>
      )}
      <div className="card">
        <div className="section-title">Entregas</div>
        <div className="table-wrap">
          <table><thead><tr><th>Data</th><th>Material</th><th>Pessoa</th><th>Qtd.</th><th>Devolução</th></tr></thead>
            <tbody>
              {entregas.dados?.length === 0 && <tr><td colSpan={5} className="muted">Nenhuma entrega.</td></tr>}
              {entregas.dados?.map(en => (
                <tr key={en.id}>
                  <td>{formatarData(en.entregue_em)}</td><td>{en.material_nome}</td>
                  <td><Link to={`/pessoas/${en.pessoa_id}`}>{en.pessoa_nome}</Link></td><td>{Number(en.quantidade)}</td>
                  <td>{en.devolvido_em ? formatarData(en.devolvido_em) : editar ? <button className="btn btn-ghost btn-sm" type="button" onClick={() => devolver(en)}>Registrar devolução</button> : '—'}</td>
                </tr>
              ))}
            </tbody></table>
        </div>
      </div>
    </Layout>
  )
}

export function Comunicados() {
  const plat = usePlataforma()
  const unidades = useDados('/pessoas/unidades').dados || []
  const configurar = pode(plat, 'pessoas:configurar')
  const { dados } = useDados('/pessoas/comunicados')
  return (
    <Layout>
      <h1 className="page-title">{rotulo(plat, 'comunicado', true)}</h1>
      {configurar ? (
        <Cadastro url="/pessoas/comunicados" podeEditar
          colunas={[{ rotulo: 'Título', valor: c => <strong>{c.titulo}</strong> },
            { rotulo: 'Situação', valor: c => <span className={`badge ${c.status === 'publicado' ? 'badge-green' : 'badge-gray'}`}>{c.status}</span> },
            { rotulo: 'Publicado em', valor: c => formatarDataHora(c.publicado_em) }]}
          campos={[{ nome: 'titulo', rotulo: 'Título', obrigatorio: true },
            { nome: 'status', rotulo: 'Situação', tipo: 'select', obrigatorio: true, padrao: 'rascunho',
              opcoes: [['rascunho', 'Rascunho'], ['publicado', 'Publicado'], ['arquivado', 'Arquivado']] },
            { nome: 'unidade_id', rotulo: rotulo(plat, 'unidade'), tipo: 'select', numerico: true, opcoes: unidades.map(u => [u.id, u.nome]) },
            { nome: 'conteudo', rotulo: 'Texto', tipo: 'area', obrigatorio: true }]} />
      ) : (
        <div className="flex" style={{ flexDirection: 'column', gap: 12 }}>
          {dados?.length === 0 && <p className="muted">Nenhum comunicado.</p>}
          {dados?.map(c => (
            <article key={c.id} className="card">
              <span className="kicker">{formatarDataHora(c.publicado_em)}</span>
              <h3 className="section-title">{c.titulo}</h3>
              <p style={{ whiteSpace: 'pre-wrap' }}>{c.conteudo}</p>
            </article>
          ))}
        </div>
      )}
    </Layout>
  )
}

/** Vínculos (CLT, estagiário, consultor…) e o que cada um precisa entregar. */
export function Configuracao() {
  const plat = usePlataforma()
  const categorias = useDados('/pessoas/categorias', { incluir_inativos: true })
  const tipos = useDados('/pessoas/tipos-documento', { incluir_inativos: true })
  const unidades = useDados('/pessoas/unidades').dados || []
  const configurar = pode(plat, 'pessoas:configurar')
  const [catSel, setCatSel] = useState(null)

  return (
    <Layout>
      <h1 className="page-title">Cadastros de {rotulo(plat, 'pessoa', true).toLowerCase()}</h1>
      <p className="muted">A empresa decide quem entrega o quê: separe as pessoas por {rotulo(plat, 'categoria').toLowerCase()} (CLT, estagiário, consultor…) e marque os documentos de cada um.</p>
      <Cadastro titulo={rotulo(plat, 'categoria', true)} url="/pessoas/categorias" params={{ incluir_inativos: true }} podeEditar={configurar}
        onSalvo={categorias.recarregar} rotuloNovo={`+ ${rotulo(plat, 'categoria')}`}
        colunas={[{ rotulo: 'Nome', valor: c => <strong>{c.nome}</strong> }, { rotulo: 'Descrição', valor: c => c.descricao || '—' }]}
        acoes={c => <button className="btn btn-secondary btn-sm" type="button" onClick={() => setCatSel(c)}>Documentos exigidos</button>}
        campos={[{ nome: 'nome', rotulo: 'Nome', obrigatorio: true }, { nome: 'descricao', rotulo: 'Descrição' },
          { nome: 'ativo', rotulo: 'Ativa', tipo: 'bool' }]} />
      <Cadastro titulo="Tipos de documento" url="/pessoas/tipos-documento" params={{ incluir_inativos: true }} podeEditar={configurar}
        onSalvo={tipos.recarregar}
        colunas={[
          { rotulo: 'Documento', valor: t => <><strong>{t.nome}</strong>{t.descricao && <div className="muted text-sm">{t.descricao}</div>}</> },
          { rotulo: 'Validade', valor: t => t.validade_meses ? `${t.validade_meses} meses` : 'não vence' },
          { rotulo: 'Exigido de', valor: t => !t.obrigatorio ? <span className="muted">ninguém (opcional)</span>
            : [t.categorias?.length ? (categorias.dados || []).filter(c => t.categorias.includes(c.id)).map(c => c.nome).join(', ') : 'todos os vínculos',
               t.unidades?.length ? `em ${unidades.filter(u => t.unidades.includes(u.id)).map(u => u.nome).join(', ')}` : null].filter(Boolean).join(' ') },
          { rotulo: 'Pessoa envia', valor: t => t.permite_envio ? 'sim' : 'não' },
        ]}
        campos={[
          { nome: 'nome', rotulo: 'Nome', obrigatorio: true },
          { nome: 'validade_meses', rotulo: 'Validade (meses)', tipo: 'numero', minimo: 1, ajuda: 'Vazio = não vence' },
          { nome: 'descricao', rotulo: 'Instrução para quem envia', tipo: 'area' },
          { nome: 'obrigatorio', rotulo: 'Exigido', tipo: 'bool', padrao: false },
          { nome: 'categorias', rotulo: `Exigido de (${rotulo(plat, 'categoria', true).toLowerCase()}) — vazio = todos`, tipo: 'multi', opcoes: (categorias.dados || []).map(c => [c.id, c.nome]) },
          { nome: 'unidades', rotulo: `Só em (${rotulo(plat, 'unidade', true).toLowerCase()}) — vazio = todas`, tipo: 'multi', opcoes: unidades.map(u => [u.id, u.nome]) },
          { nome: 'permite_envio', rotulo: 'A própria pessoa pode enviar', tipo: 'bool' },
          { nome: 'ativo', rotulo: 'Ativo', tipo: 'bool' },
        ]} />
      {catSel && <Exigidos categoria={catSel} tipos={tipos.dados || []} podeEditar={configurar}
                           onClose={() => { setCatSel(null); tipos.recarregar() }} />}
    </Layout>
  )
}

function Exigidos({ categoria, tipos, podeEditar, onClose }) {
  const [sel, setSel] = useState(null)
  const { aviso, ok, erro } = useAviso()
  useEffect(() => {
    api.get(`/pessoas/categorias/${categoria.id}/documentos-exigidos`).then(r => setSel(new Set(r.data.tipo_ids))).catch(e => erro(e))
  }, [categoria.id, erro])
  async function salvar() {
    try {
      const r = await api.put(`/pessoas/categorias/${categoria.id}/documentos-exigidos`, { tipo_ids: [...sel] })
      setSel(new Set(r.data.tipo_ids)); ok('Salvo. As pendências das pessoas deste vínculo já refletem a lista.')
    } catch (e) { erro(e) }
  }
  const alternar = id => setSel(s => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n })
  return (
    <Modal title={`Documentos exigidos — ${categoria.nome}`} onClose={onClose} maxWidth={620}>
      <Aviso aviso={aviso} />
      {!sel ? <p className="muted">Carregando…</p> : (
        <>
          <div className="perm-grid">
            {tipos.filter(t => t.ativo && !t.unidades?.length).map(t => (
              <label key={t.id} className="perm-check">
                <input type="checkbox" disabled={!podeEditar} checked={sel.has(t.id)} onChange={() => alternar(t.id)} /> {t.nome}
              </label>
            ))}
          </div>
          <p className="muted text-sm">Documentos exigidos só em certas unidades são editados no próprio tipo.</p>
          {podeEditar && <button className="btn btn-primary" type="button" onClick={salvar}>Salvar</button>}
        </>
      )}
    </Modal>
  )
}
