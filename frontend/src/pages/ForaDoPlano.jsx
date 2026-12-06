import { Link } from 'react-router-dom'
import Layout from '../components/Layout'
import { useAuth } from '../contexts/AuthContext'
import { MODULOS } from '../lib/plataforma'

/** Rota de módulo (ou da IA) que o plano desta instalação não inclui. */
export default function ForaDoPlano({ modulo, plat }) {
  const { isAdmin } = useAuth()
  const ia = modulo && plat?.modulos?.some(m => m.chave === modulo && m.ativo)
  const nome = ia ? 'Inteligência artificial' : (MODULOS[modulo]?.nome || 'Este recurso')
  const precisa = ia ? 'Premium' : ({ documentos: 'Profissional', atendimento: 'Completo', comercial: 'Comercial' }[modulo] || 'superior')
  return (
    <Layout>
      <h1 className="page-title">{nome} não faz parte do seu plano</h1>
      <p className="muted">
        O plano atual{plat?.plano ? <> (<strong>{plat.plano.nome}</strong>)</> : ''} não inclui {ia ? 'a IA' : `o módulo ${nome}`}.
        {' '}Ele entra a partir do plano <strong>{precisa}</strong>.
      </p>
      <div className="flex gap-2">
        <Link className="btn btn-secondary" to="/painel">Voltar ao painel</Link>
        {isAdmin && <Link className="btn btn-primary" to="/admin/plataforma">Ver planos</Link>}
      </div>
    </Layout>
  )
}
