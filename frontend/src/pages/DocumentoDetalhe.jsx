import { useState, useEffect, useRef } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
import Layout from '../components/Layout'
import GlassTabs from '../components/GlassTabs'
import Modal from '../components/Modal'
import Comentarios from '../components/Comentarios'
import Revisoes from '../components/Revisoes'
import Visualizador from '../components/Visualizador'
import Assinaturas from '../components/Assinaturas'
import CopiasControladas from '../components/CopiasControladas'
import CicloDocumento from '../components/CicloDocumento'
import FormularioDocumento from '../components/FormularioDocumento'
import RelacoesDocumento from '../components/RelacoesDocumento'
import AssistenteDocumento from '../components/AssistenteDocumento'
import { useAuth } from '../contexts/AuthContext'
import { ligada, useFlags } from '../lib/flags'
import api, { baixarArquivo, baixarDe, mensagemErro } from '../api'

// FASE 60: estado do antivírus por arquivo. Nulo (não verificado) e limpo não
// mostram nada; `retido` esconde as ações — o servidor responderia 423.
const ANTIVIRUS = {
  infectado: { rotulo: 'Ameaça detectada', classe: 'badge-red', retido: true,
               dica: 'O antivírus encontrou ameaça. O arquivo está em quarentena.' },
  pendente: { rotulo: 'Em verificação', classe: 'badge-orange', retido: true,
              dica: 'Aguardando a verificação antivírus.' },
  erro: { rotulo: 'Verificação falhou', classe: 'badge-orange',
          dica: 'O antivírus não respondeu. O administrador pode reverificar.' },
}

const ABAS = [
  { key: 'arquivos',    label: 'Arquivos',            icon: '📎' },
  { key: 'revisoes',    label: 'Revisões',            icon: '🗂️' },
  { key: 'comentarios', label: 'Comentários',         icon: '💬' },
  { key: 'assinaturas', label: 'Assinaturas',         icon: '✍️', flag: 'assinatura' },   // FASE 96
  { key: 'copias',      label: 'Cópias',              icon: '📑' },
  { key: 'historico',   label: 'Histórico Workflow',  icon: '🔄' },
  { key: 'formulario',  label: 'Formulário de Dados', icon: '📝' },
  { key: 'relacoes',    label: 'Relações e ativos' },   // FASES 50–51
  { key: 'ia',          label: 'IA', flag: 'ia' },      // FASES 74, 76–78 (+ flag, FASE 96)
]

const MAX_SIZE = 100 * 1024 * 1024

export default function DocumentoDetalhe() {
  const { id } = useParams()
  const { isAdmin } = useAuth()
  const flags = useFlags()
  const nav = useNavigate()
  const fileRef = useRef()

  const [doc, setDoc] = useState(null)
  const [aba, setAba] = useState('arquivos')
  const [loading, setLoading] = useState(true)

  const [modalUpload, setModalUpload] = useState(false)
  const [arquivoNovo, setArquivoNovo] = useState(null)
  const [obsUpload, setObsUpload] = useState('')
  const [uploadOver, setUploadOver] = useState(false)
  const [uploading, setUploading] = useState(false)

  const [msg, setMsg] = useState({ tipo: '', texto: '' })
  const [baixandoId, setBaixandoId] = useState(null)
  const [vendo, setVendo] = useState(null)   // arquivo aberto na prévia (FASE 32)
  const [excluindo, setExcluindo] = useState(false)   // FASE 40
  const [motivoExclusao, setMotivoExclusao] = useState('')
  // As revisões alimentam o filtro do painel de comentários (FASE 16).
  const [revisoes, setRevisoes] = useState([])
  // Ações de workflow que ESTE usuário pode executar agora (aprovar, reprovar…).
  const [acoes, setAcoes] = useState({ acoes: [], motivo: null })
  const [acaoAberta, setAcaoAberta] = useState(null)
  const [obsAcao, setObsAcao] = useState('')
  const [transitando, setTransitando] = useState(false)

  useEffect(() => { carregar() }, [id])

  async function baixar(arquivo) {
    setBaixandoId(arquivo.id)
    try {
      await baixarArquivo(arquivo.id, arquivo.arquivo_nome)
    } catch (err) {
      flash('erro', mensagemErro(err, 'Falha ao baixar o arquivo'))
    } finally {
      setBaixandoId(null)
    }
  }

  async function carregar() {
    setLoading(true)
    try {
      const res = await api.get(`/documentos/${id}`)
      setDoc(res.data)
      // Falha aqui não pode impedir a tela de abrir: só o filtro por revisão
      // fica sem opções.
      api.get(`/documentos/${id}/revisoes`)
        .then(r => setRevisoes(r.data))
        .catch(() => setRevisoes([]))
      api.get(`/documentos/${id}/acoes`)
        .then(r => setAcoes(r.data))
        .catch(() => setAcoes({ acoes: [], motivo: null }))
    } finally { setLoading(false) }
  }

  async function transitar() {
    setTransitando(true)
    try {
      await api.post(`/documentos/${id}/transitar`,
        { acao: acaoAberta.acao, observacao: obsAcao.trim() || null })
      flash('sucesso', `${acaoAberta.rotulo}: documento encaminhado`)
      setAcaoAberta(null)
      setObsAcao('')
      await carregar()
    } catch (err) {
      flash('erro', mensagemErro(err, 'Não foi possível executar a ação'))
    } finally {
      setTransitando(false)
    }
  }

  function flash(tipo, texto) {
    setMsg({ tipo, texto })
    setTimeout(() => setMsg({ tipo: '', texto: '' }), 4000)
  }


  async function enviarNovoArquivo() {
    if (!arquivoNovo) return
    if (arquivoNovo.size > MAX_SIZE) { flash('error', 'Arquivo excede 100MB'); return }
    setUploading(true)
    try {
      const fd = new FormData()
      fd.append('arquivo', arquivoNovo)
      if (obsUpload.trim()) fd.append('observacao', obsUpload.trim())
      const res = await api.post(`/documentos/${id}/upload-revisao`, fd)
      setDoc(res.data)
      setModalUpload(false)
      setArquivoNovo(null)
      setObsUpload('')
      flash('success', `Arquivo Rev ${res.data.revisao_label} enviado!`)
    } catch (err) {
      flash('error', mensagemErro(err, 'Erro no upload'))
    } finally { setUploading(false) }
  }

  function fecharModal() {
    if (uploading) return
    setModalUpload(false)
    setArquivoNovo(null)
    setObsUpload('')
  }

  function dotColor(acao) {
    if (acao === 'aprovado')  return 'green'
    if (acao === 'reprovado') return 'red'
    return ''
  }

  if (loading) return (
    <Layout>
      <div className="page-body" style={{ textAlign: 'center', paddingTop: 80 }}>
        <div className="spinner" />
        <p className="text-muted">Carregando documento...</p>
      </div>
    </Layout>
  )

  if (!doc) return (
    <Layout>
      <div className="page-body">
        <div className="alert alert-error">Documento não encontrado.</div>
      </div>
    </Layout>
  )

  return (
    <Layout>
      <div className="page-header">
        <div>
          <h1>{doc.nome}</h1>
          <div className="sub">
            <code>
              {doc.codigo}
            </code>
            {' '}
            <span className="badge badge-green" style={{ fontSize: 12 }}>Rev {doc.revisao_label}</span>
          </div>
        </div>
        <button className="btn btn-secondary" onClick={() => nav(-1)}>← Voltar</button>
      </div>

      <div className="page-body">
        {msg.texto && (
          <div className={`alert alert-${msg.tipo === 'error' ? 'error' : 'success'}`}
            onClick={() => setMsg({ tipo: '', texto: '' })}>
            {msg.texto}
          </div>
        )}

        {/* ── Info card ── */}
        <div className="card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 16, flexWrap: 'wrap' }}>
            {/* Campos info — grid evita sobreposição */}
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, auto)', gap: '0 32px', alignItems: 'start' }}>
              <div>
                <div className="text-sm text-muted" style={{ marginBottom: 4 }}>Responsável</div>
                <div style={{ fontWeight: 600, fontSize: 15 }}>{doc.responsavel?.username}</div>
              </div>
              <div>
                <div className="text-sm text-muted" style={{ marginBottom: 4 }}>Criado em</div>
                <div style={{ fontWeight: 500, fontSize: 14 }}>
                  {new Date(doc.created_at).toLocaleDateString('pt-BR')}
                </div>
              </div>
              <div>
                <div className="text-sm text-muted" style={{ marginBottom: 4 }}>Revisão atual</div>
                <span className="badge badge-green">
                  Rev {doc.revisao_label}
                  {doc.revisao_indice > 0 && ` (${doc.revisao_indice + 1}ª)`}
                </span>
              </div>
            </div>

            {/* Ações */}
            <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
              {doc.atividade_atual ? (
                <span className="badge badge-blue" style={{ fontSize: 13, padding: '7px 16px' }}>
                  <span className="status-dot blue" />
                  Fluxo {doc.atividade_atual.fluxo?.numero} · {doc.atividade_atual.nome}
                </span>
              ) : (
                <span className="badge badge-gray">Sem fluxo</span>
              )}
              {acoes.acoes.map(a => (
                <button key={a.acao} type="button"
                  className={`btn btn-sm ${a.acao === 'reprovado' ? 'btn-danger' : 'btn-primary'}`}
                  onClick={() => { setAcaoAberta(a); setObsAcao('') }}>
                  {a.rotulo}
                </button>
              ))}
              {!acoes.acoes.length && acoes.motivo && doc.atividade_atual && (
                <span className="text-sm text-muted">{acoes.motivo}</span>
              )}
              <button className="btn btn-orange btn-sm" onClick={() => setModalUpload(true)}>
                ⬆ Nova Revisão
              </button>
              <button className="btn btn-danger btn-sm" onClick={() => setExcluindo(true)}>
                Excluir
              </button>
            </div>
          </div>
        </div>

        {/* FASE 38: faixa de status — documento fora de uso fica evidente. */}
        <CicloDocumento documentoId={doc.id} onMudou={carregar} />

        {/* ── Tabs ── */}
        <div className="card">
          <GlassTabs tabs={ABAS.filter(a => ligada(flags, a.flag))} active={aba} onChange={setAba} />

          {/* ── Aba Arquivos ── */}
          {aba === 'arquivos' && (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th style={{ width: 50 }}>ID</th>
                    <th>Nome do Arquivo</th>
                    <th>Revisão</th>
                    <th>Atividade</th>
                    <th>Observação</th>
                    <th>Responsável</th>
                    <th>Data</th>
                    <th style={{ width: 300 }}></th>
                  </tr>
                </thead>
                <tbody>
                  {!doc.arquivos?.length
                    ? <tr><td colSpan={8}><div className="empty-state" style={{ padding: 28 }}>Nenhum arquivo enviado</div></td></tr>
                    : doc.arquivos.map(a => (
                      <tr key={a.id}>
                        <td><code style={{ fontSize: 12 }}>{a.id}</code></td>
                        <td style={{ fontWeight: 500, maxWidth: 220 }}>
                          <div style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }} title={a.arquivo_nome}>
                            {a.arquivo_nome}
                          </div>
                          {ANTIVIRUS[a.antivirus_status] && (
                            <span className={`badge ${ANTIVIRUS[a.antivirus_status].classe}`}
                              title={ANTIVIRUS[a.antivirus_status].dica}>
                              {ANTIVIRUS[a.antivirus_status].rotulo}
                            </span>
                          )}
                        </td>
                        <td><span className="badge badge-green">Rev {a.revisao_label}</span></td>
                        <td className="text-sm">
                          {a.atividade
                            ? <span className="badge badge-blue" style={{ fontSize: 11 }}>{a.atividade.nome}</span>
                            : <span className="text-muted">—</span>}
                        </td>
                        <td className="text-sm" style={{ maxWidth: 180 }}>
                          {a.observacao
                            ? <span style={{ color: 'rgb(var(--c-ink))' }} title={a.observacao}>
                                {a.observacao.length > 60 ? a.observacao.slice(0, 60) + '…' : a.observacao}
                              </span>
                            : <span className="text-muted">—</span>}
                        </td>
                        <td className="text-sm text-muted">{a.uploaded_by?.username}</td>
                        <td className="text-sm text-muted" style={{ whiteSpace: 'nowrap' }}>
                          {new Date(a.created_at).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' })}
                        </td>
                        <td style={{ whiteSpace: 'nowrap' }}>
                          {ANTIVIRUS[a.antivirus_status]?.retido
                            ? <span className="text-muted text-sm">Retido pelo antivírus</span>
                            : <>
                          <button type="button" onClick={() => setVendo(a)}
                            className="btn btn-secondary btn-sm" aria-label={`Visualizar ${a.arquivo_nome}`}>
                            Ver
                          </button>{' '}
                          <button type="button" onClick={() => baixar(a)}
                            disabled={baixandoId === a.id}
                            className="btn btn-secondary btn-sm">
                            {baixandoId === a.id ? '…' : '↓ Baixar'}
                          </button>
                          {/\.(pdf|png|jpe?g)$/i.test(a.arquivo_nome) && (
                            <>
                              {' '}
                              <button type="button" className="btn btn-secondary btn-sm"
                                title="Baixar carimbado como CÓPIA NÃO CONTROLADA"
                                onClick={() => baixarDe(`/copias/arquivos/${a.id}/nao-controlada`, a.arquivo_nome)
                                  .catch(err => flash('erro', mensagemErro(err, 'Falha ao baixar a cópia')))}>
                                ↓ Não controlada
                              </button>
                            </>
                          )}
                            </>}
                        </td>
                      </tr>
                    ))
                  }
                </tbody>
              </table>
            </div>
          )}

          {/* ── Aba Histórico ── */}
          {/* ── Aba Revisões (FASE 7) ── */}
          {aba === 'revisoes' && (
            <Revisoes documentoId={doc.id} onMudou={carregar} />
          )}

          {/* ── Aba Comentários (FASES 16/17) ── */}
          {aba === 'comentarios' && (
            <Comentarios documentoId={doc.id} revisoes={revisoes} />
          )}

          {aba === 'assinaturas' && <Assinaturas documentoId={doc.id} />}

          {aba === 'copias' && <CopiasControladas documentoId={doc.id} arquivos={doc.arquivos} />}

          {aba === 'historico' && (
            <div>
              {!doc.historico?.length
                ? (
                  <div className="empty-state" style={{ padding: '40px 0' }}>
                    <span className="empty-icon">📭</span>
                    <p>Nenhum histórico ainda</p>
                  </div>
                )
                : (
                  <div className="timeline">
                    {doc.historico.map(h => (
                      <div key={h.id} className="timeline-item">
                        <div className={`timeline-dot ${dotColor(h.acao)}`} />
                        <div className="timeline-content">
                          <div className="flex justify-between items-center gap-2" style={{ flexWrap: 'wrap' }}>
                            <strong style={{ fontSize: 14 }}>
                              {h.atividade_origem
                                ? <>{h.atividade_origem.nome} <span style={{ color: 'var(--muted)' }}>→</span> </>
                                : ''}
                              {h.atividade_destino?.nome}
                            </strong>
                            <span className={`badge ${
                              h.acao === 'aprovado'       ? 'badge-green' :
                              h.acao === 'reprovado'      ? 'badge-red'   :
                              h.acao === 'upload_inicial' ? 'badge-blue'  : 'badge-gray'
                            }`}>
                              {h.acao?.replace('_', ' ')}
                            </span>
                          </div>
                          {h.observacao && (
                            <p className="text-sm" style={{ marginTop: 6, color: 'rgb(var(--c-ink))' }}>
                              {h.observacao}
                            </p>
                          )}
                          <div className="timeline-meta">
                            por <strong>{h.user?.username}</strong> · {new Date(h.created_at).toLocaleString('pt-BR')}
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                )
              }
            </div>
          )}

          {/* ── Aba Formulário (FASES 46–48) ── */}
          {aba === 'formulario' && <FormularioDocumento documentoId={doc.id} podeEditar={isAdmin} />}

          {/* ── Aba Relações e ativos (FASES 50–51) ── */}
          {aba === 'relacoes' && <RelacoesDocumento documentoId={doc.id} projetoId={doc.projeto_id} />}

          {/* ── Aba IA (FASES 74, 76–78) — quem decide a sugestão é o servidor (manage_metadata) ── */}
          {aba === 'ia' && <AssistenteDocumento documentoId={doc.id} podeDecidir />}
        </div>
      </div>

      {/* ── Modal upload nova revisão ── */}
      {modalUpload && (
        <Modal title={`Nova Revisão — Rev ${doc.revisao_label}`} onClose={fecharModal}>
          <p className="text-sm text-muted" style={{ marginBottom: 16 }}>
            Envie um arquivo atualizado para a revisão atual <strong>Rev {doc.revisao_label}</strong>.
          </p>

          <div
            className={`drop-zone${uploadOver ? ' over' : ''}`}
            style={{ marginBottom: 16 }}
            onDragOver={e => { e.preventDefault(); setUploadOver(true) }}
            onDragLeave={() => setUploadOver(false)}
            onDrop={e => { e.preventDefault(); setUploadOver(false); setArquivoNovo(e.dataTransfer.files[0]) }}
            onClick={() => fileRef.current.click()}
          >
            <span className="icon" aria-hidden="true">{arquivoNovo ? '✓' : '+'}</span>
            {arquivoNovo
              ? <p><strong>{arquivoNovo.name}</strong> — {(arquivoNovo.size / 1024).toFixed(0)} KB</p>
              : <p>Arraste ou <strong>clique para selecionar</strong></p>
            }
          </div>
          <input ref={fileRef} type="file" style={{ display: 'none' }}
            onChange={e => setArquivoNovo(e.target.files[0])} />

          <div className="form-group" style={{ marginBottom: 20 }}>
            <label className="form-label">Observação <span className="text-muted" style={{ fontWeight: 400 }}>(opcional)</span></label>
            <textarea
              className="form-control"
              rows={3}
              placeholder="Descreva o que foi alterado nesta revisão..."
              value={obsUpload}
              onChange={e => setObsUpload(e.target.value)}
              style={{ resize: 'vertical' }}
            />
          </div>

          <div className="flex gap-2">
            <button
              className={`btn btn-primary${uploading ? ' btn-loading' : ''}`}
              onClick={enviarNovoArquivo}
              disabled={!arquivoNovo || uploading}
            >
              {!uploading && '⬆ Enviar'}
            </button>
            <button className="btn btn-secondary" onClick={fecharModal} disabled={uploading}>
              Cancelar
            </button>
          </div>
        </Modal>
      )}
      {acaoAberta && (
        <Modal title={`${acaoAberta.rotulo} — ${doc.codigo}`} onClose={() => setAcaoAberta(null)}>
          <p className="text-sm text-muted" style={{ marginTop: 0 }}>
            Etapa atual: {doc.atividade_atual?.nome}. A ação fica no histórico do workflow.
          </p>
          <label className="form-label" htmlFor="obs-acao">
            Observação {acaoAberta.acao === 'reprovado' ? '(diga o que precisa mudar)' : '(opcional)'}
          </label>
          <textarea id="obs-acao" className="form-control" rows={3} value={obsAcao}
            onChange={e => setObsAcao(e.target.value)} />
          <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', marginTop: 14 }}>
            <button type="button" className="btn btn-secondary" onClick={() => setAcaoAberta(null)}>
              Cancelar
            </button>
            <button type="button" disabled={transitando}
              className={`btn ${acaoAberta.acao === 'reprovado' ? 'btn-danger' : 'btn-primary'}`}
              onClick={transitar}>
              {transitando ? 'Enviando…' : `Confirmar: ${acaoAberta.rotulo}`}
            </button>
          </div>
        </Modal>
      )}
      {vendo && (
        <Visualizador arquivo={vendo} onFechar={() => setVendo(null)} onBaixar={baixar} />
      )}
      {excluindo && (
        <Modal title="Excluir documento" onClose={() => setExcluindo(false)}>
          <p className="text-sm">
            O documento vai para a lixeira com arquivos, revisões e histórico, e pode
            ser restaurado. Enquanto estiver lá, ninguém o vê.
          </p>
          <form onSubmit={async e => {
            e.preventDefault()
            try {
              await api.delete(`/documentos/${doc.id}`, { params: { motivo: motivoExclusao } })
              nav('/documentos')
            } catch (err) {
              flash('erro', mensagemErro(err, 'Não foi possível excluir'))
              setExcluindo(false)
            }
          }}>
            <input className="form-control" aria-label="Motivo da exclusão" required minLength={3}
                   placeholder="Motivo" value={motivoExclusao}
                   onChange={e => setMotivoExclusao(e.target.value)} />
            <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
              <button className="btn btn-danger" type="submit">Enviar para a lixeira</button>
              <button className="btn btn-secondary" type="button" onClick={() => setExcluindo(false)}>Cancelar</button>
            </div>
          </form>
        </Modal>
      )}
    </Layout>
  )
}
