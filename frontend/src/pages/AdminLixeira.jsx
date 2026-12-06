import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import api, { mensagemErro } from '../api'

function quando(iso) {
  return iso ? new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) : '—'
}

/**
 * Lixeira (FASE 40). Excluir não apaga: arquivos, revisões e histórico ficam,
 * e restaurar devolve o documento como era. Só aparece o que o usuário pode
 * excluir — a permissão é conferida no projeto, no servidor.
 */
export default function AdminLixeira() {
  const [itens, setItens] = useState([])
  const [msg, setMsg] = useState({ tipo: '', texto: '' })

  async function carregar() {
    try {
      setItens((await api.get('/lixeira/documentos')).data)
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Erro ao carregar a lixeira') })
    }
  }

  useEffect(() => { carregar() }, [])

  async function restaurar(item) {
    try {
      await api.post(`/lixeira/documentos/${item.id}/restaurar`)
      setMsg({ tipo: 'success', texto: `${item.codigo} restaurado.` })
      await carregar()
    } catch (err) {
      setMsg({ tipo: 'error', texto: mensagemErro(err, 'Erro ao restaurar') })
    }
  }

  return (
    <Layout>
      <h1 className="page-title">Lixeira</h1>
      <p className="muted">
        Documentos excluídos ficam aqui com tudo o que tinham. Enquanto estão na
        lixeira, ninguém os vê, baixa ou pré-visualiza — nem o administrador.
      </p>
      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}
      <table className="table">
        <thead>
          <tr><th>Código</th><th>Título</th><th>Projeto</th><th>Excluído em</th><th>Por</th><th>Motivo</th><th></th></tr>
        </thead>
        <tbody>
          {itens.map(i => (
            <tr key={i.id}>
              <td><strong>{i.codigo}</strong></td>
              <td>{i.titulo}</td>
              <td className="muted">{i.projeto}</td>
              <td className="muted">{quando(i.excluido_em)}</td>
              <td>{i.excluido_por || '—'}</td>
              <td className="muted">{i.motivo_exclusao}</td>
              <td><button className="btn btn-secondary btn-sm" onClick={() => restaurar(i)}>Restaurar</button></td>
            </tr>
          ))}
          {itens.length === 0 && <tr><td colSpan={7} className="muted">Lixeira vazia.</td></tr>}
        </tbody>
      </table>
    </Layout>
  )
}
