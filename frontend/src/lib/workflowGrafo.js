/**
 * Conversão entre o fluxo do servidor e o grafo do editor visual (FASE 10).
 *
 * Funções puras, sem React Flow: o que decide posição padrão, cor e rótulo
 * fica testável sem montar o canvas. As regras de validade do fluxo NÃO moram
 * aqui — vêm prontas do servidor em `problemas` (ver thoth/workflow/grafo.py).
 */

// Monocromático: o tipo do nó se lê pelo TRAÇO da borda, não por cor —
// duplo nas pontas do fluxo, tracejado onde se decide, pontilhado onde a
// máquina age sozinha.
export const TIPOS_NO = [
  { valor: 'inicio', rotulo: 'Início', traco: 'double' },
  { valor: 'atividade', rotulo: 'Atividade', traco: 'solid' },
  { valor: 'revisao', rotulo: 'Revisão', traco: 'solid' },
  { valor: 'aprovacao', rotulo: 'Aprovação', traco: 'solid' },
  { valor: 'decisao', rotulo: 'Decisão', traco: 'dashed' },
  { valor: 'gateway', rotulo: 'Gateway', traco: 'dashed' },
  { valor: 'automatica', rotulo: 'Tarefa automática', traco: 'dotted' },
  { valor: 'fim', rotulo: 'Fim', traco: 'double' },
]

// Nós que o motor atravessa sozinho: saem pela ação 'automatico'.
export const NOS_AUTOMATICOS = new Set(['decisao', 'gateway', 'automatica'])

export const MODOS_RESPONSAVEL = [
  { valor: 'qualquer', rotulo: 'Qualquer usuário com permissão' },
  { valor: 'usuario', rotulo: 'Usuário específico', campo: 'responsavel_id' },
  { valor: 'grupo', rotulo: 'Grupo', campo: 'grupo_id' },
  { valor: 'perfil', rotulo: 'Perfil', campo: 'perfil_id' },
  { valor: 'responsavel_documento', rotulo: 'Responsável pelo documento' },
  { valor: 'originador_documento', rotulo: 'Originador do documento' },
]

const PASSO_X = 240
const PASSO_Y = 140
const POR_LINHA = 5

export function infoTipo(tipo) {
  return TIPOS_NO.find(t => t.valor === tipo) || TIPOS_NO[1]
}

/** Posição padrão pela ordem, em linhas de cinco — para nós nunca posicionados. */
export function posicaoPadrao(indice) {
  return {
    x: 40 + (indice % POR_LINHA) * PASSO_X,
    y: 40 + Math.floor(indice / POR_LINHA) * PASSO_Y,
  }
}

/** Pior nível de problema por nó: 'erro' vence 'aviso'. */
export function nivelPorNo(problemas) {
  const mapa = {}
  for (const p of problemas || []) {
    if (p.atividade_id == null) continue
    if (mapa[p.atividade_id] !== 'erro') mapa[p.atividade_id] = p.nivel
  }
  return mapa
}

export function paraNodes(nos, problemas = []) {
  const niveis = nivelPorNo(problemas)
  return nos.map((n, i) => ({
    id: String(n.id),
    type: 'default',
    position: n.pos_x != null && n.pos_y != null
      ? { x: n.pos_x, y: n.pos_y }
      : posicaoPadrao(i),
    data: {
      label: n.nome,
      atividade: n,
      tipo: infoTipo(n.tipo),
      nivel: niveis[n.id] || null,
    },
    style: estiloNo(n.tipo, niveis[n.id]),
  }))
}

export function estiloNo(tipo, nivel) {
  const { traco } = infoTipo(tipo)
  // Problema apontado pelo servidor: tracejado no tom do estado, por cima do
  // traço do tipo — é o que tem de chamar a atenção.
  const borda = nivel === 'erro' ? 'rgb(var(--c-perigo))'
    : nivel === 'aviso' ? 'rgb(var(--c-aviso))' : 'rgb(var(--c-ink))'
  return {
    border: `${traco === 'double' ? 3 : 1}px ${nivel ? 'dashed' : traco} ${borda}`,
    borderRadius: 0,
    background: 'rgb(var(--c-canvas))',
    color: 'rgb(var(--c-ink))',
    minWidth: 150,
    fontSize: 13,
  }
}

export function rotuloTransicao(t) {
  const partes = [t.nome || t.acao]
  if (t.condicao_json) partes.push(`se ${t.condicao_descrita}`)
  if (t.gera_nova_revisao) partes.push('↑rev')
  return partes.join(' · ')
}

export function paraEdges(transicoes) {
  return transicoes.map(t => ({
    id: String(t.id),
    source: String(t.atividade_origem_id),
    target: String(t.atividade_destino_id),
    label: rotuloTransicao(t),
    data: { transicao: t },
    animated: t.acao === 'automatico',
    // Devolução tracejada: o caminho de volta se lê sem depender de cor.
    style: {
      stroke: 'rgb(var(--c-ink) / 0.65)',
      strokeDasharray: t.acao === 'reprovado' ? '6 4' : undefined,
    },
  }))
}

/** Ação sugerida para uma seta nova: nó automático só sai por 'automatico'. */
export function acaoPadrao(tipoOrigem) {
  return NOS_AUTOMATICOS.has(tipoOrigem) ? 'automatico' : 'aprovado'
}

/** Posições arredondadas de todos os nós, no formato do PUT /layout. */
export function posicoesDe(nodes) {
  return nodes.map(n => ({
    id: Number(n.id),
    x: Math.round(n.position.x),
    y: Math.round(n.position.y),
  }))
}

/** Onde colocar um nó novo: à direita do mais à direita. */
export function proximaPosicao(nodes) {
  if (!nodes.length) return posicaoPadrao(0)
  const maisADireita = nodes.reduce((a, b) => (b.position.x > a.position.x ? b : a))
  return { x: Math.round(maisADireita.position.x + PASSO_X), y: Math.round(maisADireita.position.y) }
}

/** Condição digitada como JSON. `null` para vazio; lança com mensagem legível. */
export function lerCondicao(texto) {
  const limpo = (texto || '').trim()
  if (!limpo) return null
  try {
    const valor = JSON.parse(limpo)
    if (typeof valor !== 'object' || Array.isArray(valor) || valor === null) {
      throw new Error('a condição deve ser um objeto JSON')
    }
    return valor
  } catch (e) {
    throw new Error(`Condição inválida: ${e.message}`)
  }
}
