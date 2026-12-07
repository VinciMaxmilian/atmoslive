import { lazy, Suspense, useEffect } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import PrivateRoute from './components/PrivateRoute'
import Login from './pages/Login'

/*
 * Tabela de rotas. Toda tela é carregada sob demanda (um chunk por página) —
 * só o login vai no bundle inicial, porque é a primeira tela de quem chega.
 * `admin: true` exige perfil de administrador na interface; quem barra de
 * verdade é o servidor.
 */
const pagina = carregar => lazy(carregar)

// Telas públicas de senha (quem chega por elas ainda não tem sessão).
const EsqueciSenha = pagina(() => import('./pages/Senha').then(m => ({ default: m.EsqueciSenha })))
const DefinirSenha = pagina(() => import('./pages/Senha').then(m => ({ default: m.DefinirSenha })))

const ROTAS = [
  // ── Plataforma Atmos ──
  { caminho: '/painel', Pagina: pagina(() => import('./pages/Painel')) },
  { caminho: '/busca-unica', Pagina: pagina(() => import('./pages/BuscaUnica')) },
  { caminho: '/admin/plataforma', admin: true, Pagina: pagina(() => import('./pages/AdminPlataforma')) },
  // ── Pessoas (Irenio) ──
  { caminho: '/pessoas', Pagina: pagina(() => import('./pages/pessoas/PessoasLista')) },
  { caminho: '/pessoas/nova', Pagina: pagina(() => import('./pages/pessoas/PessoaForm')) },
  { caminho: '/pessoas/:id/editar', Pagina: pagina(() => import('./pages/pessoas/PessoaForm')) },
  { caminho: '/pessoas/vencimentos', Pagina: pagina(() => import('./pages/pessoas/Vencimentos')) },
  { caminho: '/pessoas/encontros', Pagina: pagina(() => import('./pages/pessoas/Encontros')) },
  { caminho: '/pessoas/unidades', Pagina: pagina(() => import('./pages/pessoas/Cadastros').then(m => ({ default: m.Unidades }))) },
  { caminho: '/pessoas/grupos', Pagina: pagina(() => import('./pages/pessoas/Cadastros').then(m => ({ default: m.Grupos }))) },
  { caminho: '/pessoas/cursos', Pagina: pagina(() => import('./pages/pessoas/Cadastros').then(m => ({ default: m.Cursos }))) },
  { caminho: '/pessoas/materiais', Pagina: pagina(() => import('./pages/pessoas/Cadastros').then(m => ({ default: m.Materiais }))) },
  { caminho: '/pessoas/comunicados', Pagina: pagina(() => import('./pages/pessoas/Cadastros').then(m => ({ default: m.Comunicados }))) },
  { caminho: '/pessoas/configuracao', Pagina: pagina(() => import('./pages/pessoas/Cadastros').then(m => ({ default: m.Configuracao }))) },
  { caminho: '/pessoas/financeiro', Pagina: pagina(() => import('./pages/pessoas/Financeiro')) },
  { caminho: '/pessoas/assistente', Pagina: pagina(() => import('./pages/pessoas/Assistente')) },
  { caminho: '/pessoas/:id', Pagina: pagina(() => import('./pages/pessoas/PessoaFicha')) },
  { caminho: '/meus-documentos', Pagina: pagina(() => import('./pages/pessoas/MeusDocumentos')) },
  // ── Atendimento (Automa) ──
  { caminho: '/atendimento', Pagina: pagina(() => import('./pages/atendimento/Conversas')) },
  { caminho: '/atendimento/pedidos', Pagina: pagina(() => import('./pages/atendimento/Paginas').then(m => ({ default: m.Pedidos }))) },
  { caminho: '/atendimento/equipes', Pagina: pagina(() => import('./pages/atendimento/Paginas').then(m => ({ default: m.Equipes }))) },
  { caminho: '/atendimento/conhecimento', Pagina: pagina(() => import('./pages/atendimento/Paginas').then(m => ({ default: m.Conhecimento }))) },
  { caminho: '/atendimento/configuracao', Pagina: pagina(() => import('./pages/atendimento/Paginas').then(m => ({ default: m.Configuracao }))) },
  // ── Comercial (representantes) ──
  { caminho: '/comercial', Pagina: pagina(() => import('./pages/comercial/Resumo')) },
  { caminho: '/comercial/prospeccao', Pagina: pagina(() => import('./pages/comercial/Prospeccao')) },
  { caminho: '/comercial/clientes', Pagina: pagina(() => import('./pages/comercial/Carteira')) },
  { caminho: '/comercial/rotas', Pagina: pagina(() => import('./pages/comercial/Rotas').then(m => ({ default: m.Rotas }))) },
  { caminho: '/comercial/rotas/:id', Pagina: pagina(() => import('./pages/comercial/Rotas').then(m => ({ default: m.RotaDetalhe }))) },
  { caminho: '/comercial/vendas', Pagina: pagina(() => import('./pages/comercial/Gestao').then(m => ({ default: m.Vendas }))) },
  { caminho: '/comercial/despesas', Pagina: pagina(() => import('./pages/comercial/Gestao').then(m => ({ default: m.Despesas }))) },
  { caminho: '/comercial/relatorio', Pagina: pagina(() => import('./pages/comercial/Gestao').then(m => ({ default: m.Relatorio }))) },
  { caminho: '/comercial/representantes', Pagina: pagina(() => import('./pages/comercial/Gestao').then(m => ({ default: m.Representantes }))) },
  { caminho: '/comercial/base', Pagina: pagina(() => import('./pages/comercial/Gestao').then(m => ({ default: m.Base }))) },
  // ── Documentos (Thoth) ──
  { caminho: '/documentos', Pagina: pagina(() => import('./pages/Documentos')) },
  { caminho: '/documentos/upload', Pagina: pagina(() => import('./pages/Upload')) },
  { caminho: '/documentos/:id', Pagina: pagina(() => import('./pages/DocumentoDetalhe')) },
  { caminho: '/busca', Pagina: pagina(() => import('./pages/Busca')) },
  { caminho: '/tarefas', Pagina: pagina(() => import('./pages/Tarefas')) },
  { caminho: '/processos', Pagina: pagina(() => import('./pages/Processos')) },
  { caminho: '/processos/:id', Pagina: pagina(() => import('./pages/Processos')) },
  { caminho: '/delegacoes', Pagina: pagina(() => import('./pages/Delegacoes')) },
  { caminho: '/notificacoes', Pagina: pagina(() => import('./pages/Notificacoes')) },
  { caminho: '/ld', Pagina: pagina(() => import('./pages/ListaDocumentos')) },
  { caminho: '/planejamento', Pagina: pagina(() => import('./pages/Planejamento')) },
  { caminho: '/grds', Pagina: pagina(() => import('./pages/GRDs')) },
  { caminho: '/ativos', Pagina: pagina(() => import('./pages/Ativos')) },          // FASE 51
  { caminho: '/databooks', Pagina: pagina(() => import('./pages/Databooks')) },    // FASE 52
  { caminho: '/handover', Pagina: pagina(() => import('./pages/Handover')) },      // FASE 53
  { caminho: '/importacao', Pagina: pagina(() => import('./pages/Importacao')) },  // FASE 57
  { caminho: '/exportacoes', Pagina: pagina(() => import('./pages/Exportacoes')) }, // FASE 58
  { caminho: '/paineis', Pagina: pagina(() => import('./pages/Dashboards')) },
  { caminho: '/indicadores', Pagina: pagina(() => import('./pages/Indicadores')) },
  { caminho: '/relatorios', Pagina: pagina(() => import('./pages/Relatorios')) },
  { caminho: '/bi', Pagina: pagina(() => import('./pages/IntegracaoBI')) },
  { caminho: '/assistente', Pagina: pagina(() => import('./pages/Assistente')) },
  { caminho: '/integracao-mcp', Pagina: pagina(() => import('./pages/IntegracaoMCP')) },
  { caminho: '/portal', Pagina: pagina(() => import('./pages/Portal')) },
  { caminho: '/sessoes', Pagina: pagina(() => import('./pages/MinhasSessoes')) },
  { caminho: '/trocar-senha', Pagina: pagina(() => import('./pages/Senha').then(m => ({ default: m.TrocarSenha }))) },

  { caminho: '/admin', admin: true, Pagina: pagina(() => import('./pages/AdminHub')) },
  { caminho: '/admin/hierarquia', admin: true, Pagina: pagina(() => import('./pages/AdminHierarquia')) },
  { caminho: '/admin/taxonomias', admin: true, Pagina: pagina(() => import('./pages/AdminTaxonomias')) },
  { caminho: '/admin/formularios', admin: true, Pagina: pagina(() => import('./pages/AdminFormularios')) },
  { caminho: '/admin/codificacao', admin: true, Pagina: pagina(() => import('./pages/AdminCodificacao')) },
  { caminho: '/admin/workflow', admin: true, Pagina: pagina(() => import('./pages/AdminWorkflow')) },
  { caminho: '/admin/workflow/:fluxoId/editor', admin: true, Pagina: pagina(() => import('./pages/WorkflowEditor')) },
  { caminho: '/admin/sla', admin: true, Pagina: pagina(() => import('./pages/AdminSLA')) },
  { caminho: '/admin/processos', admin: true, Pagina: pagina(() => import('./pages/AdminProcessos')) },
  { caminho: '/admin/distribuicao', admin: true, Pagina: pagina(() => import('./pages/AdminDistribuicao')) },
  { caminho: '/admin/usuarios', admin: true, Pagina: pagina(() => import('./pages/AdminUsuarios')) },
  { caminho: '/admin/permissoes', admin: true, Pagina: pagina(() => import('./pages/AdminPermissoes')) },
  { caminho: '/admin/portal', admin: true, Pagina: pagina(() => import('./pages/AdminPortal')) },
  { caminho: '/admin/retencao', admin: true, Pagina: pagina(() => import('./pages/AdminRetencao')) },
  { caminho: '/admin/lixeira', admin: true, Pagina: pagina(() => import('./pages/AdminLixeira')) },
  { caminho: '/admin/auditoria', admin: true, Pagina: pagina(() => import('./pages/AdminAuditoria')) },
  { caminho: '/admin/integracoes', admin: true, Pagina: pagina(() => import('./pages/AdminIntegracoes')) },
  { caminho: '/admin/ia', admin: true, Pagina: pagina(() => import('./pages/AdminIA')) },
  { caminho: '/admin/migracao', admin: true, Pagina: pagina(() => import('./pages/AdminMigracao')) }, // FASE 83
  { caminho: '/admin/funcionalidades', admin: true, Pagina: pagina(() => import('./pages/AdminFlags')) }, // FASE 96
  { caminho: '/admin/versoes', admin: true, Pagina: pagina(() => import('./pages/AdminVersoes')) },      // FASE 82
  { caminho: '/admin/templates', admin: true, Pagina: pagina(() => import('./pages/AdminTemplates')) },  // FASE 81
]

/** Volta ao topo a cada troca de rota. */
function ScrollToTop() {
  const { pathname } = useLocation()
  useEffect(() => { window.scrollTo(0, 0) }, [pathname])
  return null
}

export default function App() {
  return (
    <>
      <ScrollToTop />
      <Suspense fallback={<div aria-busy="true" className="app-main" />}>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/esqueci-senha" element={<EsqueciSenha />} />
          <Route path="/definir-senha" element={<DefinirSenha />} />
          <Route path="/" element={<Navigate to="/painel" replace />} />
          {ROTAS.map(({ caminho, admin, Pagina }) => (
            <Route key={caminho} path={caminho}
                   element={<PrivateRoute adminOnly={admin}><Pagina /></PrivateRoute>} />
          ))}
        </Routes>
      </Suspense>
    </>
  )
}
