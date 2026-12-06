import Layout from '../components/Layout'

/** Rota de funcionalidade desligada por feature flag (FASE 96). */
export default function FuncionalidadeDesabilitada() {
  return (
    <Layout>
      <h1 className="page-title">Funcionalidade desabilitada</h1>
      <p className="muted">
        Esta funcionalidade está desligada nesta instalação. Fale com o administrador.
      </p>
    </Layout>
  )
}
