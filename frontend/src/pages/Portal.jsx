import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../components/Layout'
import api, { mensagemErro } from '../api'
import { usePortal } from '../contexts/PortalContext'

// Rótulos das permissões, para a tela não mostrar o vocabulário do banco.
const ROTULO_PERMISSAO = {
  read: 'Consultar',
  create: 'Enviar documento',
  update: 'Editar',
  delete: 'Excluir',
  download: 'Baixar',
  upload: 'Anexar arquivo',
  revise: 'Revisar',
  comment: 'Comentar',
  approve: 'Aprovar',
  reject: 'Reprovar',
  distribute: 'Distribuir',
  manage_permissions: 'Gerir permissões',
  manage_workflow: 'Gerir workflow',
  manage_metadata: 'Gerir metadados',
}

export default function Portal() {
  const { portal, externo, carregando } = usePortal()
  const [resumo, setResumo] = useState(null)
  const [erro, setErro] = useState('')

  useEffect(() => {
    api.get('/portal/resumo')
      .then(r => setResumo(r.data))
      .catch(err => setErro(mensagemErro(err, 'Erro ao carregar o resumo')))
  }, [])

  if (carregando) return <Layout><p className="muted">Carregando…</p></Layout>

  return (
    <Layout>
      <h1 className="page-title">
        {externo ? portal.organizacao?.nome || 'Portal' : 'Meu painel'}
      </h1>
      <p className="muted">
        {externo
          ? 'Você acessa apenas os projetos liberados à sua organização.'
          : 'Resumo do que está sob sua responsabilidade.'}
      </p>

      {erro && <div className="alert alert-error">{erro}</div>}

      {resumo && (
        <div className="cards-row" style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
          <Cartao titulo="Documentos" valor={resumo.documentos} para="/documentos" />
          <Cartao titulo="Tarefas" valor={resumo.tarefas} para="/tarefas" />
          <Cartao titulo="GRDs a confirmar" valor={resumo.grds_a_confirmar} para="/grds" />
          <Cartao titulo="Atrasados" valor={resumo.atrasados} para="/tarefas" />
        </div>
      )}

      {externo && (
        <section style={{ marginTop: 28 }}>
          <h2 className="section-title">Projetos liberados</h2>
          {portal.projetos.length === 0 ? (
            <p className="muted">
              Nenhum projeto liberado à sua organização. Procure o controle
              documental do contrato.
            </p>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Projeto</th>
                  <th>Área</th>
                  <th>Ambiente</th>
                  <th>O que você pode fazer</th>
                </tr>
              </thead>
              <tbody>
                {portal.projetos.map(p => (
                  <tr key={p.id}>
                    <td><strong>{p.nome}</strong></td>
                    <td>{p.area || '—'}</td>
                    <td>{p.ambiente || '—'}</td>
                    <td>
                      {/* Por projeto, não somadas: o mesmo cliente pode ter
                          consulta num contrato e aprovação noutro. */}
                      {p.permissoes.length === 0
                        ? <span className="muted">—</span>
                        : p.permissoes.map(perm => (
                            <span key={perm} className="badge" style={{ marginRight: 6 }}>
                              {ROTULO_PERMISSAO[perm] || perm}
                            </span>
                          ))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      )}
    </Layout>
  )
}

function Cartao({ titulo, valor, para }) {
  return (
    <Link to={para} className="card" style={{ minWidth: 170, textDecoration: 'none' }}>
      <div className="kicker">{titulo}</div>
      <div style={{ fontFamily: 'var(--font-display)', fontSize: 30, fontWeight: 600, marginTop: 6 }}>{valor}</div>
    </Link>
  )
}
