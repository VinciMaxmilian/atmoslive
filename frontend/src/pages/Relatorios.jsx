import { useEffect, useState } from 'react'
import Layout from '../components/Layout'
import api, { mensagemErro } from '../api'

const ROTULO_FORMATO = { csv: 'CSV', xlsx: 'Excel', pdf: 'PDF' }

export default function Relatorios() {
  const [relatorios, setRelatorios] = useState([])
  const [escolhido, setEscolhido] = useState(null)
  const [valores, setValores] = useState({})
  const [projetos, setProjetos] = useState([])
  const [msg, setMsg] = useState({ tipo: '', texto: '' })
  const [baixando, setBaixando] = useState('')

  function flash(tipo, texto) {
    setMsg({ tipo, texto })
    setTimeout(() => setMsg({ tipo: '', texto: '' }), 6000)
  }

  useEffect(() => {
    // O catálogo vem do backend: acrescentar um relatório lá o faz aparecer
    // aqui sem tocar nesta tela.
    api.get('/relatorios')
      .then(r => setRelatorios(r.data.relatorios))
      .catch(err => flash('error', mensagemErro(err, 'Erro ao carregar os relatórios')))
    api.get('/hierarquia/projetos').then(r => setProjetos(r.data)).catch(() => {})
  }, [])

  function selecionar(rel) {
    setEscolhido(escolhido?.chave === rel.chave ? null : rel)
    setValores({})
  }

  async function emitir(formato) {
    const faltando = escolhido.filtros
      .filter(f => f.obrigatorio && !valores[f.nome])
      .map(f => f.rotulo)
    if (faltando.length) {
      flash('error', `Preencha: ${faltando.join(', ')}`)
      return
    }

    setBaixando(formato)
    try {
      const params = { formato }
      for (const [chave, valor] of Object.entries(valores)) {
        if (valor !== '' && valor != null) params[chave] = valor
      }
      const r = await api.get(`/relatorios/${escolhido.chave}`, {
        params, responseType: 'blob',
      })
      // `download` via blob: o endpoint exige o cookie de sessão, então abrir
      // a URL numa aba nova funcionaria, mas perderia o tratamento de erro —
      // um 403 viraria uma aba em branco.
      const url = URL.createObjectURL(r.data)
      const link = document.createElement('a')
      link.href = url
      link.download = `${escolhido.chave}.${formato}`
      document.body.appendChild(link)
      link.click()
      link.remove()
      URL.revokeObjectURL(url)
    } catch (err) {
      flash('error', await mensagemDeBlob(err))
    } finally {
      setBaixando('')
    }
  }

  return (
    <Layout>
      <h1 className="page-title">Relatórios</h1>
      <p className="muted">
        Cada relatório sai em CSV, Excel ou PDF a partir da mesma consulta —
        os três dizem a mesma coisa. Você só vê o que tem permissão de ler.
      </p>

      {msg.texto && <div className={`alert alert-${msg.tipo}`}>{msg.texto}</div>}

      <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
        {relatorios.map(rel => (
          <button
            key={rel.chave}
            className={`card${escolhido?.chave === rel.chave ? ' card-ativo' : ''}`}
            onClick={() => selecionar(rel)}
            style={{
              minWidth: 240, maxWidth: 320, textAlign: 'left', cursor: 'pointer',
              border: escolhido?.chave === rel.chave
                ? '1px solid rgb(var(--c-ink))' : undefined,
            }}
          >
            <strong>{rel.nome}</strong>
            <div className="muted" style={{ fontSize: 13, marginTop: 4 }}>
              {rel.descricao}
            </div>
          </button>
        ))}
      </div>

      {escolhido && (
        <section className="card" style={{ marginTop: 20 }}>
          <h2 className="section-title">{escolhido.nome}</h2>

          {escolhido.filtros.length > 0 && (
            <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', margin: '12px 0' }}>
              {escolhido.filtros.map(f => (
                <label key={f.nome} style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                  <span className="form-label">
                    {f.rotulo}{f.obrigatorio && ' *'}
                  </span>
                  {f.tipo === 'projeto' ? (
                    <select
                      className="input" value={valores[f.nome] ?? ''}
                      onChange={e => setValores({ ...valores, [f.nome]: e.target.value })}
                      aria-label={f.rotulo}
                    >
                      <option value="">Todos</option>
                      {projetos.map(p => <option key={p.id} value={p.id}>{p.nome}</option>)}
                    </select>
                  ) : (
                    <input
                      className="input"
                      type={f.tipo === 'data' ? 'date' : f.tipo === 'numero' ? 'number' : 'text'}
                      value={valores[f.nome] ?? ''}
                      onChange={e => setValores({ ...valores, [f.nome]: e.target.value })}
                      aria-label={f.rotulo}
                    />
                  )}
                </label>
              ))}
            </div>
          )}

          <div style={{ display: 'flex', gap: 10 }}>
            {escolhido.formatos.map(f => (
              <button
                key={f} className="btn btn-primary" disabled={baixando === f}
                onClick={() => emitir(f)}
              >
                {baixando === f ? 'Gerando…' : `Baixar ${ROTULO_FORMATO[f] || f}`}
              </button>
            ))}
          </div>
        </section>
      )}
    </Layout>
  )
}

/**
 * Com `responseType: 'blob'`, o corpo do erro também vem como blob — ler o
 * `detail` exige desembrulhar, senão toda falha viraria "Erro inesperado".
 */
async function mensagemDeBlob(err) {
  const corpo = err?.response?.data
  if (corpo instanceof Blob) {
    try {
      const { detail } = JSON.parse(await corpo.text())
      if (detail) return detail
    } catch {
      // Não era JSON — cai na mensagem genérica.
    }
  }
  return mensagemErro(err, 'Erro ao gerar o relatório')
}
