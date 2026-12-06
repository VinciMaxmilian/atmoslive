import { useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { OBJLoader } from 'three/examples/jsm/loaders/OBJLoader.js'
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js'

/**
 * Visualizador WebGL de STL, OBJ, GLB e IFC (FASE 34). Módulo independente,
 * carregado sob demanda — o resto do sistema não depende dele.
 *
 * O IFC vai por `lib/ifcMalha` (web-ifc, WASM), importado só quando o
 * formato é IFC: quem abre um STL não baixa o leitor de BIM. O STEP chega
 * aqui já convertido em STL/OBJ/GLB pelo servidor (ADR 0010).
 */
export default function Modelo3D({ buffer, extensao }) {
  const alvo = useRef(null)
  const [erro, setErro] = useState('')
  const [processando, setProcessando] = useState(false)

  useEffect(() => {
    const el = alvo.current
    if (!el) return undefined
    let vivo = true
    let renderer
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true })
    } catch {
      setErro('Este navegador não oferece WebGL.')
      return undefined
    }
    const largura = el.clientWidth || 800
    const altura = 520
    renderer.setSize(largura, altura)
    el.appendChild(renderer.domElement)

    const cena = new THREE.Scene()
    cena.background = new THREE.Color(0xf8fafc)
    cena.add(new THREE.HemisphereLight(0xffffff, 0x444444, 2))
    const luz = new THREE.DirectionalLight(0xffffff, 1.5)
    luz.position.set(1, 2, 3)
    cena.add(luz)

    const camera = new THREE.PerspectiveCamera(45, largura / altura, 0.01, 1e7)
    const controles = new OrbitControls(camera, renderer.domElement)

    function enquadrar(objeto) {
      cena.add(objeto)
      const caixa = new THREE.Box3().setFromObject(objeto)
      const centro = caixa.getCenter(new THREE.Vector3())
      const raio = caixa.getSize(new THREE.Vector3()).length() || 1
      camera.position.copy(centro).add(new THREE.Vector3(raio, raio * 0.8, raio))
      camera.near = raio / 1000
      camera.far = raio * 100
      camera.updateProjectionMatrix()
      controles.target.copy(centro)
      controles.update()
    }

    const material = new THREE.MeshStandardMaterial({ color: 0x64748b, metalness: 0.2, roughness: 0.6 })
    try {
      if (extensao === 'stl') {
        enquadrar(new THREE.Mesh(new STLLoader().parse(buffer), material))
      } else if (extensao === 'obj') {
        enquadrar(new OBJLoader().parse(new TextDecoder().decode(buffer)))
      } else if (extensao === 'glb') {
        new GLTFLoader().parse(buffer, '', gltf => enquadrar(gltf.scene),
          () => setErro('Não foi possível ler o modelo GLB.'))
      } else if (extensao === 'ifc') {
        setProcessando(true)
        import('../lib/ifcMalha')
          .then(m => m.ifcParaObjeto(buffer))
          .then(objeto => { if (vivo) enquadrar(objeto) })
          .catch(e => { if (vivo) setErro(`Não foi possível ler o modelo IFC. ${e?.message || ''}`) })
          .finally(() => { if (vivo) setProcessando(false) })
      }
    } catch {
      setErro('Não foi possível ler o modelo.')
    }

    let quadro
    function animar() {
      quadro = requestAnimationFrame(animar)
      controles.update()
      renderer.render(cena, camera)
    }
    animar()

    return () => {
      vivo = false
      cancelAnimationFrame(quadro)
      controles.dispose()
      renderer.dispose()
      el.removeChild(renderer.domElement)
    }
  }, [buffer, extensao])

  return (
    <div>
      {erro && <div className="alert alert-error">{erro}</div>}
      {processando && <p className="muted" role="status">Processando o modelo IFC…</p>}
      <div ref={alvo} aria-label="Modelo 3D" style={{ width: '100%', minHeight: 520 }} />
      <p className="muted" style={{ fontSize: 12 }}>Arraste para girar, role para aproximar.</p>
    </div>
  )
}
