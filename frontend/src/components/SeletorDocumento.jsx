import { useEffect, useState } from 'react'
import api from '../api'

/**
 * Busca de documento por nome, para os formulários da engenharia (relação,
 * item de pacote, requisito de handover). A listagem do servidor já aplica a
 * ACL: só aparece o que o usuário lê.
 */
export default function SeletorDocumento({ valor, onChange, projetoId, excluir = [],
                                           rotulo = 'Documento' }) {
  const [termo, setTermo] = useState('')
  const [opcoes, setOpcoes] = useState([])

  useEffect(() => {
    let vivo = true
    const t = termo.trim()
    if (t.length < 2 && !projetoId) { setOpcoes([]); return undefined }
    const params = { limit: 50 }
    if (t) params.nome = t
    if (projetoId) params.projeto_id = projetoId
    const espera = setTimeout(() => {
      api.get('/documentos', { params })
        .then(r => { if (vivo) setOpcoes(r.data.itens || []) })
        .catch(() => { if (vivo) setOpcoes([]) })
    }, 250)
    return () => { vivo = false; clearTimeout(espera) }
  }, [termo, projetoId])

  const visiveis = opcoes.filter(d => !excluir.includes(d.id))

  return (
    <span style={{ display: 'inline-flex', gap: 6, flexWrap: 'wrap' }}>
      <input className="input" placeholder="Buscar por nome…" aria-label={`Buscar ${rotulo.toLowerCase()}`}
             value={termo} onChange={e => setTermo(e.target.value)} style={{ minWidth: 180 }} />
      <select className="input" aria-label={rotulo} value={valor || ''}
              onChange={e => onChange(e.target.value ? Number(e.target.value) : null)}>
        <option value="">{rotulo}…</option>
        {visiveis.map(d => <option key={d.id} value={d.id}>{d.codigo} — {d.nome}</option>)}
      </select>
    </span>
  )
}
