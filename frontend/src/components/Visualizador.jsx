import { lazy, Suspense, useEffect, useState } from 'react'
import Modal from './Modal'
import api, { mensagemErro } from '../api'

// three.js só é baixado por quem abre um modelo 3D.
const Modelo3D = lazy(() => import('./Modelo3D'))

// O formato do modelo vem do tipo que o SERVIDOR entregou, não da extensão:
// um STEP chega convertido em STL/OBJ/GLB (ADR 0010).
const FORMATO_3D = {
  'model/stl': 'stl', 'model/obj': 'obj', 'model/gltf-binary': 'glb', 'application/x-step': 'ifc',
}

/**
 * Prévia do arquivo sem download (FASES 32–34).
 *
 * O conteúdo vem como blob pela API autenticada e é desenhado a partir de uma
 * URL `blob:` local — nenhum endereço do storage chega ao navegador. O que
 * cada formato vira (PDF, imagem, texto, SVG do CAD, modelo 3D) é decidido no
 * servidor pelo `DocumentViewerProvider`; aqui só se escolhe o elemento.
 */
export default function Visualizador({ arquivo, onFechar, onBaixar }) {
  const [info, setInfo] = useState(null)
  const [blobUrl, setBlobUrl] = useState(null)
  const [texto, setTexto] = useState(null)
  const [buffer, setBuffer] = useState(null)
  const [zoom, setZoom] = useState(1)
  const [erro, setErro] = useState('')

  useEffect(() => {
    let url = null
    let vivo = true
    async function abrir() {
      try {
        const { data: d } = await api.get(`/visualizador/arquivos/${arquivo.id}`)
        if (!vivo) return
        setInfo(d)
        if (!d.disponivel) return
        const { data: blob } = await api.get(`/visualizador/arquivos/${arquivo.id}/conteudo`,
          { responseType: 'blob' })
        if (!vivo) return
        if (d.modo === 'texto') {
          setTexto(await blob.text())
        } else if (d.modo === 'modelo3d') {
          setBuffer(await blob.arrayBuffer())
        } else {
          // O tipo vem do servidor; o blob o herda para o iframe/img.
          url = URL.createObjectURL(new Blob([blob], { type: d.mime }))
          setBlobUrl(url)
        }
      } catch (err) {
        if (vivo) setErro(mensagemErro(err, 'Não foi possível abrir a prévia'))
      }
    }
    abrir()
    return () => {
      vivo = false
      if (url) URL.revokeObjectURL(url)
    }
  }, [arquivo.id])

  const extensao = arquivo.arquivo_nome.split('.').pop().toLowerCase()

  return (
    <Modal title={`Prévia — ${arquivo.arquivo_nome}`} onClose={onFechar} maxWidth={1100}>
      {erro && <div className="alert alert-error">{erro}</div>}
      {!info && !erro && <p className="muted">Carregando…</p>}

      {info && !info.disponivel && (
        <div className="alert alert-info" role="status">{info.motivo}</div>
      )}
      {info?.aviso && <div className="alert alert-info" role="note">{info.aviso}</div>}

      {info?.modo === 'pdf' && blobUrl && (
        <iframe title="Prévia do PDF" src={blobUrl}
                style={{ width: '100%', height: '70vh', border: 0 }} />
      )}

      {(info?.modo === 'imagem' || info?.modo === 'cad2d') && blobUrl && (
        <>
          <div style={{ display: 'flex', gap: 8, marginBottom: 8 }}>
            <button className="btn btn-secondary btn-sm" onClick={() => setZoom(z => Math.max(0.25, z / 1.5))}
                    aria-label="Reduzir">−</button>
            <button className="btn btn-secondary btn-sm" onClick={() => setZoom(1)}>100%</button>
            <button className="btn btn-secondary btn-sm" onClick={() => setZoom(z => Math.min(8, z * 1.5))}
                    aria-label="Ampliar">+</button>
          </div>
          <div style={{ overflow: 'auto', maxHeight: '70vh', border: '1px solid rgb(var(--c-line) / 0.2)' }}>
            <img src={blobUrl} alt={`Prévia de ${arquivo.arquivo_nome}`}
                 style={{ width: `${zoom * 100}%`, display: 'block' }} />
          </div>
        </>
      )}

      {info?.modo === 'texto' && texto !== null && (
        <pre aria-label="Texto do arquivo"
             style={{ maxHeight: '70vh', overflow: 'auto', whiteSpace: 'pre-wrap', fontSize: 13 }}>
          {texto || '(arquivo sem texto)'}
        </pre>
      )}

      {info?.modo === 'modelo3d' && buffer && (
        <Suspense fallback={<p className="muted">Carregando visualizador 3D…</p>}>
          <Modelo3D buffer={buffer} extensao={FORMATO_3D[info.mime] || extensao} />
        </Suspense>
      )}

      <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
        {info?.pode_baixar && (
          <button className="btn btn-secondary" onClick={() => onBaixar(arquivo)}>↓ Baixar</button>
        )}
        <button className="btn btn-secondary" onClick={onFechar}>Fechar</button>
      </div>
    </Modal>
  )
}
