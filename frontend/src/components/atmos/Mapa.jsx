import 'leaflet/dist/leaflet.css'
import { useEffect, useMemo } from 'react'
import { CircleMarker, MapContainer, Polyline, Popup, TileLayer, Tooltip, useMap } from 'react-leaflet'

/**
 * Mapa (OpenStreetMap) para a carteira e as rotas do Comercial.
 *
 * pontos: [{ id, lat, lon, titulo, detalhe, cor?, numero? }]
 * linha:  [[lat, lon], …] — o trajeto da rota, na ordem.
 * As cores vêm dos tokens do tema (acento, ok, aviso, perigo).
 */
function cor(nome) {
  const v = getComputedStyle(document.documentElement).getPropertyValue(`--c-${nome}`).trim()
  return v ? `rgb(${v.split(/\s+/).join(',')})` : '#007aff'
}

function Enquadrar({ pontos }) {
  const mapa = useMap()
  useEffect(() => {
    if (!pontos.length) return
    if (pontos.length === 1) mapa.setView(pontos[0], 15)
    else mapa.fitBounds(pontos, { padding: [30, 30] })
  }, [mapa, pontos])
  return null
}

/* O Leaflet só mede o contêiner ao nascer: quando a largura muda (sidebar
   recolhida/expandida, janela redimensionada) ele precisa ser avisado. */
function AcompanharTamanho() {
  const mapa = useMap()
  useEffect(() => {
    if (typeof ResizeObserver === 'undefined') return undefined
    const obs = new ResizeObserver(() => mapa.invalidateSize())
    obs.observe(mapa.getContainer())
    return () => obs.disconnect()
  }, [mapa])
  return null
}

export default function Mapa({ pontos = [], linha = null, altura = 420, aoClicar }) {
  const coords = useMemo(() => pontos.map(p => [p.lat, p.lon]), [pontos])
  const centro = coords[0] || [-15.78, -47.93]
  return (
    <div className="card" style={{ padding: 0, overflow: 'hidden', height: altura }}>
      <MapContainer center={centro} zoom={coords.length ? 13 : 4} style={{ height: '100%', width: '100%' }} scrollWheelZoom>
        <TileLayer attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
                   url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
        <Enquadrar pontos={coords} />
        <AcompanharTamanho />
        {linha && linha.length > 1 && <Polyline positions={linha} pathOptions={{ color: cor('accent'), weight: 4, opacity: 0.7 }} />}
        {pontos.map(p => (
          <CircleMarker key={p.id} center={[p.lat, p.lon]} radius={p.numero ? 11 : 8}
                        pathOptions={{ color: '#fff', weight: 2, fillColor: cor(p.cor || 'accent'), fillOpacity: 0.95 }}
                        eventHandlers={aoClicar ? { click: () => aoClicar(p) } : undefined}>
            {p.numero && <Tooltip permanent direction="center" className="mapa-numero">{p.numero}</Tooltip>}
            <Popup><strong>{p.titulo}</strong>{p.detalhe && <><br />{p.detalhe}</>}</Popup>
          </CircleMarker>
        ))}
      </MapContainer>
    </div>
  )
}
