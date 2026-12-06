/**
 * Grafo de relações (FASE 50) → nós e arestas do React Flow.
 *
 * Função pura, testada à parte. O layout é em colunas por distância até o
 * documento de origem (o `nivel` que o servidor calcula na busca em largura):
 * dá para ler da esquerda para a direita "o que está a um salto, a dois…",
 * sem depender de biblioteca de layout.
 */
export const LARGURA_COLUNA = 300
export const ALTURA_LINHA = 96

// Diferenciação por traço, não por cor (sistema monocromático): a derivada
// (`substitui`, que vem do ciclo de vida) é tracejada.
const TRACO = { derivada: '6 4', gravada: undefined }

function resumir(texto, max = 42) {
  if (!texto) return ''
  return texto.length > max ? `${texto.slice(0, max - 1)}…` : texto
}

export function paraFluxo(grafo) {
  if (!grafo) return { nodes: [], edges: [] }
  const porNivel = new Map()
  for (const n of grafo.nos) {
    if (!porNivel.has(n.nivel)) porNivel.set(n.nivel, [])
    porNivel.get(n.nivel).push(n)
  }
  const nodes = []
  for (const [nivel, lista] of porNivel) {
    // Centraliza cada coluna em torno da linha da raiz.
    const deslocamento = ((lista.length - 1) * ALTURA_LINHA) / 2
    lista.forEach((n, i) => {
      nodes.push({
        id: String(n.id),
        position: { x: nivel * LARGURA_COLUNA, y: i * ALTURA_LINHA - deslocamento },
        data: {
          label: `${n.codigo}${n.revisao ? ` · Rev ${n.revisao}` : ''}\n${resumir(n.titulo)}`,
          documento: n,
        },
        className: n.raiz ? 'grafo-no grafo-no-raiz' : 'grafo-no',
        style: {
          whiteSpace: 'pre-line', fontSize: 12, width: 220, textAlign: 'left',
          borderWidth: n.raiz ? 2 : 1,
          opacity: n.status_documental && n.status_documental !== 'VIG' ? 0.6 : 1,
        },
      })
    })
  }
  const edges = grafo.arestas.map(a => ({
    id: `${a.origem}-${a.tipo}-${a.destino}`,
    source: String(a.origem),
    target: String(a.destino),
    label: a.rotulo,
    data: { tipo: a.tipo, derivada: a.derivada },
    style: { strokeDasharray: a.derivada ? TRACO.derivada : TRACO.gravada },
  }))
  return { nodes, edges }
}
