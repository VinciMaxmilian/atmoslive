import * as THREE from 'three'
import { IfcAPI } from 'web-ifc'
// O Vite copia o WASM para o build e devolve a URL; nada vem de CDN.
import wasmUrl from 'web-ifc/web-ifc.wasm?url'

/**
 * IFC → objeto three.js, no navegador (FASE 34, ADR 0010).
 *
 * O web-ifc (MPL-2.0) calcula a geometria do IFC — extrusões, booleanas,
 * B-rep — em WASM e entrega malhas já trianguladas, cada uma com a cor do
 * estilo IFC e a matriz de posicionamento. Este módulo só as converte para
 * `BufferGeometry`. Fica num chunk próprio: só quem abre um IFC o baixa.
 *
 * Modo de thread única de propósito: o multithread exige SharedArrayBuffer,
 * que por sua vez exige cabeçalhos COOP/COEP no site inteiro.
 */
export async function ifcParaObjeto(buffer, api = new IfcAPI()) {
  await api.Init(() => wasmUrl, true)
  // Coordenadas de projeto (UTM, centenas de km) desenhadas em float32
  // tremem; trazer o modelo para a origem resolve.
  const modelo = api.OpenModel(new Uint8Array(buffer), { COORDINATE_TO_ORIGIN: true })
  if (modelo < 0) throw new Error('Arquivo IFC inválido')

  const grupo = new THREE.Group()
  const materiais = new Map()
  function material({ x, y, z, w }) {
    const chave = `${x.toFixed(3)}|${y.toFixed(3)}|${z.toFixed(3)}|${w.toFixed(3)}`
    if (!materiais.has(chave)) {
      materiais.set(chave, new THREE.MeshStandardMaterial({
        color: new THREE.Color(x, y, z), transparent: w < 1, opacity: w,
        side: THREE.DoubleSide, metalness: 0.1, roughness: 0.7,
      }))
    }
    return materiais.get(chave)
  }

  try {
    api.StreamAllMeshes(modelo, malha => {
      const total = malha.geometries.size()
      for (let i = 0; i < total; i++) {
        const colocada = malha.geometries.get(i)
        const geo = api.GetGeometry(modelo, colocada.geometryExpressID)
        try {
          // Vértices intercalados: x y z nx ny nz.
          const v = api.GetVertexArray(geo.GetVertexData(), geo.GetVertexDataSize())
          const indices = api.GetIndexArray(geo.GetIndexData(), geo.GetIndexDataSize())
          if (!v.length || !indices.length) continue
          const posicoes = new Float32Array(v.length / 2)
          const normais = new Float32Array(v.length / 2)
          for (let j = 0, k = 0; j < v.length; j += 6, k += 3) {
            posicoes[k] = v[j]; posicoes[k + 1] = v[j + 1]; posicoes[k + 2] = v[j + 2]
            normais[k] = v[j + 3]; normais[k + 1] = v[j + 4]; normais[k + 2] = v[j + 5]
          }
          const g = new THREE.BufferGeometry()
          g.setAttribute('position', new THREE.BufferAttribute(posicoes, 3))
          g.setAttribute('normal', new THREE.BufferAttribute(normais, 3))
          // Cópia: o array do WASM aponta para memória que será reaproveitada.
          g.setIndex(new THREE.BufferAttribute(new Uint32Array(indices), 1))
          g.applyMatrix4(new THREE.Matrix4().fromArray(colocada.flatTransformation))
          grupo.add(new THREE.Mesh(g, material(colocada.color)))
        } finally {
          geo.delete?.()
        }
      }
    })
  } finally {
    api.CloseModel(modelo)
  }
  if (!grupo.children.length) throw new Error('O IFC não tem geometria para mostrar')
  // Sem rotação: a matriz do web-ifc já converte o Z-para-cima do IFC no
  // Y-para-cima do three.js.
  return grupo
}

export default ifcParaObjeto
