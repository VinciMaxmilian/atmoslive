import { useCallback, useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { Link, useParams } from 'react-router-dom'
import {
  Background, Controls, MarkerType, MiniMap, ReactFlow, applyNodeChanges,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import Layout from '../components/Layout'
import { useTheme } from '../theme'
import ConfirmModal from '../components/ConfirmModal'
import api, { mensagemErro } from '../api'
import {
  MODOS_RESPONSAVEL, TIPOS_NO, acaoPadrao, lerCondicao, paraEdges, paraNodes,
  posicoesDe, proximaPosicao,
} from '../lib/workflowGrafo'

/**
 * Editor visual de workflow (FASE 10).
 *
 * O canvas só desenha e coleta intenção: toda gravação passa pelos mesmos
 * endpoints e validações do formulário, e o diagnóstico ("nó sem saída",
 * "automático sem saída automática"...) vem calculado do servidor. Regra
 * crítica não mora no navegador.
 *
 * Apagar só pelo painel, com confirmação — a tecla Delete está desligada:
 * apagar um nó leva junto as transições dele.
 */
export default function WorkflowEditor() {
  const { fluxoId } = useParams()
  const [grafo, setGrafo] = useState(null)
  const [nodes, setNodes] = useState([])
  const [edges, setEdges] = useState([])
  const [selecao, setSelecao] = useState(null)   // { tipo: 'no'|'transicao', id }
  const [conexao, setConexao] = useState(null)   // { source, target }
  const [catalogos, setCatalogos] = useState({ usuarios: [], grupos: [], perfis: [] })
  const { tema } = useTheme()
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  function flash(tipo, texto) {
    setMsg({ tipo, texto })
    setTimeout(() => setMsg({ tipo: '', texto: '' }), 5000)
  }

  const carregar = useCallback(async () => {
    try {
      const { data } = await api.get(`/workflow/fluxos/${fluxoId}/grafo`)
      setGrafo(data)
      setNodes(paraNodes(data.nos, data.problemas))
      setEdges(paraEdges(data.transicoes).map(e => ({
        ...e, markerEnd: { type: MarkerType.ArrowClosed },
      })))
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao carregar o fluxo'))
    }
  }, [fluxoId])

  useEffect(() => { carregar() }, [carregar])

  useEffect(() => {
    const lista = url => api.get(url).then(r => r.data).catch(() => [])
    Promise.all([lista('/usuarios'), lista('/permissoes/grupos'), lista('/permissoes/perfis')])
      .then(([usuarios, grupos, perfis]) => setCatalogos({ usuarios, grupos, perfis }))
  }, [])

  const onNodesChange = useCallback(
    changes => setNodes(atual => applyNodeChanges(
      // Remoção só pelo painel; posição e seleção passam.
      changes.filter(c => c.type !== 'remove'), atual,
    )),
    [],
  )

  async function salvarLayout(_evento, _no, arrastados) {
    // `nodes` ainda não reflete o fim do arrasto neste tick: sobrepõe os
    // arrastados com a posição final que o React Flow informa.
    const finais = new Map((arrastados || [_no]).filter(Boolean).map(n => [n.id, n]))
    const atuais = nodes.map(n => finais.get(n.id) || n)
    try {
      await api.put(`/workflow/fluxos/${fluxoId}/layout`, { posicoes: posicoesDe(atuais) })
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao salvar a posição'))
    }
  }

  async function adicionarNo(tipo, nome) {
    const pos = proximaPosicao(nodes)
    const ordem = grafo.nos.reduce((m, n) => Math.max(m, n.ordem || 0), 0) + 1
    try {
      await api.post('/workflow/atividades', {
        nome, tipo, fluxo_id: Number(fluxoId), ordem, pos_x: pos.x, pos_y: pos.y,
      })
      await carregar()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao criar o nó'))
    }
  }

  const noSelecionado = selecao?.tipo === 'no'
    ? grafo?.nos.find(n => n.id === selecao.id) : null
  const transicaoSelecionada = selecao?.tipo === 'transicao'
    ? grafo?.transicoes.find(t => t.id === selecao.id) : null

  if (!grafo) {
    return <Layout><p className="muted">Carregando…</p>{msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}</Layout>
  }

  const erros = grafo.problemas.filter(p => p.nivel === 'erro')
  const avisos = grafo.problemas.filter(p => p.nivel === 'aviso')

  return (
    <Layout>
      <div className="page-header" style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
        <h1>Fluxo {grafo.fluxo.numero} — {grafo.fluxo.nome}</h1>
        <Link to="/admin/workflow" className="btn btn-secondary btn-sm">Voltar à lista</Link>
      </div>

      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      <NovoNo onAdicionar={adicionarNo} />

      <div style={{ display: 'flex', gap: 16, alignItems: 'stretch', flexWrap: 'wrap' }}>
        <div className="card" style={{ flex: '1 1 600px', height: 560, padding: 0 }}
             aria-label="Diagrama do fluxo">
          <ReactFlow
            colorMode={tema === 'dark' ? 'dark' : 'light'}
            nodes={nodes}
            edges={edges}
            onNodesChange={onNodesChange}
            onNodeDragStop={salvarLayout}
            onConnect={c => setConexao({ source: Number(c.source), target: Number(c.target) })}
            onNodeClick={(_e, n) => setSelecao({ tipo: 'no', id: Number(n.id) })}
            onEdgeClick={(_e, e) => setSelecao({ tipo: 'transicao', id: Number(e.id) })}
            onPaneClick={() => setSelecao(null)}
            deleteKeyCode={null}
            fitView
          >
            <Background />
            <Controls />
            <MiniMap pannable zoomable />
          </ReactFlow>
        </div>

        <aside style={{ flex: '0 1 340px', minWidth: 280 }}>
          <Diagnostico erros={erros} avisos={avisos} nos={grafo.nos}
                       onSelecionar={id => setSelecao({ tipo: 'no', id })} />

          {noSelecionado && (
            <PainelNo
              key={noSelecionado.id} no={noSelecionado} catalogos={catalogos}
              flash={flash} onMudou={carregar} onFechar={() => setSelecao(null)}
            />
          )}
          {transicaoSelecionada && (
            <PainelTransicao
              key={transicaoSelecionada.id} transicao={transicaoSelecionada}
              nos={grafo.nos} flash={flash} onMudou={carregar}
              onFechar={() => setSelecao(null)}
            />
          )}
          {!selecao && (
            <p className="muted" style={{ fontSize: 13 }}>
              Arraste da borda de um nó até outro para criar uma transição.
              Clique num nó ou numa seta para configurar.
            </p>
          )}
        </aside>
      </div>

      {conexao && (
        <NovaTransicao
          conexao={conexao} nos={grafo.nos} flash={flash}
          onCriada={async () => { setConexao(null); await carregar() }}
          onCancelar={() => setConexao(null)}
        />
      )}
    </Layout>
  )
}

function NovoNo({ onAdicionar }) {
  const [tipo, setTipo] = useState('atividade')
  const [nome, setNome] = useState('')

  return (
    <form
      style={{ display: 'flex', gap: 10, margin: '12px 0', flexWrap: 'wrap' }}
      onSubmit={async e => {
        e.preventDefault()
        await onAdicionar(tipo, nome.trim())
        setNome('')
      }}
    >
      <select className="input" aria-label="Tipo do novo nó" value={tipo}
              onChange={e => setTipo(e.target.value)}>
        {TIPOS_NO.map(t => <option key={t.valor} value={t.valor}>{t.rotulo}</option>)}
      </select>
      <input className="input" aria-label="Nome do novo nó" placeholder="Nome do nó"
             required value={nome} onChange={e => setNome(e.target.value)} />
      <button className="btn btn-primary" type="submit" disabled={!nome.trim()}>+ Nó</button>
    </form>
  )
}

function Diagnostico({ erros, avisos, nos, onSelecionar }) {
  if (!erros.length && !avisos.length) {
    return <div className="alert alert-success" aria-label="Diagnóstico">Fluxo sem problemas estruturais.</div>
  }
  const nome = id => nos.find(n => n.id === id)?.nome
  return (
    <section className="card" aria-label="Diagnóstico" style={{ marginBottom: 12 }}>
      <h3 className="section-title" style={{ fontSize: 14 }}>
        Diagnóstico — {erros.length} erro(s), {avisos.length} aviso(s)
      </h3>
      <ul style={{ paddingLeft: 18, margin: 0, fontSize: 13 }}>
        {[...erros, ...avisos].map((p, i) => (
          <li key={i} style={{ color: p.nivel === 'erro' ? 'rgb(var(--c-perigo))' : 'rgb(var(--c-aviso))', marginBottom: 4 }}>
            {p.atividade_id != null
              ? <button type="button" className="link-button"
                        style={{ background: 'none', border: 0, padding: 0, color: 'inherit', textDecoration: 'underline', cursor: 'pointer' }}
                        onClick={() => onSelecionar(p.atividade_id)}
                        title={`Selecionar ${nome(p.atividade_id)}`}>
                  {p.mensagem}
                </button>
              : p.mensagem}
          </li>
        ))}
      </ul>
    </section>
  )
}

function PainelNo({ no, catalogos, flash, onMudou, onFechar }) {
  const [form, setForm] = useState({
    nome: no.nome, tipo: no.tipo, ordem: no.ordem ?? 0, descricao: no.descricao || '',
    modo_responsavel: no.modo_responsavel || 'qualquer',
    responsavel_id: no.responsavel_id ?? '', grupo_id: no.grupo_id ?? '',
    perfil_id: no.perfil_id ?? '', prazo_horas: no.prazo_horas ?? '',
    aviso_antecedencia_horas: no.aviso_antecedencia_horas ?? '',
  })
  const [excluindo, setExcluindo] = useState(false)

  const campo = nome => e => setForm({ ...form, [nome]: e.target.value })
  const num = v => (v === '' || v === null ? null : Number(v))
  const modo = MODOS_RESPONSAVEL.find(m => m.valor === form.modo_responsavel)
  const alvos = {
    responsavel_id: catalogos.usuarios.map(u => ({ id: u.id, nome: u.username })),
    grupo_id: catalogos.grupos.map(g => ({ id: g.id, nome: g.nome })),
    perfil_id: catalogos.perfis.map(p => ({ id: p.id, nome: p.nome })),
  }

  async function salvar(e) {
    e.preventDefault()
    try {
      await api.put(`/workflow/atividades/${no.id}`, {
        nome: form.nome, tipo: form.tipo, ordem: Number(form.ordem) || 0,
        descricao: form.descricao || null,
        modo_responsavel: form.modo_responsavel,
        responsavel_id: modo?.campo === 'responsavel_id' ? num(form.responsavel_id) : null,
        grupo_id: modo?.campo === 'grupo_id' ? num(form.grupo_id) : null,
        perfil_id: modo?.campo === 'perfil_id' ? num(form.perfil_id) : null,
        prazo_horas: num(form.prazo_horas),
        aviso_antecedencia_horas: num(form.aviso_antecedencia_horas),
      })
      await onMudou()
      flash('success', `Nó "${form.nome}" salvo.`)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao salvar o nó'))
    }
  }

  async function excluir() {
    setExcluindo(false)
    try {
      await api.delete(`/workflow/atividades/${no.id}`)
      onFechar()
      await onMudou()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao excluir o nó'))
    }
  }

  return (
    <form className="card" onSubmit={salvar} aria-label="Configurar nó">
      <h3 className="section-title" style={{ fontSize: 14 }}>Nó</h3>
      <label className="form-label">Nome
        <input className="input" value={form.nome} onChange={campo('nome')} required />
      </label>
      <label className="form-label">Tipo
        <select className="input" value={form.tipo} onChange={campo('tipo')}>
          {TIPOS_NO.map(t => <option key={t.valor} value={t.valor}>{t.rotulo}</option>)}
        </select>
      </label>
      <label className="form-label">Ordem
        <input className="input" type="number" value={form.ordem} onChange={campo('ordem')} />
      </label>
      <label className="form-label">Responsável
        <select className="input" value={form.modo_responsavel} onChange={campo('modo_responsavel')}>
          {MODOS_RESPONSAVEL.map(m => <option key={m.valor} value={m.valor}>{m.rotulo}</option>)}
        </select>
      </label>
      {modo?.campo && (
        <label className="form-label">Quem
          <select className="input" required value={form[modo.campo]} onChange={campo(modo.campo)}>
            <option value="">Selecione…</option>
            {alvos[modo.campo].map(a => <option key={a.id} value={a.id}>{a.nome}</option>)}
          </select>
        </label>
      )}
      <label className="form-label">Prazo (horas)
        <input className="input" type="number" min={1} value={form.prazo_horas}
               onChange={campo('prazo_horas')} />
      </label>
      <label className="form-label">Avisar antes (horas)
        <input className="input" type="number" min={1} value={form.aviso_antecedencia_horas}
               onChange={campo('aviso_antecedencia_horas')} />
      </label>
      <label className="form-label">Descrição
        <textarea className="input" rows={2} value={form.descricao} onChange={campo('descricao')} />
      </label>
      <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
        <button className="btn btn-primary" type="submit">Salvar nó</button>
        <button className="btn btn-danger" type="button" onClick={() => setExcluindo(true)}>
          Excluir nó
        </button>
      </div>
      {excluindo && (
        <ConfirmModal
          title="Excluir nó"
          message={`Excluir "${no.nome}"? As transições que saem e chegam nele também são removidas. Nó com documentos não pode ser excluído.`}
          onConfirm={excluir}
          onCancel={() => setExcluindo(false)}
        />
      )}
    </form>
  )
}

function PainelTransicao({ transicao, nos, flash, onMudou, onFechar }) {
  const [form, setForm] = useState({
    acao: transicao.acao, nome: transicao.nome || '', prioridade: transicao.prioridade,
    atividade_destino_id: transicao.atividade_destino_id,
    gera_nova_revisao: transicao.gera_nova_revisao,
    condicao: transicao.condicao_json ? JSON.stringify(transicao.condicao_json, null, 2) : '',
  })
  const [excluindo, setExcluindo] = useState(false)
  const campo = nome => e => setForm({ ...form, [nome]: e.target.value })

  async function salvar(e) {
    e.preventDefault()
    let condicao
    try {
      condicao = lerCondicao(form.condicao)
    } catch (err) {
      flash('error', err.message)
      return
    }
    try {
      await api.put(`/workflow/transicoes/${transicao.id}`, {
        acao: form.acao, nome: form.nome || null, prioridade: Number(form.prioridade),
        atividade_destino_id: Number(form.atividade_destino_id),
        gera_nova_revisao: form.gera_nova_revisao, condicao_json: condicao,
      })
      await onMudou()
      flash('success', 'Transição salva.')
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao salvar a transição'))
    }
  }

  async function excluir() {
    setExcluindo(false)
    try {
      await api.delete(`/workflow/transicoes/${transicao.id}`)
      onFechar()
      await onMudou()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao excluir a transição'))
    }
  }

  return (
    <form className="card" onSubmit={salvar} aria-label="Configurar transição">
      <h3 className="section-title" style={{ fontSize: 14 }}>
        {transicao.atividade_origem_nome} → {transicao.atividade_destino_nome}
      </h3>
      <label className="form-label">Ação
        <input className="input" value={form.acao} onChange={campo('acao')} required
               pattern="[a-z][a-z0-9_]{1,29}" title="minúsculas, números e _" />
      </label>
      <label className="form-label">Rótulo
        <input className="input" value={form.nome} onChange={campo('nome')} />
      </label>
      <label className="form-label">Destino
        <select className="input" value={form.atividade_destino_id}
                onChange={campo('atividade_destino_id')}>
          {nos.map(n => <option key={n.id} value={n.id}>{n.nome}</option>)}
        </select>
      </label>
      <label className="form-label">Prioridade (menor avalia primeiro)
        <input className="input" type="number" value={form.prioridade} onChange={campo('prioridade')} />
      </label>
      <label className="perm-check">
        <input type="checkbox" checked={form.gera_nova_revisao}
               onChange={e => setForm({ ...form, gera_nova_revisao: e.target.checked })} />
        Gera nova revisão
      </label>
      <label className="form-label">Condição (JSON, vazio = sempre)
        <textarea className="input" rows={4} value={form.condicao} onChange={campo('condicao')}
                  style={{ fontFamily: 'monospace', fontSize: 12 }}
                  placeholder='{"campo": "disciplina", "op": "==", "valor": "MEC"}' />
      </label>
      <p className="muted" style={{ fontSize: 12 }}>Hoje: {transicao.condicao_descrita}</p>
      <div style={{ display: 'flex', gap: 8 }}>
        <button className="btn btn-primary" type="submit">Salvar transição</button>
        <button className="btn btn-danger" type="button" onClick={() => setExcluindo(true)}>
          Excluir transição
        </button>
      </div>
      {excluindo && (
        <ConfirmModal
          title="Excluir transição"
          message={`Excluir "${transicao.acao}" de ${transicao.atividade_origem_nome} para ${transicao.atividade_destino_nome}?`}
          onConfirm={excluir}
          onCancel={() => setExcluindo(false)}
        />
      )}
    </form>
  )
}

function NovaTransicao({ conexao, nos, flash, onCriada, onCancelar }) {
  const origem = nos.find(n => n.id === conexao.source)
  const destino = nos.find(n => n.id === conexao.target)
  const [acao, setAcao] = useState(acaoPadrao(origem?.tipo))
  const [prioridade, setPrioridade] = useState(100)
  const [geraRevisao, setGeraRevisao] = useState(false)

  async function criar(e) {
    e.preventDefault()
    try {
      await api.post('/workflow/transicoes', {
        atividade_origem_id: conexao.source, atividade_destino_id: conexao.target,
        acao, prioridade: Number(prioridade), gera_nova_revisao: geraRevisao,
      })
      await onCriada()
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro ao criar a transição'))
    }
  }

  return (
    createPortal(<div className="modal-overlay" onClick={e => e.target === e.currentTarget && onCancelar()}>
      <form className="modal" onSubmit={criar} aria-label="Nova transição" style={{ maxWidth: 420 }}>
        <h3>Nova transição</h3>
        <p className="muted">{origem?.nome} → {destino?.nome}</p>
        <label className="form-label">Ação
          <input className="input" value={acao} onChange={e => setAcao(e.target.value)} required
                 list="acoes-comuns" pattern="[a-z][a-z0-9_]{1,29}" />
          <datalist id="acoes-comuns">
            <option value="aprovado" /><option value="reprovado" /><option value="automatico" />
          </datalist>
        </label>
        <label className="form-label">Prioridade
          <input className="input" type="number" value={prioridade}
                 onChange={e => setPrioridade(e.target.value)} />
        </label>
        <label className="perm-check">
          <input type="checkbox" checked={geraRevisao} onChange={e => setGeraRevisao(e.target.checked)} />
          Gera nova revisão
        </label>
        <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
          <button className="btn btn-primary" type="submit">Criar transição</button>
          <button className="btn btn-secondary" type="button" onClick={onCancelar}>Cancelar</button>
        </div>
      </form>
    </div>, document.body)
  )
}
