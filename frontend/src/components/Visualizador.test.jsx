import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Visualizador from './Visualizador'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn() } }
})

// O WebGL não existe no jsdom; o teste confere que o visualizador 3D é
// acionado com os bytes e a extensão certos.
vi.mock('./Modelo3D', () => ({
  default: ({ buffer, extensao }) => (
    <div>modelo {extensao} com {buffer.byteLength} bytes</div>
  ),
}))

function responder(info, blob = new Blob(['%PDF'])) {
  api.get.mockImplementation((url) => {
    if (url.endsWith('/conteudo')) return Promise.resolve({ data: blob })
    return Promise.resolve({ data: { arquivo_id: 7, provedor: 'x', pode_baixar: true, ...info } })
  })
}

const ARQ = { id: 7, arquivo_nome: 'memorial.pdf' }

beforeEach(() => {
  vi.clearAllMocks()
  global.URL.createObjectURL = vi.fn(() => 'blob:previa')
  global.URL.revokeObjectURL = vi.fn()
})

describe('Visualizador', () => {
  it('PDF abre num iframe a partir de blob local', async () => {
    responder({ modo: 'pdf', disponivel: true, mime: 'application/pdf' })
    render(<Visualizador arquivo={ARQ} onFechar={vi.fn()} onBaixar={vi.fn()} />)
    const frame = await screen.findByTitle('Prévia do PDF')
    expect(frame).toHaveAttribute('src', 'blob:previa')
    expect(api.get).toHaveBeenCalledWith('/visualizador/arquivos/7/conteudo', { responseType: 'blob' })
  })

  it('CAD 2D vira imagem com zoom', async () => {
    responder({ modo: 'cad2d', disponivel: true, mime: 'image/svg+xml' })
    render(<Visualizador arquivo={{ id: 7, arquivo_nome: 'planta.dxf' }} onFechar={vi.fn()} onBaixar={vi.fn()} />)
    const img = await screen.findByAltText('Prévia de planta.dxf')
    expect(img.style.width).toBe('100%')
    await userEvent.click(screen.getByLabelText('Ampliar'))
    expect(img.style.width).toBe('150%')
  })

  it('texto aparece com o aviso do servidor', async () => {
    responder({ modo: 'texto', disponivel: true, mime: 'text/plain', aviso: 'Prévia do texto, sem formatação' },
      new Blob(['Torque 40 Nm']))
    render(<Visualizador arquivo={{ id: 7, arquivo_nome: 'p.docx' }} onFechar={vi.fn()} onBaixar={vi.fn()} />)
    expect(await screen.findByText('Torque 40 Nm')).toBeInTheDocument()
    expect(screen.getByRole('note')).toHaveTextContent('sem formatação')
  })

  it('formato indisponível explica e não busca o conteúdo', async () => {
    responder({ modo: 'cad2d', disponivel: false, motivo: 'Prévia de DWG exige um conversor' })
    render(<Visualizador arquivo={{ id: 7, arquivo_nome: 'p.dwg' }} onFechar={vi.fn()} onBaixar={vi.fn()} />)
    expect(await screen.findByRole('status')).toHaveTextContent('conversor')
    expect(api.get).toHaveBeenCalledTimes(1)
  })

  it('modelo 3D vai para o visualizador WebGL', async () => {
    responder({ modo: 'modelo3d', disponivel: true, mime: 'model/stl' }, new Blob(['solid t']))
    render(<Visualizador arquivo={{ id: 7, arquivo_nome: 'peca.STL' }} onFechar={vi.fn()} onBaixar={vi.fn()} />)
    expect(await screen.findByText('modelo stl com 7 bytes')).toBeInTheDocument()
  })

  it('STEP convertido no servidor usa o formato do tipo entregue', async () => {
    responder({ modo: 'modelo3d', disponivel: true, mime: 'model/stl' }, new Blob(['solid t']))
    render(<Visualizador arquivo={{ id: 7, arquivo_nome: 'peca.step' }} onFechar={vi.fn()} onBaixar={vi.fn()} />)
    expect(await screen.findByText('modelo stl com 7 bytes')).toBeInTheDocument()
  })

  it('IFC vai para o visualizador WebGL como ifc', async () => {
    responder({ modo: 'modelo3d', disponivel: true, mime: 'application/x-step' },
      new Blob(['ISO-10303-21;']))
    render(<Visualizador arquivo={{ id: 7, arquivo_nome: 'predio.IFC' }} onFechar={vi.fn()} onBaixar={vi.fn()} />)
    expect(await screen.findByText('modelo ifc com 13 bytes')).toBeInTheDocument()
  })

  it('sem permissão de download não oferece o botão', async () => {
    responder({ modo: 'pdf', disponivel: true, mime: 'application/pdf', pode_baixar: false })
    render(<Visualizador arquivo={ARQ} onFechar={vi.fn()} onBaixar={vi.fn()} />)
    await screen.findByTitle('Prévia do PDF')
    expect(screen.queryByRole('button', { name: '↓ Baixar' })).not.toBeInTheDocument()
  })

  it('baixar delega ao chamador', async () => {
    const onBaixar = vi.fn()
    responder({ modo: 'pdf', disponivel: true, mime: 'application/pdf' })
    render(<Visualizador arquivo={ARQ} onFechar={vi.fn()} onBaixar={onBaixar} />)
    await userEvent.click(await screen.findByRole('button', { name: '↓ Baixar' }))
    expect(onBaixar).toHaveBeenCalledWith(ARQ)
  })

  it('mostra o erro do servidor', async () => {
    api.get.mockRejectedValue({ response: { data: { detail: 'Não foi possível gerar a prévia' } } })
    render(<Visualizador arquivo={ARQ} onFechar={vi.fn()} onBaixar={vi.fn()} />)
    await waitFor(() => expect(screen.getByText('Não foi possível gerar a prévia')).toBeInTheDocument())
  })
})
