import { describe, expect, it } from 'vitest'
import {
  acaoPadrao, lerCondicao, nivelPorNo, paraEdges, paraNodes, posicaoPadrao,
  posicoesDe, proximaPosicao, rotuloTransicao,
} from './workflowGrafo'

const NOS = [
  { id: 1, nome: 'Elaboração', tipo: 'inicio', ordem: 1, pos_x: 10, pos_y: 20 },
  { id: 2, nome: 'Aprovação', tipo: 'aprovacao', ordem: 2, pos_x: null, pos_y: null },
]

describe('workflowGrafo', () => {
  it('usa a posição gravada e cai na padrão quando não há', () => {
    const [a, b] = paraNodes(NOS)
    expect(a.position).toEqual({ x: 10, y: 20 })
    expect(b.position).toEqual(posicaoPadrao(1))
    expect(a.id).toBe('1')
  })

  it('erro vence aviso no mesmo nó', () => {
    const niveis = nivelPorNo([
      { atividade_id: 2, nivel: 'aviso' }, { atividade_id: 2, nivel: 'erro' },
      { atividade_id: 2, nivel: 'aviso' }, { atividade_id: null, nivel: 'aviso' },
    ])
    expect(niveis).toEqual({ 2: 'erro' })
  })

  it('nó com problema ganha borda tracejada', () => {
    const [, b] = paraNodes(NOS, [{ atividade_id: 2, nivel: 'erro' }])
    expect(b.data.nivel).toBe('erro')
    expect(b.style.border).toContain('dashed')
  })

  it('rótulo da seta mostra condição e nova revisão', () => {
    expect(rotuloTransicao({ acao: 'aprovado' })).toBe('aprovado')
    expect(rotuloTransicao({
      acao: 'automatico', nome: 'Mecânica', condicao_json: { a: 1 },
      condicao_descrita: 'disciplina == MEC', gera_nova_revisao: true,
    })).toBe('Mecânica · se disciplina == MEC · ↑rev')
  })

  it('arestas ligam por id em string e animam as automáticas', () => {
    const [e] = paraEdges([{ id: 7, atividade_origem_id: 1, atividade_destino_id: 2, acao: 'automatico' }])
    expect(e).toMatchObject({ id: '7', source: '1', target: '2', animated: true })
  })

  it('nó automático sugere a ação automatico', () => {
    expect(acaoPadrao('decisao')).toBe('automatico')
    expect(acaoPadrao('atividade')).toBe('aprovado')
  })

  it('posições saem arredondadas no formato do layout', () => {
    expect(posicoesDe([{ id: '3', position: { x: 10.6, y: 4.2 } }])).toEqual([{ id: 3, x: 11, y: 4 }])
  })

  it('nó novo vai à direita do mais à direita', () => {
    const nodes = [{ position: { x: 100, y: 50 } }, { position: { x: 400, y: 80 } }]
    expect(proximaPosicao(nodes)).toEqual({ x: 640, y: 80 })
  })

  it('condição vazia é "sempre"; JSON inválido explica o erro', () => {
    expect(lerCondicao('  ')).toBeNull()
    expect(lerCondicao('{"campo":"x","op":"==","valor":1}')).toEqual({ campo: 'x', op: '==', valor: 1 })
    expect(() => lerCondicao('{nao json')).toThrow(/Condição inválida/)
    expect(() => lerCondicao('[1,2]')).toThrow(/objeto JSON/)
  })
})
