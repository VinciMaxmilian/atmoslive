import { describe, expect, it, vi } from 'vitest'
import { ifcParaObjeto } from './ifcMalha'

// O WASM real não roda no jsdom; o teste usa uma API falsa com a mesma forma
// do web-ifc e confere a conversão para three.js.
vi.mock('web-ifc', () => ({ IfcAPI: class {} }))
vi.mock('web-ifc/web-ifc.wasm?url', () => ({ default: '/assets/web-ifc.wasm' }))

function apiFalsa({ modelo = 0, malhas = 1 } = {}) {
  // Um triângulo: 3 vértices intercalados (posição + normal).
  const vertices = new Float32Array([0, 0, 0, 0, 0, 1, 1, 0, 0, 0, 0, 1, 0, 1, 0, 0, 0, 1])
  const geo = {
    GetVertexData: () => 1, GetVertexDataSize: () => vertices.length,
    GetIndexData: () => 2, GetIndexDataSize: () => 3, delete: vi.fn(),
  }
  const identidade = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
  return {
    geo,
    Init: vi.fn(async () => {}),
    OpenModel: vi.fn(() => modelo),
    CloseModel: vi.fn(),
    GetGeometry: vi.fn(() => geo),
    GetVertexArray: vi.fn(() => vertices),
    GetIndexArray: vi.fn(() => new Uint32Array([0, 1, 2])),
    StreamAllMeshes: vi.fn((_m, cb) => {
      for (let i = 0; i < malhas; i++) {
        cb({ geometries: { size: () => 1, get: () => ({
          geometryExpressID: 10 + i, flatTransformation: identidade,
          color: { x: 0.5, y: 0.5, z: 0.5, w: 1 },
        }) } })
      }
    }),
  }
}

describe('ifcParaObjeto', () => {
  it('converte as malhas do web-ifc em geometria three.js', async () => {
    const api = apiFalsa({ malhas: 2 })
    const grupo = await ifcParaObjeto(new ArrayBuffer(8), api)
    expect(api.Init).toHaveBeenCalledWith(expect.any(Function), true)
    expect(api.Init.mock.calls[0][0]()).toBe('/assets/web-ifc.wasm')
    expect(grupo.children).toHaveLength(2)
    const g = grupo.children[0].geometry
    expect(g.getAttribute('position').count).toBe(3)
    expect(g.getAttribute('normal').getZ(0)).toBe(1)
    expect(Array.from(g.getIndex().array)).toEqual([0, 1, 2])
    // Mesma cor, mesmo material.
    expect(grupo.children[0].material).toBe(grupo.children[1].material)
    expect(api.geo.delete).toHaveBeenCalledTimes(2)
    expect(api.CloseModel).toHaveBeenCalledWith(0)
  })

  it('IFC que o web-ifc não abre vira erro', async () => {
    await expect(ifcParaObjeto(new ArrayBuffer(8), apiFalsa({ modelo: -1 })))
      .rejects.toThrow('IFC inválido')
  })

  it('IFC sem geometria vira erro e fecha o modelo', async () => {
    const api = apiFalsa({ malhas: 0 })
    await expect(ifcParaObjeto(new ArrayBuffer(8), api)).rejects.toThrow('não tem geometria')
    expect(api.CloseModel).toHaveBeenCalled()
  })
})
