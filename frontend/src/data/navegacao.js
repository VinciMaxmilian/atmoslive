import { moduloDaRota, pode, rotaExigeIA, rotaLiberada, rotulo } from '../lib/plataforma'

/**
 * Fonte única da navegação. O header (desktop e mobile) deriva daqui:
 * acrescentar uma tela é acrescentar uma linha.
 *
 * `para`: rota. O módulo e a IA de cada rota vêm de `lib/plataforma.js`
 * (MODULO_DA_ROTA, IA_DA_ROTA): item de módulo fora do plano some do menu.
 * `quem`: 'interno' (escondido do usuário externo), 'externo' (só ele vê) ou
 * 'admin'. `perm`: código de módulo exigido (`pessoas:configurar`).
 * `rotulo` pode ser função da plataforma — os nomes do Pessoas seguem os
 * rótulos da organização (Colaboradores, Membros, Alunos…).
 * Esconder link é conveniência — quem barra o acesso é o servidor.
 */
const R = (chave, plural = true) => plat => rotulo(plat, chave, plural)

export const GRUPOS = [
  {
    id: 'pessoas',
    rotulo: R('pessoa'),
    itens: [
      { para: '/pessoas', rotulo: R('pessoa'), desc: 'Cadastro e ficha', fim: true, quem: 'interno' },
      { para: '/pessoas/vencimentos', rotulo: 'Documentos vencendo', desc: 'ASO, NR, CNH e afins', quem: 'interno' },
      { para: '/pessoas/encontros', rotulo: R('encontro'), desc: 'Lista de presença', quem: 'interno' },
      { para: '/pessoas/unidades', rotulo: R('unidade'), quem: 'interno' },
      { para: '/pessoas/grupos', rotulo: R('grupo'), quem: 'interno' },
      { para: '/pessoas/cursos', rotulo: R('curso'), desc: 'Turmas e certificados', quem: 'interno' },
      { para: '/pessoas/materiais', rotulo: 'Materiais e entregas', desc: 'EPI, uniforme, kits', quem: 'interno' },
      { para: '/pessoas/financeiro', rotulo: R('contribuicao'), perm: 'pessoas:financeiro', quem: 'interno' },
      { para: '/pessoas/comunicados', rotulo: R('comunicado'), quem: 'interno' },
      { para: '/pessoas/assistente', rotulo: 'Assistente IA', desc: 'Perguntas sobre o cadastro', quem: 'interno' },
    ],
  },
  {
    id: 'trabalho',
    rotulo: 'Trabalho',
    itens: [
      { para: '/portal', rotulo: 'Meu portal', quem: 'externo' },
      { para: '/tarefas', rotulo: 'Minhas tarefas', desc: 'O que está com você agora' },
      { para: '/processos', rotulo: 'Processos', desc: 'MOC, não conformidade, solicitações', quem: 'interno' },
      { para: '/delegacoes', rotulo: 'Delegações', quem: 'interno' },
      { para: '/notificacoes', rotulo: 'Notificações' },
    ],
  },
  {
    id: 'documentos',
    rotulo: 'Documentos',
    itens: [
      { para: '/documentos', rotulo: 'Consultar', fim: true },
      { para: '/documentos/upload', rotulo: 'Novo upload' },
      { para: '/ld', rotulo: 'Lista de documentos', quem: 'interno' },
      { para: '/planejamento', rotulo: 'Planejamento', quem: 'interno' },
      { para: '/grds', rotulo: 'GRDs', desc: 'Guias de remessa' },
      { para: '/ativos', rotulo: 'Ativos', desc: 'Tags de equipamento e seus documentos', quem: 'interno' },
      { para: '/databooks', rotulo: 'Databooks', desc: 'Pacotes documentais em ZIP', quem: 'interno' },
      { para: '/handover', rotulo: 'Handover', desc: 'Fechamento e entrega as-built', quem: 'interno' },
      { para: '/importacao', rotulo: 'Importação em massa', desc: 'CSV, XLSX ou ZIP com arquivos', quem: 'interno' },
      { para: '/exportacoes', rotulo: 'Exportação em massa', desc: 'ZIP de projeto, LD, GRD ou pacote', quem: 'interno' },
      { para: '/paineis', rotulo: 'Painéis', quem: 'interno' },
      { para: '/indicadores', rotulo: 'Indicadores', desc: 'KPIs com filtro temporal', quem: 'interno' },
      { para: '/relatorios', rotulo: 'Relatórios', quem: 'interno' },
      { para: '/bi', rotulo: 'Integração BI', quem: 'interno' },
      { para: '/integracao-mcp', rotulo: 'Integração MCP', desc: 'Tokens para clientes de IA externos', quem: 'interno' },
    ],
  },
  {
    id: 'atendimento',
    rotulo: 'Atendimento',
    itens: [
      { para: '/atendimento', rotulo: R('conversa'), desc: 'WhatsApp, Instagram e site', fim: true, quem: 'interno', perm: 'atendimento:ler' },
      { para: '/atendimento/pedidos', rotulo: 'Pedidos', desc: 'Solicitações registradas', quem: 'interno', perm: 'atendimento:ler' },
      { para: '/atendimento/equipes', rotulo: R('equipe'), quem: 'interno', perm: 'atendimento:ler' },
      { para: '/atendimento/conhecimento', rotulo: 'Base de conhecimento', desc: 'O que o assistente sabe', quem: 'interno', perm: 'atendimento:configurar' },
      { para: '/atendimento/configuracao', rotulo: 'Configuração', desc: 'Mensagens, canal e assistente', quem: 'interno', perm: 'atendimento:configurar' },
    ],
  },
  {
    id: 'comercial',
    rotulo: 'Comercial',
    itens: [
      { para: '/comercial', rotulo: 'Resumo e mapa', fim: true, quem: 'interno', perm: 'comercial:usar' },
      { para: '/comercial/prospeccao', rotulo: 'Prospecção', desc: 'Empresas da região por CNAE (Receita)', quem: 'interno', perm: 'comercial:usar' },
      { para: '/comercial/clientes', rotulo: 'Carteira', desc: 'Prospects e clientes', quem: 'interno', perm: 'comercial:usar' },
      { para: '/comercial/rotas', rotulo: 'Rotas de visita', quem: 'interno', perm: 'comercial:usar' },
      { para: '/comercial/vendas', rotulo: 'Vendas e comissões', quem: 'interno', perm: 'comercial:usar' },
      { para: '/comercial/despesas', rotulo: 'Custos', desc: 'Combustível, alimentação, pedágio…', quem: 'interno', perm: 'comercial:usar' },
      { para: '/comercial/relatorio', rotulo: 'Relatório', quem: 'interno', perm: 'comercial:usar' },
      { para: '/comercial/representantes', rotulo: 'Representantes', quem: 'interno', perm: 'comercial:gerir' },
      { para: '/comercial/base', rotulo: 'Base da Receita', desc: 'Importar empresas da região', quem: 'interno', perm: 'comercial:gerir' },
    ],
  },
  {
    id: 'admin',
    rotulo: 'Administração',
    quem: 'admin',
    itens: [
      { para: '/admin', rotulo: 'Painel de configuração', fim: true },
      { para: '/admin/plataforma', rotulo: 'Plano e organização', desc: 'Plano, licença, uso, rótulos' },
      { para: '/admin/usuarios', rotulo: 'Usuários' },
      { para: '/admin/permissoes', rotulo: 'Permissões e perfis' },
      { para: '/pessoas/configuracao', rotulo: 'Cadastros de pessoas', desc: 'Categorias e tipos de documento' },
      { para: '/admin/hierarquia', rotulo: 'Hierarquia e tipos' },
      { para: '/admin/taxonomias', rotulo: 'Taxonomias' },
      { para: '/admin/formularios', rotulo: 'Formulários e regras' },
      { para: '/admin/codificacao', rotulo: 'Codificação' },
      { para: '/admin/workflow', rotulo: 'Workflows' },
      { para: '/admin/sla', rotulo: 'Prazos e SLA' },
      { para: '/admin/processos', rotulo: 'Definições de processo' },
      { para: '/admin/distribuicao', rotulo: 'Matriz de distribuição' },
      { para: '/admin/portal', rotulo: 'Acesso externo' },
      { para: '/admin/retencao', rotulo: 'Retenção' },
      { para: '/admin/lixeira', rotulo: 'Lixeira' },
      { para: '/admin/auditoria', rotulo: 'Auditoria' },
      { para: '/admin/integracoes', rotulo: 'Integrações' },
      { para: '/admin/ia', rotulo: 'Inteligência artificial' },
      { para: '/admin/migracao', rotulo: 'Migração de sistema anterior' },
      { para: '/admin/funcionalidades', rotulo: 'Funcionalidades' },
      { para: '/admin/versoes', rotulo: 'Versões de configuração' },
      { para: '/admin/templates', rotulo: 'Templates de projeto' },
    ],
  },
]

/**
 * Atalhos: links diretos no header, ao lado dos grupos, sem menu suspenso.
 */
export const ATALHOS = [
  { para: '/painel', rotulo: 'Painel', quem: 'interno' },
  { para: '/assistente', rotulo: 'Assistente IA', quem: 'interno' },
]

export const ITENS_CONTA = [
  { para: '/meus-documentos', rotulo: 'Meus documentos' },
  { para: '/sessoes', rotulo: 'Minhas sessões' },
]

/** Itens do menu da conta que o plano libera. */
export function itensContaPara(perfil) {
  return ITENS_CONTA.filter(visivelPara(perfil))
}

function visivelPara({ externo, isAdmin, plat }) {
  return item => {
    if (item.quem === 'externo' && !externo) return false
    if (item.quem === 'interno' && externo) return false
    if (item.quem === 'admin' && !(isAdmin && !externo)) return false
    if (item.para) {
      const liberada = rotaLiberada(plat, item.para)
      if (liberada === false) return false
      // Enquanto a plataforma carrega, só o núcleo (rotas sem módulo) aparece.
      if (liberada === null && (moduloDaRota(item.para) || rotaExigeIA(item.para))) return false
    }
    if (item.perm && !pode(plat, item.perm)) return false
    return true
  }
}

function resolverRotulo(item, plat) {
  return typeof item.rotulo === 'function' ? item.rotulo(plat) : item.rotulo
}

/** Os atalhos que este usuário vê. */
export function atalhosPara(perfil) {
  return ATALHOS.filter(visivelPara(perfil)).map(a => ({ ...a, rotulo: resolverRotulo(a, perfil.plat) }))
}

/** Os grupos e itens que este usuário vê. */
export function navegacaoPara(perfil) {
  const visivel = visivelPara(perfil)
  return GRUPOS.filter(g => !g.quem || visivel({ quem: g.quem }))
    .map(g => ({
      ...g,
      rotulo: resolverRotulo(g, perfil.plat),
      itens: g.itens.filter(visivel).map(i => ({ ...i, rotulo: resolverRotulo(i, perfil.plat) })),
    }))
    .filter(g => g.itens.length > 0)
}

/** O grupo da rota atual — sublinha o gatilho do menu certo. */
export function grupoDaRota(grupos, pathname) {
  let melhor = null
  let tamanho = -1
  for (const g of grupos) {
    for (const i of g.itens) {
      const casa = pathname === i.para || pathname.startsWith(`${i.para}/`)
      if (casa && i.para.length > tamanho) {
        melhor = g.id
        tamanho = i.para.length
      }
    }
  }
  return melhor
}
