import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import WorkflowEditor from './WorkflowEditor'
import api from '../api'

vi.mock('../api', async () => {
  const real = await vi.importActual('../api')
  return { ...real, default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } }
})

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { username: 'admin', role: 'admin' }, logout: vi.fn(), isAdmin: true }),
}))

vi.mock('../contexts/PortalContext', () => ({
  usePortal: () => ({ portal: null, externo: false, carregando: false }),
  PortalProvider: ({ children }) => children,
}))

// O canvas do React Flow depende de medidas de layout que o jsdom não tem.
// O stub expõe o que o editor passa a ele — nós, setas e os callbacks — para
// que o teste exercite o editor, não a biblioteca.
vi.mock('@xyflow/react', () => ({
  ReactFlow: ({ nodes, edges, onNodeClick, onEdgeClick, onConnect, onNodeDragStop }) => (
    <div data-testid="flow">
      {nodes.map(n => (
        <button key={n.id} data-nivel={n.data.nivel || ''} onClick={e => onNodeClick(e, n)}>
          nó {n.data.label}
        </button>
      ))}
      {edges.map(e => (
        <button key={e.id} onClick={ev => onEdgeClick(ev, e)}>seta {e.label}</button>
      ))}
      <button onClick={() => onConnect({ source: nodes[1].id, target: nodes[0].id })}>
        conectar
      </button>
      <button onClick={() => onNodeDragStop({}, { ...nodes[0], position: { x: 500, y: 60 } },
                                          [{ ...nodes[0], position: { x: 500, y: 60 } }])}>
        arrastar
      </button>
    </div>
  ),
  Background: () => null,
  Controls: () => null,
  MiniMap: () => null,
  MarkerType: { ArrowClosed: 'arrowclosed' },
  applyNodeChanges: (_c, nodes) => nodes,
}))
vi.mock('@xyflow/react/dist/style.css', () => ({}))

const GRAFO = {
  fluxo: { id: 4, numero: 0, nome: 'Padrão' },
  nos: [
    { id: 1, nome: 'Elaboração', tipo: 'atividade', ordem: 1, pos_x: 0, pos_y: 0,
      modo_responsavel: 'qualquer' },
    { id: 2, nome: 'Triagem', tipo: 'decisao', ordem: 2, pos_x: 240, pos_y: 0,
      modo_responsavel: 'qualquer' },
  ],
  transicoes: [
    { id: 9, atividade_origem_id: 1, atividade_origem_nome: 'Elaboração', acao: 'aprovado',
      atividade_destino_id: 2, atividade_destino_nome: 'Triagem', gera_nova_revisao: false,
      nome: null, prioridade: 100, condicao_json: null, acoes_json: null,
      condicao_descrita: 'sempre' },
  ],
  entradas_externas: [],
  problemas: [
    { nivel: 'erro', codigo: 'automatico_sem_saida_automatica', atividade_id: 2,
      mensagem: "'Triagem' é atravessado pelo motor, mas nenhuma saída usa a ação 'automatico'." },
  ],
}

function respostas(grafo = GRAFO) {
  api.get.mockImplementation(url => {
    if (url === '/workflow/fluxos/4/grafo') return Promise.resolve({ data: grafo })
    if (url === '/permissoes/grupos') return Promise.resolve({ data: [{ id: 5, nome: 'Mecânica' }] })
    return Promise.resolve({ data: [] })
  })
}

function montar() {
  return render(
    <MemoryRouter initialEntries={['/admin/workflow/4/editor']}>
      <Routes>
        <Route path="/admin/workflow/:fluxoId/editor" element={<WorkflowEditor />} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  respostas()
  api.put.mockResolvedValue({ data: {} })
  api.post.mockResolvedValue({ data: {} })
})

describe('WorkflowEditor', () => {
  it('desenha nós e setas vindos do servidor', async () => {
    montar()
    expect(await screen.findByText('nó Elaboração')).toBeInTheDocument()
    expect(screen.getByText('seta aprovado')).toBeInTheDocument()
  })

  it('mostra o diagnóstico do servidor e marca o nó com erro', async () => {
    montar()
    const diag = await screen.findByLabelText('Diagnóstico')
    expect(within(diag).getByText(/1 erro/)).toBeInTheDocument()
    expect(screen.getByText('nó Triagem')).toHaveAttribute('data-nivel', 'erro')
  })

  it('clicar no problema seleciona o nó', async () => {
    montar()
    await userEvent.click(await screen.findByTitle('Selecionar Triagem'))
    const painel = screen.getByLabelText('Configurar nó')
    expect(within(painel).getByDisplayValue('Triagem')).toBeInTheDocument()
  })

  it('arrastar grava o layout de todos os nós', async () => {
    montar()
    await userEvent.click(await screen.findByText('arrastar'))
    await waitFor(() => expect(api.put).toHaveBeenCalledWith('/workflow/fluxos/4/layout', {
      posicoes: [{ id: 1, x: 500, y: 60 }, { id: 2, x: 240, y: 0 }],
    }))
  })

  it('conectar a partir de nó automático sugere a ação automatico', async () => {
    montar()
    await userEvent.click(await screen.findByText('conectar'))
    const modal = screen.getByLabelText('Nova transição')
    expect(within(modal).getByDisplayValue('automatico')).toBeInTheDocument()

    await userEvent.click(within(modal).getByRole('button', { name: 'Criar transição' }))
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/workflow/transicoes', {
      atividade_origem_id: 2, atividade_destino_id: 1, acao: 'automatico',
      prioridade: 100, gera_nova_revisao: false,
    }))
  })

  it('configura o responsável do nó por grupo', async () => {
    montar()
    await userEvent.click(await screen.findByText('nó Elaboração'))
    const painel = screen.getByLabelText('Configurar nó')
    await userEvent.selectOptions(within(painel).getByLabelText('Responsável'), 'grupo')
    await userEvent.selectOptions(within(painel).getByLabelText('Quem'), '5')
    await userEvent.click(within(painel).getByRole('button', { name: 'Salvar nó' }))

    await waitFor(() => expect(api.put).toHaveBeenCalledWith('/workflow/atividades/1',
      expect.objectContaining({ modo_responsavel: 'grupo', grupo_id: 5, responsavel_id: null })))
  })

  it('edita a seta no lugar, com condição', async () => {
    montar()
    await userEvent.click(await screen.findByText('seta aprovado'))
    const painel = screen.getByLabelText('Configurar transição')
    const condicao = within(painel).getByLabelText(/Condição/)
    await userEvent.click(condicao)
    await userEvent.paste('{"campo":"disciplina","op":"==","valor":"MEC"}')
    await userEvent.click(within(painel).getByRole('button', { name: 'Salvar transição' }))

    await waitFor(() => expect(api.put).toHaveBeenCalledWith('/workflow/transicoes/9',
      expect.objectContaining({
        condicao_json: { campo: 'disciplina', op: '==', valor: 'MEC' },
      })))
  })

  it('condição com JSON inválido não vai ao servidor', async () => {
    montar()
    await userEvent.click(await screen.findByText('seta aprovado'))
    const painel = screen.getByLabelText('Configurar transição')
    await userEvent.click(within(painel).getByLabelText(/Condição/))
    await userEvent.paste('{quebrado')
    await userEvent.click(within(painel).getByRole('button', { name: 'Salvar transição' }))

    expect(await screen.findByText(/Condição inválida/)).toBeInTheDocument()
    expect(api.put).not.toHaveBeenCalled()
  })

  it('excluir nó pede confirmação', async () => {
    api.delete.mockResolvedValue({ data: { ok: true } })
    montar()
    await userEvent.click(await screen.findByText('nó Elaboração'))
    await userEvent.click(screen.getByRole('button', { name: 'Excluir nó' }))
    expect(api.delete).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Excluir' }))
    await waitFor(() => expect(api.delete).toHaveBeenCalledWith('/workflow/atividades/1'))
  })

  it('adiciona nó à direita do último', async () => {
    montar()
    await screen.findByText('nó Elaboração')
    await userEvent.selectOptions(screen.getByLabelText('Tipo do novo nó'), 'fim')
    await userEvent.type(screen.getByLabelText('Nome do novo nó'), 'Aprovado')
    await userEvent.click(screen.getByRole('button', { name: '+ Nó' }))

    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/workflow/atividades', {
      nome: 'Aprovado', tipo: 'fim', fluxo_id: 4, ordem: 3, pos_x: 480, pos_y: 0,
    }))
  })
})
