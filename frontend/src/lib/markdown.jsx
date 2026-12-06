/**
 * Markdown mínimo para as respostas da IA — sem dependência e sem
 * `dangerouslySetInnerHTML`.
 *
 * O texto vem de um modelo, que leu documentos de terceiros: tratar como
 * HTML abriria XSS. Aqui cada trecho vira elemento React (texto escapado
 * pelo próprio React) e só existem os formatos que um modelo de fato usa:
 * títulos, negrito, itálico, código, listas, citação, link http(s) e as
 * marcas de fonte ([F1], [D2], [M3]) como etiquetas.
 */

const CITACAO = /^\[([FDGM]\d+)\]/
const LINK = /^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/

/** Formatação dentro de uma linha. */
export function inline(texto, chave = 'i') {
  const saida = []
  let resto = texto
  let buffer = ''
  let n = 0
  const empurrar = () => { if (buffer) { saida.push(buffer); buffer = '' } }

  while (resto.length) {
    let m
    if ((m = resto.match(/^`([^`]+)`/))) {
      empurrar(); saida.push(<code key={`${chave}${n++}`}>{m[1]}</code>)
    } else if ((m = resto.match(/^\*\*([^*]+)\*\*/)) || (m = resto.match(/^__([^_]+)__/))) {
      empurrar(); saida.push(<strong key={`${chave}${n++}`}>{inline(m[1], `${chave}${n}b`)}</strong>)
    } else if ((m = resto.match(/^\*([^*\s][^*]*)\*/)) || (m = resto.match(/^_([^_\s][^_]*)_(?![A-Za-z0-9])/))) {
      empurrar(); saida.push(<em key={`${chave}${n++}`}>{inline(m[1], `${chave}${n}e`)}</em>)
    } else if ((m = resto.match(CITACAO))) {
      empurrar(); saida.push(<span key={`${chave}${n++}`} className="md-cita">{m[1]}</span>)
    } else if ((m = resto.match(LINK))) {
      empurrar()
      saida.push(<a key={`${chave}${n++}`} href={m[2]} target="_blank" rel="noopener noreferrer">{m[1]}</a>)
    } else {
      buffer += resto[0]
      resto = resto.slice(1)
      continue
    }
    resto = resto.slice(m[0].length)
  }
  empurrar()
  return saida
}

/** Texto em blocos: títulos, listas, código, citação e parágrafos. */
export function Markdown({ texto }) {
  const linhas = (texto || '').replace(/\r\n/g, '\n').split('\n')
  const blocos = []
  let i = 0
  let k = 0

  while (i < linhas.length) {
    const linha = linhas[i]
    if (!linha.trim()) { i++; continue }

    if (linha.trim().startsWith('```')) {
      const corpo = []
      i++
      while (i < linhas.length && !linhas[i].trim().startsWith('```')) corpo.push(linhas[i++])
      i++
      blocos.push(<pre key={k++} className="md-pre"><code>{corpo.join('\n')}</code></pre>)
      continue
    }

    let m = linha.match(/^(#{1,4})\s+(.*)$/)
    if (m) {
      const nivel = Math.min(m[1].length + 2, 6)   // # vira h3: dentro da resposta, não do documento
      const Tag = `h${nivel}`
      blocos.push(<Tag key={k++} className="md-titulo">{inline(m[2], `h${k}`)}</Tag>)
      i++
      continue
    }

    if (/^\s*([-*•])\s+/.test(linha)) {
      const itens = []
      while (i < linhas.length && /^\s*([-*•])\s+/.test(linhas[i])) {
        itens.push(linhas[i].replace(/^\s*([-*•])\s+/, '')); i++
      }
      blocos.push(<ul key={k++}>{itens.map((t, j) => <li key={j}>{inline(t, `u${k}-${j}`)}</li>)}</ul>)
      continue
    }

    if (/^\s*\d+[.)]\s+/.test(linha)) {
      const itens = []
      while (i < linhas.length && /^\s*\d+[.)]\s+/.test(linhas[i])) {
        itens.push(linhas[i].replace(/^\s*\d+[.)]\s+/, '')); i++
      }
      blocos.push(<ol key={k++}>{itens.map((t, j) => <li key={j}>{inline(t, `o${k}-${j}`)}</li>)}</ol>)
      continue
    }

    if (linha.startsWith('>')) {
      const corpo = []
      while (i < linhas.length && linhas[i].startsWith('>')) corpo.push(linhas[i++].replace(/^>\s?/, ''))
      blocos.push(<blockquote key={k++}>{inline(corpo.join(' '), `q${k}`)}</blockquote>)
      continue
    }

    // Parágrafo: linhas seguidas até uma em branco ou um bloco novo; a quebra
    // simples vira <br/> (o modelo costuma pôr um item por linha).
    const corpo = []
    while (i < linhas.length && linhas[i].trim() &&
           !/^(#{1,4}\s|```|>|\s*[-*•]\s+|\s*\d+[.)]\s+)/.test(linhas[i])) {
      corpo.push(linhas[i++])
    }
    blocos.push(
      <p key={k++}>
        {corpo.flatMap((t, j) => (j ? [<br key={`br${j}`} />, ...inline(t, `p${k}-${j}`)] : inline(t, `p${k}-${j}`)))}
      </p>,
    )
  }
  return <div className="md">{blocos}</div>
}

export default Markdown
