import { useState } from 'react'
import Modal from '../Modal'
import api, { mensagemErro } from '../../api'
import { Campo, Carregando, useDados } from './ui'

/**
 * Lista + formulário (criar/editar em janela) para cadastros simples.
 *
 * campos: [{ nome, rotulo, tipo: 'texto'|'numero'|'data'|'hora'|'select'|'multi'|'bool'|'area',
 *            opcoes: [[valor, nome]], obrigatorio, ajuda, padrao }]
 * colunas: [{ rotulo, valor: item => conteúdo }]
 * O PUT manda o formulário inteiro (os schemas do backend são de substituição).
 */
export default function Cadastro({
  titulo, url, campos, colunas, podeEditar, params, vazio = 'Nada cadastrado.', acoes, onSalvo, rotuloNovo = '+ Novo',
}) {
  const { dados, carregando, erro, recarregar } = useDados(url, params)
  const [edicao, setEdicao] = useState(null)

  return (
    <div className="card" style={{ marginBottom: 16 }}>
      <div className="flex justify-between items-center">
        {titulo && <div className="section-title">{titulo}</div>}
        {podeEditar && <button className="btn btn-primary btn-sm" type="button" onClick={() => setEdicao({})}>{rotuloNovo}</button>}
      </div>
      {erro && <div className="alert alert-error">{erro}</div>}
      {carregando && !dados ? <Carregando /> : (
        <div className="table-wrap">
          <table>
            <thead><tr>{colunas.map(c => <th key={c.rotulo}>{c.rotulo}</th>)}<th /></tr></thead>
            <tbody>
              {dados?.length === 0 && <tr><td colSpan={colunas.length + 1} className="muted">{vazio}</td></tr>}
              {dados?.map(item => (
                <tr key={item.id} className={item.ativo === false ? 'linha-inativa' : undefined}>
                  {colunas.map(c => <td key={c.rotulo}>{c.valor(item)}</td>)}
                  <td style={{ whiteSpace: 'nowrap' }}>
                    {acoes && acoes(item, recarregar)}
                    {podeEditar && <button className="btn btn-ghost btn-sm" type="button" onClick={() => setEdicao(item)}>Editar</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {edicao && (
        <Formulario titulo={edicao.id ? 'Editar' : rotuloNovo.replace('+ ', '')} campos={campos} inicial={edicao}
                    onClose={() => setEdicao(null)}
                    onSalvar={async dados => {
                      if (edicao.id) await api.put(`${url}/${edicao.id}`, dados)
                      else await api.post(url, dados)
                      setEdicao(null)
                      await recarregar()
                      if (onSalvo) onSalvo()
                    }} />
      )}
    </div>
  )
}

export function Formulario({ titulo, campos, inicial, onClose, onSalvar }) {
  const [f, setF] = useState(() => Object.fromEntries(campos.map(c => [c.nome,
    inicial[c.nome] ?? c.padrao ?? (c.tipo === 'bool' ? true : c.tipo === 'multi' ? [] : '')])))
  const [erro, setErro] = useState('')
  const [salvando, setSalvando] = useState(false)

  async function salvar(e) {
    e.preventDefault()
    setSalvando(true)
    setErro('')
    const dados = {}
    for (const c of campos) {
      let v = f[c.nome]
      if (c.tipo === 'numero' || (c.tipo === 'select' && c.numerico)) v = v === '' || v === null ? null : Number(v)
      else if (c.tipo === 'multi') v = v.length ? v.map(Number) : (c.listaVazia ? [] : null)
      else if (v === '') v = null
      dados[c.nome] = v
    }
    try { await onSalvar(dados) } catch (err) { setErro(mensagemErro(err, 'Erro ao salvar')) } finally { setSalvando(false) }
  }

  const mudar = (nome, valor) => setF(x => ({ ...x, [nome]: valor }))
  return (
    <Modal title={titulo} onClose={onClose} maxWidth={620}>
      <form onSubmit={salvar}>
        {erro && <div className="alert alert-error">{erro}</div>}
        <div className="grid-2" style={{ gap: 12 }}>
          {campos.map(c => (
            <Campo key={c.nome} rotulo={`${c.rotulo}${c.obrigatorio ? ' *' : ''}`} ajuda={c.ajuda}
                   largura={c.tipo === 'area' || c.tipo === 'multi' ? 2 : undefined}>
              {c.tipo === 'select' ? (
                <select className="form-control" required={c.obrigatorio} value={f[c.nome] ?? ''} onChange={e => mudar(c.nome, e.target.value)}>
                  {!c.obrigatorio && <option value="">—</option>}
                  {c.opcoes.map(([v, n]) => <option key={v} value={v}>{n}</option>)}
                </select>
              ) : c.tipo === 'multi' ? (
                <div className="perm-grid">
                  {c.opcoes.map(([v, n]) => (
                    <label key={v} className="perm-check">
                      <input type="checkbox" checked={f[c.nome].map(String).includes(String(v))}
                             onChange={() => mudar(c.nome, f[c.nome].map(String).includes(String(v))
                               ? f[c.nome].filter(x => String(x) !== String(v)) : [...f[c.nome], v])} /> {n}
                    </label>
                  ))}
                </div>
              ) : c.tipo === 'bool' ? (
                <input type="checkbox" checked={Boolean(f[c.nome])} onChange={e => mudar(c.nome, e.target.checked)} />
              ) : c.tipo === 'area' ? (
                <textarea className="form-control" rows={4} required={c.obrigatorio} value={f[c.nome] ?? ''} onChange={e => mudar(c.nome, e.target.value)} />
              ) : (
                <input className="form-control" required={c.obrigatorio}
                       type={{ numero: 'number', data: 'date', hora: 'time' }[c.tipo] || 'text'}
                       step={c.passo} min={c.minimo}
                       value={f[c.nome] ?? ''} onChange={e => mudar(c.nome, e.target.value)} />
              )}
            </Campo>
          ))}
        </div>
        <button className={`btn btn-primary${salvando ? ' btn-loading' : ''}`} disabled={salvando} type="submit">Salvar</button>
      </form>
    </Modal>
  )
}
