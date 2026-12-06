import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Background, Controls, MarkerType, ReactFlow } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { useTheme } from '../theme'
import api, { mensagemErro } from '../api'
import { paraFluxo } from '../lib/grafoRelacoes'

/**
 * Navegação gráfica das relações de um documento (FASE 50).
 *
 * O servidor devolve só o que o usuário lê — um nó ilegível nem aparece nem
 * é atravessado. Clicar num nó abre o documento. Carregado sob demanda (o
 * React Flow fica num chunk próprio).
 */
export default function GrafoRelacoes({ documentoId, tipos = [] }) {
  const [grafo, setGrafo] = useState(null)
  const [profundidade, setProfundidade] = useState(2)
  const [filtro, setFiltro] = useState([])
  const [erro, setErro] = useState('')
  const { tema } = useTheme()
  const nav = useNavigate()

  useEffect(() => {
    let vivo = true
    const params = { profundidade }
    if (filtro.length) params.tipos = filtro.join(',')
    api.get(`/engenharia/documentos/${documentoId}/grafo`, { params })
      .then(r => { if (vivo) { setGrafo(r.data); setErro('') } })
      .catch(e => { if (vivo) setErro(mensagemErro(e, 'Erro ao carregar o grafo')) })
    return () => { vivo = false }
  }, [documentoId, profundidade, filtro])

  const { nodes, edges } = paraFluxo(grafo)

  function alternar(tipo) {
    setFiltro(f => (f.includes(tipo) ? f.filter(t => t !== tipo) : [...f, tipo]))
  }

  return (
    <div>
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center', margin: '8px 0' }}>
        <label className="label" htmlFor="grafo-profundidade">Profundidade</label>
        <select id="grafo-profundidade" className="input" value={profundidade}
                onChange={e => setProfundidade(Number(e.target.value))}>
          {[1, 2, 3, 4].map(n => <option key={n} value={n}>{n}</option>)}
        </select>
        {tipos.map(t => (
          <label key={t.tipo} style={{ display: 'flex', gap: 4, alignItems: 'center', fontSize: 13 }}>
            <input type="checkbox" checked={filtro.includes(t.tipo)} onChange={() => alternar(t.tipo)} />
            {t.rotulo}
          </label>
        ))}
      </div>
      {erro && <div className="alert alert-error">{erro}</div>}
      {grafo?.truncado && (
        <div className="alert alert-info" role="note">
          O grafo foi limitado para continuar legível. Reduza a profundidade ou filtre por tipo.
        </div>
      )}
      {grafo && nodes.length <= 1 && (
        <p className="muted">Nenhuma relação visível a partir deste documento.</p>
      )}
      {grafo && nodes.length > 1 && (
        <div style={{ height: 480, border: '1px solid rgb(var(--c-line) / 0.2)' }}
             aria-label="Grafo de relações">
          <ReactFlow
            nodes={nodes}
            edges={edges.map(e => ({ ...e, markerEnd: { type: MarkerType.ArrowClosed } }))}
            colorMode={tema === 'dark' ? 'dark' : 'light'}
            fitView
            nodesConnectable={false}
            deleteKeyCode={null}
            onNodeClick={(_e, no) => nav(`/documentos/${no.id}`)}
            proOptions={{ hideAttribution: true }}
          >
            <Background gap={24} />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
      )}
      <p className="muted" style={{ fontSize: 12 }}>
        Clique num documento para abri-lo. Linha tracejada: substituição registrada no ciclo de vida.
      </p>
    </div>
  )
}
