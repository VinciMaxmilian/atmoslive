import { Link } from 'react-router-dom'
import Layout from '../components/Layout'
import { Carregando, Indicador, useDados } from '../components/atmos/ui'
import { rotulo, usePlataforma } from '../lib/plataforma'

/** O painel único: um bloco por módulo do plano, mais os alertas que cruzam módulos. */
export default function Painel() {
  const plat = usePlataforma()
  const { dados, carregando, erro } = useDados('/painel')
  const c = dados?.cartoes || {}

  return (
    <Layout>
      <div className="flex justify-between items-center flex-wrap gap-2">
        <div>
          <span className="kicker">{plat?.organizacao?.nome}</span>
          <h1 className="page-title" style={{ marginTop: 4 }}>Painel</h1>
        </div>
        {plat?.plano && (
          <span className="chip chip-ativo" title={plat.plano.descricao}>
            Plano {plat.plano.nome}{plat.recursos?.ia ? ' · IA' : ''}
          </span>
        )}
      </div>

      {erro && <div className="alert alert-error">{erro}</div>}
      {carregando && <Carregando />}

      {dados?.alertas?.length > 0 && (
        <div className="card" style={{ marginBottom: 20 }}>
          <div className="section-title" style={{ marginBottom: 10 }}>Precisa de atenção</div>
          <ul className="lista-simples">
            {dados.alertas.map(a => (
              <li key={a.tipo}>
                <Link to={a.link}>{a.texto}</Link>
              </li>
            ))}
          </ul>
        </div>
      )}

      {c.pessoas && (
        <section style={{ marginBottom: 24 }}>
          <div className="flex justify-between items-center">
            <h2 className="section-title">{rotulo(plat, 'pessoa', true)}</h2>
            <Link className="btn btn-ghost btn-sm" to="/pessoas">Abrir</Link>
          </div>
          <div className="flex flex-wrap gap-3">
            <Indicador nome="Ativos" valor={c.pessoas.ativos} detalhe={`${c.pessoas.total} no cadastro`} />
            <Indicador nome="Novos no mês" valor={c.pessoas.novos_no_mes} />
            <Indicador nome="Documentos vencidos" valor={c.pessoas.documentos_vencidos} to="/pessoas/vencimentos" />
            <Indicador nome="Vencendo em breve" valor={c.pessoas.documentos_vencendo} to="/pessoas/vencimentos" />
          </div>
          {c.pessoas.aniversariantes_mes?.length > 0 && (
            <div className="card" style={{ marginTop: 12 }}>
              <div className="kicker" style={{ marginBottom: 8 }}>Aniversariantes do mês</div>
              <div className="chips">
                {c.pessoas.aniversariantes_mes.map(a => (
                  <Link key={a.id} className="chip" to={`/pessoas/${a.id}`}>{a.dia} · {a.nome}</Link>
                ))}
              </div>
            </div>
          )}
        </section>
      )}

      {c.documentos && (
        <section style={{ marginBottom: 24 }}>
          <div className="flex justify-between items-center">
            <h2 className="section-title">Documentos</h2>
            <Link className="btn btn-ghost btn-sm" to="/documentos">Abrir</Link>
          </div>
          <div className="flex flex-wrap gap-3">
            <Indicador nome="Documentos que você vê" valor={c.documentos.documentos} />
            <Indicador nome="Sob sua responsabilidade" valor={c.documentos.comigo} />
            <Indicador nome="Notificações não lidas" valor={c.documentos.notificacoes_nao_lidas} to="/notificacoes" />
          </div>
        </section>
      )}

      {c.atendimento && (
        <section style={{ marginBottom: 24 }}>
          <div className="flex justify-between items-center">
            <h2 className="section-title">Atendimento</h2>
            <Link className="btn btn-ghost btn-sm" to="/atendimento">Abrir</Link>
          </div>
          <div className="flex flex-wrap gap-3">
            <Indicador nome={dados?.ia ? 'Com o assistente' : 'Abertas'} valor={c.atendimento.abertas} />
            <Indicador nome="Esperando atendente" valor={c.atendimento.escaladas} to="/atendimento?status=escalada" />
            <Indicador nome="Pedidos em aberto" valor={c.atendimento.pedidos_abertos} to="/atendimento/pedidos" />
          </div>
        </section>
      )}

      {c.comercial && (
        <section style={{ marginBottom: 24 }}>
          <div className="flex justify-between items-center">
            <h2 className="section-title">Comercial</h2>
            <Link className="btn btn-ghost btn-sm" to="/comercial">Abrir</Link>
          </div>
          <div className="flex flex-wrap gap-3">
            <Indicador nome="Clientes" valor={c.comercial.clientes} />
            <Indicador nome="Prospects" valor={c.comercial.prospects} to="/comercial/clientes" />
            <Indicador nome="Rotas hoje" valor={c.comercial.rotas_hoje} to="/comercial/rotas" />
            <Indicador nome="Empresas na base" valor={c.comercial.base_receita.toLocaleString('pt-BR')} to="/comercial/prospeccao" />
          </div>
        </section>
      )}

      {dados && Object.keys(c).length === 0 && (
        <p className="muted">Nenhum módulo do seu plano está liberado para o seu usuário. Fale com o administrador.</p>
      )}
    </Layout>
  )
}
