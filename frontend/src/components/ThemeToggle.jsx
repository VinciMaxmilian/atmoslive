import { useTheme } from '../theme'

/** Sol/lua de 36 px. Traço fino, segue a cor do texto. */
export default function ThemeToggle() {
  const { tema, alternar } = useTheme()
  const escuro = tema === 'dark'
  const rotulo = escuro ? 'Usar tema claro' : 'Usar tema escuro'
  return (
    <button type="button" className="icone-btn" onClick={alternar} aria-label={rotulo} title={rotulo}>
      {escuro ? (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.25" aria-hidden="true">
          <circle cx="12" cy="12" r="4" />
          <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
        </svg>
      ) : (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.25" aria-hidden="true">
          <path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z" />
        </svg>
      )}
    </button>
  )
}
