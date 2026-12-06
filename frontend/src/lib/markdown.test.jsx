import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import Markdown from './markdown'

describe('Markdown da IA', () => {
  it('negrito, listas, citação de fonte e quebra de linha', () => {
    const { container } = render(<Markdown texto={
      '**Finalidade:** bomba P-101 [F1].\nLinha seguinte\n\n- item *um*\n- item `dois`\n\n1. primeiro\n2. segundo'
    } />)
    expect(container.querySelector('strong')).toHaveTextContent('Finalidade:')
    expect(screen.getByText('F1')).toHaveClass('md-cita')
    expect(container.querySelector('p br')).not.toBeNull()
    expect(container.querySelectorAll('ul li')).toHaveLength(2)
    expect(container.querySelector('em')).toHaveTextContent('um')
    expect(container.querySelector('li code')).toHaveTextContent('dois')
    expect(container.querySelectorAll('ol li')).toHaveLength(2)
  })

  it('não interpreta HTML do modelo e só aceita link http(s)', () => {
    const { container } = render(<Markdown texto={
      '<img src=x onerror="alert(1)"> [ok](https://exemplo.com) [ruim](javascript:alert(1))'
    } />)
    expect(container.querySelector('img')).toBeNull()
    expect(container.textContent).toContain('<img src=x')
    const links = container.querySelectorAll('a')
    expect(links).toHaveLength(1)
    expect(links[0]).toHaveAttribute('href', 'https://exemplo.com')
  })

  it('títulos e bloco de código', () => {
    const { container } = render(<Markdown texto={'## Requisitos\n```\nx = 1\n```'} />)
    expect(container.querySelector('h4')).toHaveTextContent('Requisitos')
    expect(container.querySelector('pre code')).toHaveTextContent('x = 1')
  })
})
