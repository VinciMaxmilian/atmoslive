import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'

/**
 * Caixa de busca do header. Atmos: vai para a busca única (/busca-unica), que
 * junta pessoas, documentos e conversas; dali há o atalho para a busca no
 * conteúdo do acervo (/busca). Quem consulta e aplica permissões é o servidor.
 */
export default function BuscaGlobal() {
  const [params] = useSearchParams()
  const [termo, setTermo] = useState(params.get('q') || '')
  const navigate = useNavigate()

  useEffect(() => { setTermo(params.get('q') || '') }, [params])

  function buscar(e) {
    e.preventDefault()
    const q = termo.trim()
    if (q) navigate(`/busca-unica?q=${encodeURIComponent(q)}`)
  }

  return (
    <form role="search" onSubmit={buscar} className="busca-global">
      <input
        className="input" type="search" aria-label="Busca global" value={termo}
        placeholder="Buscar…" title="Buscar pessoa, documento ou conversa"
        onChange={e => setTermo(e.target.value)} style={{ flex: 1 }}
      />
      <button className="btn btn-secondary btn-sm" type="submit">Buscar</button>
    </form>
  )
}
