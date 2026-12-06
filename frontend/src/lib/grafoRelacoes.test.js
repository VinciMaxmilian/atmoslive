import { describe, expect, it } from 'vitest'
import { ALTURA_LINHA, LARGURA_COLUNA, paraFluxo } from './grafoRelacoes'

const GRAFO = {
  raiz_id: 1,
  nos: [
    { id: 1, codigo: 'MD-001', titulo: 'Memorial', nivel: 0, raiz: true, revisao: 'B', status_documental: 'VIG' },
    { id: 2, codigo: 'DE-001', titulo: 'Desenho', nivel: 1, raiz: false, revisao: null, status_documental: 'VIG' },
    { id: 3, codigo: 'MD-000', titulo: 'Memorial antigo', nivel: 1, raiz: false, status_documental: 'SUB' },
  ],
  arestas: [
    { id: 9, origem: 2, destino: 1, tipo: 'depende_de', rotulo: 'depende de', derivada: false },
    { id: null, origem: 1, destino: 3, tipo: 'substitui', rotulo: 'substitui', derivada: true },
  ],
}

describe('paraFluxo', () => {
  it('posiciona em colunas por nível, centradas na raiz', () => {
    const { nodes } = paraFluxo(GRAFO)
    const pos = Object.fromEntries(nodes.map(n => [n.id, n.position]))
    expect(pos['1']).toEqual({ x: 0, y: 0 })
    expect(pos['2'].x).toBe(LARGURA_COLUNA)
    expect(pos['3'].y - pos['2'].y).toBe(ALTURA_LINHA)
    expect(pos['2'].y).toBe(-ALTURA_LINHA / 2)
  })

  it('rotula com código, revisão e título; destaca a raiz e esmaece o que saiu de uso', () => {
    const { nodes } = paraFluxo(GRAFO)
    const raiz = nodes.find(n => n.id === '1')
    expect(raiz.data.label).toBe('MD-001 · Rev B\nMemorial')
    expect(raiz.className).toContain('grafo-no-raiz')
    expect(nodes.find(n => n.id === '3').style.opacity).toBe(0.6)
  })

  it('arestas derivadas são tracejadas', () => {
    const { edges } = paraFluxo(GRAFO)
    expect(edges).toHaveLength(2)
    const sub = edges.find(e => e.data.tipo === 'substitui')
    expect(sub.style.strokeDasharray).toBeTruthy()
    expect(edges.find(e => e.data.tipo === 'depende_de').style.strokeDasharray).toBeUndefined()
    expect(sub.label).toBe('substitui')
  })

  it('sem grafo, nada', () => {
    expect(paraFluxo(null)).toEqual({ nodes: [], edges: [] })
  })
})
