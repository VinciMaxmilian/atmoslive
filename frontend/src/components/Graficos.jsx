/**
 * Gráficos em SVG, sem biblioteca.
 *
 * O bundle já passa de 700 kB e avisa sobre isso; uma biblioteca de gráficos
 * somaria centenas de kB para desenhar barras e duas linhas. Além disso, o
 * valor de cada série fica no DOM como texto — o gráfico é legível por leitor
 * de tela e verificável em teste, o que um <canvas> não dá.
 */

// Monocromático: séries se distinguem pelo TRAÇO (contínuo, tracejado,
// pontilhado) e pela opacidade, não pela cor. Continua legível impresso em
// preto e branco e para quem não distingue cores.
const TRACOS = [
  { opacidade: 1, tracejado: undefined },
  { opacidade: 0.75, tracejado: '6 4' },
  { opacidade: 1, tracejado: '1.5 3' },
  { opacidade: 0.45, tracejado: undefined },
  { opacidade: 0.6, tracejado: '10 3 2 3' },
]
const tinta = (opacidade = 1) => `rgb(var(--c-ink) / ${opacidade})`
const traco = i => TRACOS[i % TRACOS.length]

function formatar(valor) {
  if (valor === null || valor === undefined) return '—'
  return Number.isInteger(valor) ? String(valor) : valor.toFixed(1).replace('.', ',')
}

/** Barras horizontais: o rótulo de categoria cabe sem girar o texto. */
export function BarrasHorizontais({ serie }) {
  const valores = serie.conjuntos[0]?.valores || []
  const maximo = Math.max(1, ...valores)

  if (valores.length === 0) {
    return (
      <div className="card">
        <strong>{serie.nome}</strong>
        <p className="muted">Sem dados para os filtros aplicados.</p>
      </div>
    )
  }

  return (
    <div className="card" style={{ minWidth: 300, flex: '1 1 340px' }}>
      <strong>{serie.nome}</strong>
      {serie.detalhe && (
        <div className="muted" style={{ fontSize: 12 }}>{serie.detalhe}</div>
      )}
      <ul style={{ listStyle: 'none', padding: 0, margin: '10px 0 0' }}>
        {serie.rotulos.map((rotulo, i) => (
          <li key={rotulo} style={{ display: 'flex', alignItems: 'center', gap: 8, margin: '4px 0' }}>
            <span style={{ flex: '0 0 40%', fontSize: 13 }} title={rotulo}>
              {rotulo}
            </span>
            <span
              aria-hidden="true"
              style={{
                display: 'inline-block', height: 10,
                width: `${(valores[i] / maximo) * 100}%`,
                minWidth: valores[i] > 0 ? 2 : 0,
                background: tinta(0.82),
              }}
            />
            <strong style={{ fontSize: 13 }}>{formatar(valores[i])}</strong>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** Curva de linhas — usada pelo planejado × realizado. */
export function Curva({ serie, altura = 220 }) {
  const conjuntos = serie.conjuntos || []
  const todos = conjuntos.flatMap(c => c.valores)

  if (serie.rotulos.length === 0 || todos.length === 0) {
    return (
      <div className="card">
        <strong>{serie.nome}</strong>
        <p className="muted">Sem dados para os filtros aplicados.</p>
      </div>
    )
  }

  const maximo = Math.max(1, ...todos)
  const largura = 640
  const margem = { top: 12, right: 12, bottom: 28, left: 40 }
  const larguraUtil = largura - margem.left - margem.right
  const alturaUtil = altura - margem.top - margem.bottom
  // Divisor mínimo 1: com um único ponto, dividir por zero mandaria a linha
  // para NaN e o gráfico sumiria sem erro nenhum.
  const passo = larguraUtil / Math.max(1, serie.rotulos.length - 1)

  const caminho = valores => valores.map((v, i) => {
    const x = margem.left + i * passo
    const y = margem.top + alturaUtil - (v / maximo) * alturaUtil
    return `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`
  }).join(' ')

  return (
    <div className="card" style={{ flex: '1 1 100%' }}>
      <strong>{serie.nome}</strong>
      {serie.detalhe && (
        <div className="muted" style={{ fontSize: 12 }}>{serie.detalhe}</div>
      )}

      <svg
        viewBox={`0 0 ${largura} ${altura}`} width="100%" height={altura}
        role="img" aria-label={serie.nome} style={{ marginTop: 8 }}
      >
        <line
          x1={margem.left} y1={margem.top + alturaUtil}
          x2={largura - margem.right} y2={margem.top + alturaUtil}
          style={{ stroke: tinta(0.2) }}
        />
        {conjuntos.map((c, i) => (
          <path
            key={c.nome} d={caminho(c.valores)} fill="none" strokeWidth="1.5"
            strokeDasharray={traco(i).tracejado}
            style={{ stroke: tinta(traco(i).opacidade) }}
          />
        ))}
        {serie.rotulos.map((rotulo, i) => (
          // Um rótulo a cada passo caberia mal com 24 meses; mostra-se o
          // primeiro, o último e um a cada três.
          (i === 0 || i === serie.rotulos.length - 1 || i % 3 === 0) && (
            <text
              key={rotulo} x={margem.left + i * passo} y={altura - 8}
              fontSize="10" textAnchor="middle"
              style={{ fill: 'rgb(var(--c-muted))', fontFamily: 'var(--font-mono)' }}
            >
              {rotulo}
            </text>
          )
        ))}
      </svg>

      {/* Os números ficam no DOM: o gráfico é conferível e acessível. */}
      <table className="table" style={{ fontSize: 12, marginTop: 4 }}>
        <thead>
          <tr>
            <th>Série</th>
            <th>Início</th>
            <th>Fim</th>
          </tr>
        </thead>
        <tbody>
          {conjuntos.map((c, i) => (
            <tr key={c.nome}>
              <td>
                <svg width="22" height="8" aria-hidden="true" style={{ marginRight: 8, verticalAlign: 'middle' }}>
                  <line x1="0" y1="4" x2="22" y2="4" strokeWidth="1.5"
                        strokeDasharray={traco(i).tracejado}
                        style={{ stroke: tinta(traco(i).opacidade) }} />
                </svg>
                {c.nome}
              </td>
              <td>{formatar(c.valores[0])}</td>
              <td>{formatar(c.valores[c.valores.length - 1])}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** Um número grande com a unidade e a amostra. */
export function CartaoIndicador({ indicador }) {
  const { nome, valor, unidade, amostra, detalhe } = indicador
  return (
    <div className="card" style={{ minWidth: 165, flex: '1 1 165px' }}>
      <div className="kicker">{nome}</div>
      <div style={{ fontFamily: 'var(--font-display)', fontSize: 30, fontWeight: 600, letterSpacing: '-0.02em', margin: '6px 0 2px' }}>
        {/* Indicador sem amostra vale null, e "—" é a leitura honesta disso.
            Mostrar 0 afirmaria algo que não foi medido. */}
        {valor === null || valor === undefined ? '—' : formatar(valor)}
        {valor !== null && valor !== undefined && unidade && (
          <span style={{ fontSize: 15, marginLeft: 3 }}>{unidade}</span>
        )}
      </div>
      {amostra !== null && amostra !== undefined && (
        <div className="muted" style={{ fontSize: 11 }}>amostra: {amostra}</div>
      )}
      {detalhe && (
        <div className="muted" style={{ fontSize: 11, marginTop: 4 }}>{detalhe}</div>
      )}
    </div>
  )
}
