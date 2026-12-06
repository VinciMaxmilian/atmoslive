import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import ConfirmModal from '../components/ConfirmModal'
import api, { mensagemErro } from '../api'

function quando(iso) {
  return iso ? new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) : '—'
}

function Linha({ rotulo, valor, variavel }) {
  return (
    <tr>
      <th scope="row" style={{ fontWeight: 500 }}>{rotulo}</th>
      <td>{valor}</td>
      <td className="muted"><code>{variavel}</code></td>
    </tr>
  )
}

/**
 * Administração da IA (FASES 71–79): o que está ligado, os limites em vigor,
 * o tamanho do índice do RAG e a reindexação em lote. Provedor, chave e
 * limites vêm do ambiente (`IA_*`) — a tela mostra, não grava: chave de API
 * não passa pelo navegador.
 */
export default function AdminIA() {
  const [indice, setIndice] = useState(null)
  const [tokens, setTokens] = useState([])
  const [apenasPendentes, setApenasPendentes] = useState(true)
  const [limite, setLimite] = useState(10000)
  const [confirmando, setConfirmando] = useState(false)
  const [revogando, setRevogando] = useState(null)
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  async function carregar() {
    try {
      const [i, t] = await Promise.all([
        api.get('/ia/admin/indice'),
        api.get('/mcp/tokens', { params: { todos: true } }),
      ])
      setIndice(i.data)
      setTokens(t.data)
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Erro ao carregar') })
    }
  }

  useEffect(() => { carregar() }, [])

  async function reindexar() {
    setConfirmando(false)
    try {
      await api.post('/ia/admin/reindexar', { apenas_pendentes: apenasPendentes, limite: Number(limite) })
      setMsg({ tipo: 'success', texto: 'Reindexação enfileirada na fila de IA. Atualize em alguns minutos.' })
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Erro ao enfileirar a reindexação') })
    }
  }

  async function revogar() {
    const t = revogando
    setRevogando(null)
    try {
      await api.delete(`/mcp/tokens/${t.id}`)
      await carregar()
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Erro ao revogar') })
    }
  }

  const s = indice?.status
  const ativos = tokens.filter(t => !t.revogado_em && !(t.expira_em && new Date(t.expira_em) < new Date()))

  return (
    <Layout>
      <h1 className="page-title">Inteligência artificial</h1>
      <p className="muted">
        Provedor, limites e índice do assistente. A configuração vem das variáveis
        <code> IA_*</code> do servidor (ver docs/ia.md); a IA só recupera o que cada usuário pode ler.
      </p>
      {msg.texto && <div className={`alert alert-${msg.tipo}`} role="alert">{msg.texto}</div>}

      {s && (
        <section className="card" style={{ marginBottom: 16 }} aria-label="Estado do provedor">
          <h2 className="section-title">Provedor</h2>
          {s.disponivel
            ? <div className="alert alert-success" role="status">
                IA disponível — {s.provedor}{s.modelo ? ` / ${s.modelo}` : ''}
                {s.extrativo ? ' (modo extrativo, sem modelo de linguagem)' : ''}
              </div>
            : <div className="alert alert-info" role="status">IA indisponível. {s.motivo || ''}</div>}
          <table className="table">
            <tbody>
              <Linha rotulo="Provedor" valor={s.provedor} variavel="IA_PROVIDER" />
              <Linha rotulo="Modelo" valor={s.modelo || '—'} variavel="IA_MODELO" />
              <Linha rotulo="Embedding"
                     valor={`${s.embedding?.provedor || 'nenhum'}${s.embedding?.modelo ? ` / ${s.embedding.modelo}` : ''}`}
                     variavel="IA_EMBEDDING_PROVIDER" />
              <Linha rotulo="Recuperação" valor={s.recuperacao === 'hibrida' ? 'híbrida (BM25 + vetor)' : 'lexical (BM25)'}
                     variavel="IA_EMBEDDING_PROVIDER" />
              <Linha rotulo="Tamanho máximo da pergunta" valor={`${s.limites?.pergunta_caracteres} caracteres`}
                     variavel="IA_MAX_PERGUNTA_CARACTERES" />
              <Linha rotulo="Operações por usuário e hora"
                     valor={s.limites?.operacoes_por_hora ? s.limites.operacoes_por_hora : 'sem limite'}
                     variavel="IA_LIMITE_POR_HORA" />
              <Linha rotulo="Sugestões após o upload" valor={s.sugerir_no_upload ? 'sim' : 'não'}
                     variavel="IA_SUGERIR_NO_UPLOAD" />
              <Linha rotulo="Campos aplicados por regra"
                     valor={s.autoaplicar_campos?.length ? s.autoaplicar_campos.join(', ') : 'nenhum (só sugestão)'}
                     variavel="IA_AUTOAPLICAR_CAMPOS" />
              <Linha rotulo="Servidor MCP" valor={s.mcp_habilitado ? 'habilitado' : 'desabilitado'}
                     variavel="MCP_HABILITADO" />
            </tbody>
          </table>
        </section>
      )}

      {indice && (
        <section className="card" style={{ marginBottom: 16 }} aria-label="Índice do RAG">
          <h2 className="section-title">Índice do RAG</h2>
          <div style={{ display: 'flex', gap: 24, flexWrap: 'wrap', marginBottom: 12 }}>
            <div><div className="kicker">Trechos</div><strong>{indice.trechos}</strong></div>
            <div><div className="kicker">Com vetor</div><strong>{indice.trechos_com_vetor}</strong></div>
            <div><div className="kicker">Arquivos indexados</div><strong>{indice.arquivos_indexados}</strong></div>
            <div><div className="kicker">Arquivos pendentes</div><strong>{indice.arquivos_pendentes}</strong></div>
          </div>
          <p className="muted" style={{ fontSize: 13 }}>
            Reindexe depois de instalar a IA numa base com documentos ou de trocar o provedor de
            embedding (vetores de modelos diferentes não se comparam). Roda na fila <code>ai</code>.
          </p>
          <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center' }}>
            <label style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
              <input type="checkbox" checked={apenasPendentes}
                     onChange={e => setApenasPendentes(e.target.checked)} />
              Só arquivos pendentes
            </label>
            <label className="form-label" style={{ margin: 0 }}>Limite de arquivos
              <input className="input" type="number" min={1} max={100000} style={{ width: 110 }}
                     value={limite} onChange={e => setLimite(e.target.value)} />
            </label>
            <button className="btn btn-primary" onClick={() => setConfirmando(true)}>Reindexar</button>
          </div>
        </section>
      )}

      <section className="card" aria-label="Tokens MCP">
        <h2 className="section-title">Tokens MCP ativos</h2>
        <p className="muted" style={{ fontSize: 13 }}>
          Tokens que os usuários criaram para clientes externos. Cada um vê só o que o dono vê.
        </p>
        <table className="table">
          <thead><tr><th>Nome</th><th>Dono</th><th>Prefixo</th><th>Expira</th><th>Último uso</th><th></th></tr></thead>
          <tbody>
            {ativos.map(t => (
              <tr key={t.id}>
                <td>{t.nome}</td>
                <td className="muted">{t.usuario_nome || `#${t.usuario_id}`}</td>
                <td><code>{t.prefixo}…</code></td>
                <td className="muted">{quando(t.expira_em)}</td>
                <td className="muted">{quando(t.ultimo_uso_em)}</td>
                <td><button className="btn btn-danger btn-sm" onClick={() => setRevogando(t)}>Revogar</button></td>
              </tr>
            ))}
            {ativos.length === 0 && <tr><td colSpan={6} className="muted">Nenhum token ativo.</td></tr>}
          </tbody>
        </table>
      </section>

      {confirmando && (
        <ConfirmModal title="Reindexar"
                      message={apenasPendentes
                        ? 'Indexar os arquivos com texto que ainda não têm trechos?'
                        : 'Refazer os trechos (e vetores) de todos os arquivos com texto? Pode levar tempo e, com embedding externo, gera custo.'}
                      confirmLabel="Reindexar" onConfirm={reindexar} onCancel={() => setConfirmando(false)} />
      )}
      {revogando && (
        <ConfirmModal title="Revogar token MCP"
                      message={`Revogar "${revogando.nome}"? O cliente que o usa perde o acesso na hora.`}
                      confirmLabel="Revogar" onConfirm={revogar} onCancel={() => setRevogando(null)} />
      )}
    </Layout>
  )
}
