import { useState } from 'react'
import { formatarDataHora } from './ui'

/** Link de senha vindo da API: relativo (sem APP_URL no servidor) vira absoluto. */
export function urlCompleta(link) {
  if (!link) return ''
  return /^https?:\/\//.test(link) ? link : `${window.location.origin}${link}`
}

async function copiar(texto) {
  try { await navigator.clipboard.writeText(texto); return true } catch { return false }
}

/**
 * Mostra um convite ou link de redefinição recém-gerado: se saiu por e-mail,
 * diz para quem; senão, entrega o link para o admin repassar (WhatsApp, em
 * mãos…). O link só aparece agora — o servidor guarda apenas o hash.
 */
export default function LinkSenha({ link, enviado, email, expiraEm, tipo = 'convite' }) {
  const [copiado, setCopiado] = useState(false)
  const url = urlCompleta(link)
  const oque = tipo === 'convite' ? 'criar a senha e entrar pela primeira vez' : 'definir uma nova senha'
  return (
    <div className="link-senha">
      {enviado
        ? <p>Enviamos o link por e-mail{email ? <> para <strong>{email}</strong></> : null}. A pessoa usa o link para {oque}.</p>
        : <p>Entregue este link à pessoa (WhatsApp, e-mail ou em mãos). Ela usa o link para {oque}.</p>}
      <div className="link-senha-linha">
        <input className="input" readOnly value={url} aria-label="Link de senha" onFocus={e => e.target.select()} />
        <button type="button" className="btn btn-secondary btn-sm"
                onClick={async () => setCopiado(await copiar(url))}>{copiado ? 'Copiado' : 'Copiar link'}</button>
      </div>
      <p className="muted text-sm">
        Uso único{expiraEm ? <>, vale até {formatarDataHora(expiraEm)}</> : null}. Por segurança ele não aparece de novo:
        se perder, gere outro.
      </p>
    </div>
  )
}

export { copiar }
