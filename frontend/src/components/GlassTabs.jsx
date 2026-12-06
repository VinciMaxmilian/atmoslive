/**
 * Abas: rótulo mono caixa-alta com filete inferior na ativa.
 *
 * O nome ficou por compatibilidade (as telas importam GlassTabs); o efeito de
 * vidro e a pílula deslizante saíram com o sistema visual monocromático. O
 * campo `icon` das abas é ignorado de propósito — emoji colorido é decoração,
 * e a hierarquia vem da tipografia.
 */
export default function GlassTabs({ tabs, active, onChange }) {
  return (
    <div className="glass-tabs">
      {tabs.map(t => (
        <button
          key={t.key}
          type="button"
          className={`glass-tab-btn${active === t.key ? ' tab-active' : ''}`}
          aria-current={active === t.key ? 'true' : undefined}
          onClick={() => onChange(t.key)}
        >
          {t.label}
        </button>
      ))}
    </div>
  )
}
