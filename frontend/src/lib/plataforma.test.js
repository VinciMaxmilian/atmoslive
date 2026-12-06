import { describe, expect, it } from 'vitest'
import { iaAtiva, integracaoAtiva, moduloDaRota, pode, rotaExigeIA, rotaLiberada, rotulo } from './plataforma'

const plat = (ativos, ia = false, extra = {}) => ({
  modulos: ['pessoas', 'documentos', 'atendimento'].map(chave => ({ chave, ativo: ativos.includes(chave) })),
  recursos: { ia }, integracoes: [{ chave: 'pasta_pessoa', ativa: true }], rotulos: {}, usuario: { admin: false, permissoes: [] },
  ...extra,
})

describe('plataforma', () => {
  it('sabe a que módulo cada rota pertence', () => {
    expect(moduloDaRota('/pessoas/12')).toBe('pessoas')
    expect(moduloDaRota('/meus-documentos')).toBe('pessoas')
    expect(moduloDaRota('/documentos/upload')).toBe('documentos')
    expect(moduloDaRota('/admin/workflow/1/editor')).toBe('documentos')
    expect(moduloDaRota('/atendimento/pedidos')).toBe('atendimento')
    expect(moduloDaRota('/painel')).toBeNull()
    expect(moduloDaRota('/admin/usuarios')).toBeNull()
  })

  it('rota liberada depende do módulo e da IA; carregando não decide', () => {
    expect(rotaLiberada(null, '/documentos')).toBeNull()
    expect(rotaLiberada(plat(['pessoas']), '/documentos')).toBe(false)
    expect(rotaLiberada(plat(['pessoas']), '/pessoas')).toBe(true)
    expect(rotaExigeIA('/pessoas/assistente')).toBe(true)
    expect(rotaLiberada(plat(['pessoas']), '/pessoas/assistente')).toBe(false)
    expect(rotaLiberada(plat(['pessoas'], true), '/pessoas/assistente')).toBe(true)
    expect(iaAtiva(plat([], true))).toBe(true)
  })

  it('permissões de módulo com curinga; admin pode tudo', () => {
    const p = plat([], false, { usuario: { admin: false, permissoes: ['pessoas:*', 'atendimento:ler'] } })
    expect(pode(p, 'pessoas:excluir')).toBe(true)
    expect(pode(p, 'atendimento:ler')).toBe(true)
    expect(pode(p, 'atendimento:configurar')).toBe(false)
    expect(pode(plat([], false, { usuario: { admin: true, permissoes: [] } }), 'atendimento:configurar')).toBe(true)
  })

  it('rótulos com padrão e integrações', () => {
    expect(rotulo(plat([]), 'pessoa', true)).toBe('Pessoas')
    expect(rotulo(plat([], false, { rotulos: { pessoa: { singular: 'Aluno', plural: 'Alunos' } } }), 'pessoa')).toBe('Aluno')
    expect(integracaoAtiva(plat([]), 'pasta_pessoa')).toBe(true)
    expect(integracaoAtiva(plat([]), 'busca_unica')).toBe(false)
  })
})
