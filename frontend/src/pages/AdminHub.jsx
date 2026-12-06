import { Link } from 'react-router-dom'
import Layout from '../components/Layout'

/**
 * Administração low-code (FASE 80): tudo o que adapta o Atmos Live a um projeto
 * novo sem mexer em código, num lugar só. Cada cartão leva à tela que já
 * existe — esta página organiza, não duplica.
 */
const GRUPOS = [
  {
    titulo: 'Classificação e documento',
    itens: [
      { para: '/admin/taxonomias', nome: 'Taxonomias', desc: 'Disciplinas, tipos, categorias, finalidades, status.' },
      { para: '/admin/hierarquia', nome: 'Hierarquia e tipos de documento', desc: 'Ambientes, áreas, projetos, tipos.' },
      { para: '/admin/formularios', nome: 'Formulários e regras', desc: 'Campos, tela dos campos sistêmicos, regras de negócio.' },
      { para: '/admin/codificacao', nome: 'Codificação', desc: 'Templates de código documental.' },
    ],
  },
  {
    titulo: 'Fluxo e prazos',
    itens: [
      { para: '/admin/workflow', nome: 'Workflows', desc: 'Fluxos, nós, transições — com editor visual.' },
      { para: '/admin/sla', nome: 'SLA e escalonamento', desc: 'Prazos por atividade e degraus de aviso.' },
      { para: '/admin/processos', nome: 'Processos', desc: 'MOC, não conformidade, solicitações: formulário + fluxo.' },
      { para: '/admin/distribuicao', nome: 'Matriz de distribuição', desc: 'Quem recebe o quê, por disciplina e tipo.' },
    ],
  },
  {
    titulo: 'Acesso e governança',
    itens: [
      { para: '/admin/permissoes', nome: 'Permissões', desc: 'Grupos, perfis e ACL com herança.' },
      { para: '/admin/usuarios', nome: 'Usuários', desc: 'Contas internas.' },
      { para: '/admin/portal', nome: 'Acesso externo', desc: 'Fornecedores e clientes por projeto.' },
      { para: '/admin/retencao', nome: 'Retenção', desc: 'Políticas e pendências — nada é eliminado sozinho.' },
      { para: '/admin/lixeira', nome: 'Lixeira', desc: 'Documentos excluídos e restauração.' },
      { para: '/admin/auditoria', nome: 'Auditoria', desc: 'Quem fez o quê, quando e de onde.' },
    ],
  },
  {
    titulo: 'Indicadores e integração',
    itens: [
      { para: '/indicadores', nome: 'Indicadores', desc: 'Biblioteca de KPIs com filtro temporal.' },
      { para: '/paineis', nome: 'Painéis', desc: 'Operacional, engenharia, fornecedores.' },
      { para: '/bi', nome: 'Integração BI', desc: 'Tokens de leitura e datasets.' },
      { para: '/admin/integracoes', nome: 'Webhooks e integrações', desc: 'Eventos assinados, e-mail, Teams, ERP.' },
      { para: '/admin/ia', nome: 'Inteligência artificial', desc: 'Provedor, limites, índice do RAG e tokens MCP.' },
    ],
  },
  {
    titulo: 'Transferência de acervo',
    itens: [
      { para: '/importacao', nome: 'Importação em massa', desc: 'CSV, XLSX ou ZIP: mapear, pré-visualizar, executar.' },
      { para: '/exportacoes', nome: 'Exportação em massa', desc: 'ZIP assíncrono de projeto, LD, GRD ou pacote.' },
      { para: '/admin/migracao', nome: 'Migração de sistema anterior', desc: 'Revisões, datas e status de origem, com relatório de inconsistências.' },
    ],
  },
  {
    titulo: 'Instalação',
    itens: [
      { para: '/admin/funcionalidades', nome: 'Funcionalidades', desc: 'Feature flags: ligar OCR, IA, CAD, portal e assinatura aos poucos.' },
      { para: '/admin/versoes', nome: 'Versões de configuração', desc: 'Histórico, diferenças e restauração de workflow, taxonomias, formulários e matrizes.' },
      { para: '/admin/templates', nome: 'Templates de projeto', desc: 'Criar projeto novo já configurado a partir de um projeto-modelo.' },
    ],
  },
]

export default function AdminHub() {
  return (
    <Layout>
      <h1 className="page-title">Administração</h1>
      <p className="muted">Tudo o que adapta o Atmos Live a um projeto novo sem alteração de código.</p>
      {GRUPOS.map(g => (
        <section key={g.titulo} style={{ marginBottom: 20 }} aria-label={g.titulo}>
          <h2 className="section-title">{g.titulo}</h2>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12 }}>
            {g.itens.map(i => (
              <Link key={i.para} to={i.para} className="card"
                    style={{ flex: '1 1 220px', textDecoration: 'none', color: 'inherit' }}>
                <strong>{i.nome}</strong>
                <div className="muted" style={{ fontSize: 13, marginTop: 4 }}>{i.desc}</div>
              </Link>
            ))}
          </div>
        </section>
      ))}
    </Layout>
  )
}
