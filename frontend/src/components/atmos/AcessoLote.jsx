import { useState } from 'react'
import Modal from '../Modal'
import api, { mensagemErro } from '../../api'
import { useDados } from './ui'
import { copiar, urlCompleta } from './LinkSenha'

const SITUACAO = {
  previsto: 'vai receber convite',
  criado: 'convite criado',
  ja_tem: 'já tem acesso',
  sem_email: 'sem e-mail no cadastro',
  email_em_uso: 'e-mail já usado por outro login',
}

/**
 * Dar acesso a várias pessoas de uma vez, por convite. Primeiro mostra quem
 * recebe (simulação), depois cria; ao final entrega os links para quem não
 * recebeu por e-mail, prontos para copiar.
 */
export default function AcessoLote({ categorias, unidades, rotuloPessoas, onClose, onPronto }) {
  const perfis = useDados('/permissoes/perfis').dados || []
  const [f, setF] = useState({ categoria_id: '', unidade_id: '', perfis: [] })
  const [previa, setPrevia] = useState(null)
  const [resultado, setResultado] = useState(null)
  const [erro, setErro] = useState('')
  const [ocupado, setOcupado] = useState(false)
  const [copiado, setCopiado] = useState(false)

  const corpo = simular => ({
    categoria_id: f.categoria_id ? Number(f.categoria_id) : null,
    unidade_id: f.unidade_id ? Number(f.unidade_id) : null,
    perfis: f.perfis,
    simular,
  })
  async function chamar(simular) {
    setErro(''); setOcupado(true)
    try {
      const r = await api.post('/pessoas/acesso/lote', corpo(simular))
      if (simular) setPrevia(r.data); else { setResultado(r.data); onPronto(r.data.criados) }
    } catch (err) {
      setErro(mensagemErro(err, 'Não foi possível concluir'))
    } finally {
      setOcupado(false)
    }
  }
  const mudar = (chave, valor) => { setF(x => ({ ...x, [chave]: valor })); setPrevia(null) }
  const alternar = nome => mudar('perfis', f.perfis.includes(nome) ? f.perfis.filter(n => n !== nome) : [...f.perfis, nome])
  const lista = resultado || previa
  const vaoReceber = previa ? previa.itens.filter(i => i.situacao === 'previsto').length : 0
  const semEmail = resultado ? resultado.itens.filter(i => i.situacao === 'criado' && !i.enviado) : []

  return (
    <Modal title={`Dar acesso em lote: ${rotuloPessoas}`} onClose={onClose} maxWidth={760}>
      {erro && <div className="alert alert-error">{erro}</div>}
      {!resultado && (
        <>
          <p className="muted text-sm">
            Cada pessoa ativa do filtro, com e-mail no cadastro e ainda sem login, recebe um convite para criar a
            própria senha. O usuário é o começo do e-mail (ana.souza@… vira ana.souza).
          </p>
          <div className="grid-2" style={{ gap: 12 }}>
            <label className="form-label">Vínculo
              <select className="input" value={f.categoria_id} onChange={e => mudar('categoria_id', e.target.value)}>
                <option value="">Todos</option>
                {categorias.map(c => <option key={c.id} value={c.id}>{c.nome}</option>)}
              </select>
            </label>
            <label className="form-label">Filial
              <select className="input" value={f.unidade_id} onChange={e => mudar('unidade_id', e.target.value)}>
                <option value="">Todas</option>
                {unidades.map(u => <option key={u.id} value={u.id}>{u.nome}</option>)}
              </select>
            </label>
          </div>
          <div className="kicker" style={{ margin: '12px 0 6px' }}>Perfis de quem receber acesso</div>
          <div className="perm-grid">
            {perfis.filter(x => x.ativo !== false).map(x => (
              <label key={x.id} className="perm-check"><input type="checkbox" checked={f.perfis.includes(x.nome)} onChange={() => alternar(x.nome)} /> {x.nome}</label>
            ))}
          </div>
          <p className="muted text-sm">Sem perfil marcado, recebe o perfil padrão.</p>
        </>
      )}

      {lista && (
        <div className="table-wrap" style={{ maxHeight: 320, overflow: 'auto', margin: '12px 0' }}>
          <table className="lote-tabela">
            <thead><tr><th>Pessoa</th><th>Usuário</th><th>Situação</th></tr></thead>
            <tbody>
              {lista.itens.length === 0 && <tr><td colSpan={3} className="muted">Ninguém neste filtro.</td></tr>}
              {lista.itens.map(i => (
                <tr key={i.pessoa_id}>
                  <td>{i.nome}<br /><small className="muted">{i.email || 'sem e-mail'}</small></td>
                  <td>{i.username || '—'}</td>
                  <td className={i.situacao === 'criado' ? 'lote-situacao-criado' : i.situacao === 'previsto' ? '' : 'muted'}>
                    {SITUACAO[i.situacao] || i.situacao}{i.situacao === 'criado' && (i.enviado ? ' · e-mail enviado' : ' · entregar o link')}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {resultado ? (
        <>
          <div className="alert alert-success">{resultado.criados} acesso(s) criado(s){resultado.ignorados ? `, ${resultado.ignorados} ignorado(s)` : ''}.</div>
          {semEmail.length > 0 && (
            <div className="flex gap-2 items-center flex-wrap">
              <span className="text-sm">{semEmail.length} convite(s) não saíram por e-mail: copie a lista com os links e entregue a cada pessoa.</span>
              <button className="btn btn-secondary btn-sm" type="button" onClick={async () => setCopiado(await copiar(
                semEmail.map(i => `${i.nome};${i.username};${urlCompleta(i.link)}`).join('\n')))}>
                {copiado ? 'Copiado' : 'Copiar nomes, usuários e links'}
              </button>
            </div>
          )}
          <div className="flex justify-end" style={{ marginTop: 12 }}><button className="btn btn-primary" type="button" onClick={onClose}>Concluir</button></div>
        </>
      ) : (
        <div className="flex gap-2 justify-end" style={{ marginTop: 12 }}>
          <button className="btn btn-secondary" type="button" onClick={onClose}>Cancelar</button>
          {previa
            ? <button className={`btn btn-primary${ocupado ? ' btn-loading' : ''}`} type="button" disabled={ocupado || !vaoReceber} onClick={() => chamar(false)}>
                {vaoReceber ? `Criar ${vaoReceber} acesso(s)` : 'Ninguém para convidar'}
              </button>
            : <button className={`btn btn-primary${ocupado ? ' btn-loading' : ''}`} type="button" disabled={ocupado || (!f.categoria_id && !f.unidade_id)} onClick={() => chamar(true)}>
                Ver quem recebe
              </button>}
        </div>
      )}
      {!previa && !resultado && !f.categoria_id && !f.unidade_id && <p className="muted text-sm" style={{ textAlign: 'right' }}>Escolha um vínculo ou uma filial.</p>}
    </Modal>
  )
}
