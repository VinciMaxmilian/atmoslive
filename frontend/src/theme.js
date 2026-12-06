import { useCallback, useEffect, useState } from 'react'

/**
 * Tema claro (padrão) ou escuro.
 *
 * O tema mora em `<html data-theme>`; o CSS só troca variáveis. A preferência
 * fica no navegador — conveniência por pessoa, não dado do sistema. O script
 * inline do index.html aplica o tema ANTES da primeira pintura (sem flash);
 * este hook só mantém atributo e armazenamento em sincronia.
 *
 * Todo acesso ao localStorage é protegido: em modo privativo ele pode lançar.
 */
export const CHAVE_TEMA = 'indoc.theme'
export const TEMA_PADRAO = 'light'

function lerTema() {
  try {
    const salvo = window.localStorage.getItem(CHAVE_TEMA)
    if (salvo === 'light' || salvo === 'dark') return salvo
  } catch {
    /* sem storage: fica o padrão */
  }
  return TEMA_PADRAO
}

export function aplicarTema(tema) {
  const raiz = document.documentElement
  raiz.dataset.theme = tema
  raiz.classList.toggle('dark', tema === 'dark')
}

export function useTheme() {
  const [tema, setTema] = useState(() => document.documentElement.dataset.theme || lerTema())

  useEffect(() => {
    aplicarTema(tema)
    try {
      window.localStorage.setItem(CHAVE_TEMA, tema)
    } catch {
      /* ignora: o tema vale para esta sessão */
    }
  }, [tema])

  // Vários componentes usam o hook (o botão, o editor de workflow...): todos
  // observam o atributo do <html>, então trocar num lugar atualiza os outros.
  useEffect(() => {
    const raiz = document.documentElement
    const obs = new MutationObserver(() => {
      const atual = raiz.dataset.theme
      if (atual === 'light' || atual === 'dark') setTema(atual)
    })
    obs.observe(raiz, { attributes: true, attributeFilter: ['data-theme'] })
    return () => obs.disconnect()
  }, [])

  const alternar = useCallback(() => setTema(t => (t === 'dark' ? 'light' : 'dark')), [])
  return { tema, alternar }
}
