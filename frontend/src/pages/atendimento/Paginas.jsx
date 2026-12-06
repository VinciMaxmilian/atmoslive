import { useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../../components/Layout'
import Cadastro from '../../components/atmos/Cadastro'
import { Aviso, Campo, Carregando, formatarDataHora, useAviso, useDados } from '../../components/atmos/ui'
import api from '../../api'
import { iaAtiva, pode, rotulo, usePlataforma } from '../../lib/plataforma'

export function Pedidos() {
  const plat = usePlataforma()
  const [status, setStatus] = useState('aberto')
  const { dados, recarregar } = useDados('/atendimento/pedidos', { status: status || undefined })
  const { aviso, erro } = useAviso()
  async function mudar(p, s) { try { await api.put(`/atendimento/pedidos/${p.id}`, { status: s }); await recarregar() } catch (e) { erro(e) } }
  return (
    <Layout>
      <h1 className="page-title">Pedidos</h1>
      <p className="muted">Registrados durante as conversas (reembolso, segunda via, agendamento…).</p>
      <Aviso aviso={aviso} />
      <div className="chips" style={{ marginBottom: 12 }}>
        {[['aberto', 'Abertos'], ['concluido', 'Concluídos'], ['cancelado', 'Cancelados'], ['', 'Todos']].map(([v, n]) => (
          <button key={v} type="button" className={`chip${status === v ? ' chip-ativo' : ''}`} onClick={() => setStatus(v)}>{n}</button>
        ))}
      </div>
      <div className="card">
        <div className="table-wrap">
          <table><thead><tr><th>Quando</th><th>Tipo</th><th>Descrição</th><th>Conversa</th><th>Situação</th><th /></tr></thead>
            <tbody>
              {dados?.length === 0 && <tr><td colSpan={6} className="muted">Nenhum pedido.</td></tr>}
              {dados?.map(p => (
                <tr key={p.id}>
                  <td>{formatarDataHora(p.criado_em)}</td><td><strong>{p.tipo}</strong></td><td>{p.descricao}</td>
                  <td><Link to={`/atendimento?conversa=${p.conversa_id}`}>#{p.conversa_id}</Link>
                    {p.pessoa_id && <> · <Link to={`/pessoas/${p.pessoa_id}`}>ficha</Link></>}</td>
                  <td>{p.status}</td>
                  <td>{pode(plat, 'atendimento:responder') && p.status === 'aberto' && <>
                    <button className="btn btn-primary btn-sm" type="button" onClick={() => mudar(p, 'concluido')}>Concluir</button>
                    <button className="btn btn-ghost btn-sm" type="button" onClick={() => mudar(p, 'cancelado')}>Cancelar</button>
                  </>}</td>
                </tr>
              ))}
            </tbody></table>
        </div>
      </div>
    </Layout>
  )
}

export function Equipes() {
  const plat = usePlataforma()
  const usuarios = useDados(plat?.usuario?.admin ? '/usuarios' : null).dados || []
  return (
    <Layout>
      <h1 className="page-title">{rotulo(plat, 'equipe', true)}</h1>
      <p className="muted">Para onde as conversas vão. {iaAtiva(plat) ? 'O assistente lê a descrição para decidir a quem transferir.' : ''}</p>
      <Cadastro url="/atendimento/equipes" podeEditar={pode(plat, 'atendimento:configurar') && usuarios.length > 0}
        rotuloNovo={`+ ${rotulo(plat, 'equipe')}`}
        colunas={[{ rotulo: 'Nome', valor: e => <strong>{e.nome}</strong> },
          { rotulo: 'Descrição para o assistente', valor: e => e.descricao_para_ia || '—' },
          { rotulo: 'Membros', valor: e => e.membros.map(id => usuarios.find(u => u.id === id)?.username || `#${id}`).join(', ') || '—' }]}
        campos={[{ nome: 'nome', rotulo: 'Nome', obrigatorio: true },
          { nome: 'descricao_para_ia', rotulo: 'Do que esta equipe cuida', tipo: 'area', padrao: '' },
          { nome: 'membros', rotulo: 'Membros (usuários)', tipo: 'multi', listaVazia: true, opcoes: usuarios.map(u => [u.id, u.username]) },
          { nome: 'ativo', rotulo: 'Ativa', tipo: 'bool' }]} />
    </Layout>
  )
}

export function Conhecimento() {
  const { dados, recarregar, carregando } = useDados('/atendimento/conhecimento')
  const [f, setF] = useState({ titulo: '', texto: '' })
  const { aviso, ok, erro } = useAviso()
  async function criar(e) {
    e.preventDefault()
    try { await api.post('/atendimento/conhecimento', f); setF({ titulo: '', texto: '' }); await recarregar(); ok('Texto adicionado.') } catch (err) { erro(err) }
  }
  async function enviar(e) {
    const arquivo = e.target.files[0]
    if (!arquivo) return
    const fd = new FormData()
    fd.append('arquivo', arquivo)
    try { await api.post('/atendimento/conhecimento/upload', fd); await recarregar(); ok('Arquivo adicionado.') } catch (err) { erro(err) }
    e.target.value = ''
  }
  async function excluir(b) { try { await api.delete(`/atendimento/conhecimento/${b.id}`); await recarregar() } catch (err) { erro(err) } }
  return (
    <Layout>
      <h1 className="page-title">Base de conhecimento</h1>
      <p className="muted">O que o assistente sabe: perguntas frequentes, políticas, horários. Com o módulo Documentos, ele também lê o acervo liberado para o usuário de serviço <code>atendimento.assistente</code>.</p>
      <Aviso aviso={aviso} />
      <form className="card" style={{ marginBottom: 16 }} onSubmit={criar}>
        <Campo rotulo="Título *"><input className="form-control" required value={f.titulo} onChange={e => setF(x => ({ ...x, titulo: e.target.value }))} /></Campo>
        <Campo rotulo="Texto *"><textarea className="form-control" rows={6} required value={f.texto} onChange={e => setF(x => ({ ...x, texto: e.target.value }))} /></Campo>
        <div className="flex gap-2 items-center">
          <button className="btn btn-primary" type="submit">Adicionar</button>
          <label className="btn btn-secondary">Enviar PDF/TXT<input type="file" accept=".pdf,.txt,.md,.csv" hidden onChange={enviar} /></label>
        </div>
      </form>
      <div className="card">
        {carregando && !dados ? <Carregando /> : (
          <div className="table-wrap">
            <table><thead><tr><th>Título</th><th>Trechos</th><th>Situação</th><th>Criado</th><th /></tr></thead>
              <tbody>
                {dados?.length === 0 && <tr><td colSpan={5} className="muted">Nada ainda.</td></tr>}
                {dados?.map(b => (
                  <tr key={b.id}>
                    <td><strong>{b.titulo}</strong>{b.erro && <div className="muted text-sm">{b.erro}</div>}</td>
                    <td>{b.trechos}</td><td>{b.status}</td><td>{formatarDataHora(b.criado_em)}</td>
                    <td><button className="btn btn-danger-link" type="button" onClick={() => excluir(b)}>Excluir</button></td>
                  </tr>
                ))}
              </tbody></table>
          </div>
        )}
      </div>
    </Layout>
  )
}

const MENSAGENS = [
  ['mensagem_escalada', 'Ao encaminhar para atendente'], ['mensagem_transferencia', 'Quando o cliente pede um humano'],
  ['mensagem_fallback', 'Quando a IA não consegue responder'], ['mensagem_despedida', 'Despedida'],
  ['mensagem_avaliacao', 'Pedido de avaliação (1 a 5)'], ['mensagem_agradecimento', 'Agradecimento pela nota'],
]

export function Configuracao() {
  const plat = usePlataforma()
  const ia = iaAtiva(plat)
  const { dados, setDados, carregando } = useDados('/atendimento/config')
  const canal = useDados('/atendimento/canal').dados
  const { aviso, ok, erro } = useAviso()
  const [teste, setTeste] = useState({ texto: '', respostas: [] })
  const [qr, setQr] = useState(null)

  if (carregando && !dados) return <Layout><Carregando /></Layout>
  const mudar = c => e => setDados(d => ({ ...d, [c]: e.target.type === 'checkbox' ? e.target.checked : e.target.value }))

  async function salvar(e) {
    e.preventDefault()
    try { const r = await api.put('/atendimento/config', { ...dados, temperatura: Number(dados.temperatura) }); setDados(r.data); ok('Configuração salva.') } catch (err) { erro(err) }
  }
  async function testar(e) {
    e.preventDefault()
    try { const r = await api.post('/atendimento/testar', { texto: teste.texto }); setTeste({ texto: '', respostas: [...teste.respostas, ['você', teste.texto], ...r.data.respostas.map(x => ['assistente', x])] }) } catch (err) { erro(err) }
  }
  async function conectarWhatsApp() {
    try { await api.post('/atendimento/canal/evolution/instancia').catch(() => {}); const r = await api.get('/atendimento/canal/evolution/qr'); setQr(r.data) } catch (err) { erro(err) }
  }

  return (
    <Layout>
      <h1 className="page-title">Configuração do atendimento</h1>
      <Aviso aviso={aviso} />
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="section-title">Canal</div>
        <p>{{ meta: 'WhatsApp oficial e Instagram (Meta) configurados.', evolution: 'WhatsApp de testes (Evolution).',
          nenhum: 'Nenhum canal configurado no servidor (META_* ou EVOLUTION_*). O chat do site e o teste continuam funcionando.' }[canal?.modo] || '…'}</p>
        {canal?.modo === 'evolution' && <button className="btn btn-secondary btn-sm" type="button" onClick={conectarWhatsApp}>Conectar WhatsApp (QR code)</button>}
        {qr?.base64 && <img src={qr.base64} alt="QR code do WhatsApp" style={{ maxWidth: 260, display: 'block', marginTop: 12 }} />}
      </div>
      <form className="card" style={{ marginBottom: 16 }} onSubmit={salvar}>
        {ia ? (
          <>
            <div className="section-title">Assistente</div>
            <div className="grid-2" style={{ gap: 12 }}>
              <Campo rotulo="Nome do assistente"><input className="form-control" value={dados.nome_assistente} onChange={mudar('nome_assistente')} /></Campo>
              <Campo rotulo="Criatividade (0 a 2)"><input className="form-control" type="number" min="0" max="2" step="0.1" value={dados.temperatura} onChange={mudar('temperatura')} /></Campo>
            </div>
            <Campo rotulo="Instruções (prompt)" ajuda="Use {org} para o nome da organização. Vazio = instrução padrão.">
              <textarea className="form-control" rows={5} value={dados.prompt_sistema} onChange={mudar('prompt_sistema')} />
            </Campo>
            <div className="perm-grid">
              <label className="perm-check"><input type="checkbox" checked={dados.ia_ativa} onChange={mudar('ia_ativa')} /> Assistente responde sozinho</label>
              <label className="perm-check"><input type="checkbox" checked={dados.usar_base_conhecimento} onChange={mudar('usar_base_conhecimento')} /> Usa a base de conhecimento</label>
              <label className="perm-check"><input type="checkbox" checked={dados.usar_documentos} onChange={mudar('usar_documentos')} /> Usa o acervo do Documentos</label>
              <label className="perm-check"><input type="checkbox" checked={dados.usar_cadastro_pessoas} onChange={mudar('usar_cadastro_pessoas')} /> Identifica a pessoa no cadastro</label>
              <label className="perm-check"><input type="checkbox" checked={dados.pedir_avaliacao} onChange={mudar('pedir_avaliacao')} /> Pede avaliação ao encerrar</label>
            </div>
          </>
        ) : <p className="muted">Plano sem IA: as conversas vão direto para os atendentes. Ajuste abaixo as mensagens automáticas.</p>}
        <div className="section-title" style={{ marginTop: 16 }}>Mensagens automáticas</div>
        <div className="grid-2" style={{ gap: 12 }}>
          {MENSAGENS.filter(([c]) => ia || ['mensagem_escalada', 'mensagem_agradecimento'].includes(c)).map(([c, n]) => (
            <Campo key={c} rotulo={n}><textarea className="form-control" rows={2} value={dados[c]} onChange={mudar(c)} /></Campo>
          ))}
        </div>
        <button className="btn btn-primary" type="submit">Salvar</button>
      </form>
      {ia && (
        <form className="card" onSubmit={testar}>
          <div className="section-title">Testar o assistente</div>
          <ul className="lista-simples">{teste.respostas.map(([quem, t], i) => <li key={i}><strong>{quem}:</strong> {t}</li>)}</ul>
          <div className="flex gap-2">
            <input className="input" style={{ flex: 1 }} placeholder="Escreva como um cliente…" aria-label="Mensagem de teste" value={teste.texto} onChange={e => setTeste(x => ({ ...x, texto: e.target.value }))} />
            <button className="btn btn-secondary" type="submit" disabled={!teste.texto.trim()}>Enviar</button>
          </div>
        </form>
      )}
    </Layout>
  )
}

