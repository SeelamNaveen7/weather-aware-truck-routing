import { useEffect, useRef } from 'react'
import { CircleMarker, Pane, Popup, useMap } from 'react-leaflet'
import {
  formatDateTime,
  formatTemp,
  formatVisibility,
  formatWind,
  getRiskVariant,
} from '../utils/weatherFormatters'

function getHeatmapColorStops(point) {
  if (!point.forecast_available || point.risk_score == null) {
    return {
      inner: 'rgba(100, 116, 139, 0.35)',
      mid: 'rgba(100, 116, 139, 0.16)',
      outer: 'rgba(100, 116, 139, 0)',
    }
  }

  const variant = getRiskVariant(point.risk_level, point.forecast_available)
  if (variant === 'no-travel') {
    return {
      inner: 'rgba(126, 34, 206, 0.56)',
      mid: 'rgba(126, 34, 206, 0.28)',
      outer: 'rgba(126, 34, 206, 0)',
    }
  }
  if (variant === 'severe') {
    return {
      inner: 'rgba(220, 38, 38, 0.54)',
      mid: 'rgba(220, 38, 38, 0.26)',
      outer: 'rgba(220, 38, 38, 0)',
    }
  }
  if (variant === 'high') {
    return {
      inner: 'rgba(234, 88, 12, 0.50)',
      mid: 'rgba(234, 88, 12, 0.24)',
      outer: 'rgba(234, 88, 12, 0)',
    }
  }
  if (variant === 'moderate') {
    return {
      inner: 'rgba(217, 119, 6, 0.46)',
      mid: 'rgba(217, 119, 6, 0.20)',
      outer: 'rgba(217, 119, 6, 0)',
    }
  }
  return {
    inner: 'rgba(22, 163, 74, 0.36)',
    mid: 'rgba(22, 163, 74, 0.15)',
    outer: 'rgba(22, 163, 74, 0)',
  }
}

function HeatmapCanvasOverlay({ points }) {
  const map = useMap()
  const canvasRef = useRef(null)

  useEffect(() => {
    const container = map.getContainer()
    const canvas = document.createElement('canvas')
    canvas.className = 'weather-heatmap-canvas'
    canvas.style.position = 'absolute'
    canvas.style.top = '0'
    canvas.style.left = '0'
    canvas.style.pointerEvents = 'none'
    canvas.style.zIndex = '350'

    const mapPane = map.getPanes().mapPane
    if (mapPane && mapPane.parentElement) {
      mapPane.parentElement.appendChild(canvas)
    } else {
      container.appendChild(canvas)
    }
    canvasRef.current = canvas

    return () => {
      canvas.remove()
      canvasRef.current = null
    }
  }, [map])

  useEffect(() => {
    const drawHeatmap = () => {
      const canvas = canvasRef.current
      if (!canvas) return

      const size = map.getSize()
      const dpr = window.devicePixelRatio || 1
      canvas.width = size.x * dpr
      canvas.height = size.y * dpr
      canvas.style.width = `${size.x}px`
      canvas.style.height = `${size.y}px`

      const ctx = canvas.getContext('2d')
      if (!ctx) return
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      ctx.clearRect(0, 0, size.x, size.y)

      if (!points || points.length === 0) return

      const zoom = map.getZoom()
      const radius = Math.max(42, Math.min(110, zoom * 7.5))

      points.forEach((point) => {
        const screenPt = map.latLngToContainerPoint([point.lat, point.lng])
        const stops = getHeatmapColorStops(point)
        const gradient = ctx.createRadialGradient(
          screenPt.x,
          screenPt.y,
          4,
          screenPt.x,
          screenPt.y,
          radius
        )
        gradient.addColorStop(0, stops.inner)
        gradient.addColorStop(0.55, stops.mid)
        gradient.addColorStop(1, stops.outer)

        ctx.fillStyle = gradient
        ctx.beginPath()
        ctx.arc(screenPt.x, screenPt.y, radius, 0, Math.PI * 2)
        ctx.fill()
      })
    }

    drawHeatmap()
    map.on('move zoom viewreset resize', drawHeatmap)
    return () => {
      map.off('move zoom viewreset resize', drawHeatmap)
    }
  }, [map, points])

  return null
}

export default function WeatherHeatmapLayer({ frame, visible }) {
  if (!visible || !frame?.points?.length) {
    return null
  }

  return (
    <>
      <HeatmapCanvasOverlay points={frame.points} />
      <Pane name="weather-heatmap-cells" style={{ zIndex: 360 }}>
        {frame.points.map((pt, index) => {
          const variant = getRiskVariant(pt.risk_level, pt.forecast_available)
          const f = pt.forecast
          return (
            <CircleMarker
              key={`hm-${index}-${pt.lat}-${pt.lng}`}
              center={[pt.lat, pt.lng]}
              radius={10}
              pathOptions={{
                stroke: false,
                fillColor: '#000000',
                fillOpacity: 0.01,
              }}
            >
              <Popup>
                <div className="map-popup">
                  <div className="popup-title-row">
                    <strong>
                      Heatmap Grid (+{frame.offset_hours}h)
                    </strong>
                    <span className={`risk-badge ${variant}`}>
                      {pt.forecast_available
                        ? `${pt.risk_level} (${pt.risk_score})`
                        : 'Weather Unavailable'}
                    </span>
                  </div>

                  <div className="popup-meta">
                    Forecast Time: {formatDateTime(frame.timestamp)}
                  </div>

                  {pt.forecast_available && f ? (
                    <dl className="popup-weather-grid">
                      <div>
                        <dt>Temp</dt>
                        <dd>{formatTemp(f.temperature_c)}</dd>
                      </div>
                      <div>
                        <dt>Precip</dt>
                        <dd>
                          {f.precipitation_mm != null
                            ? `${f.precipitation_mm} mm`
                            : 'N/A'}
                        </dd>
                      </div>
                      <div>
                        <dt>Snowfall</dt>
                        <dd>
                          {f.snowfall_cm != null ? `${f.snowfall_cm} cm` : 'N/A'}
                        </dd>
                      </div>
                      <div>
                        <dt>Visibility</dt>
                        <dd>{formatVisibility(f.visibility_m)}</dd>
                      </div>
                      <div>
                        <dt>Wind</dt>
                        <dd>{formatWind(f.wind_speed_kmh)}</dd>
                      </div>
                      <div>
                        <dt>Gusts</dt>
                        <dd>{formatWind(f.wind_gusts_kmh)}</dd>
                      </div>
                    </dl>
                  ) : (
                    <p className="popup-unavailable">
                      {pt.forecast_note ||
                        'Weather forecast unavailable for this grid cell.'}
                    </p>
                  )}
                </div>
              </Popup>
            </CircleMarker>
          )
        })}
      </Pane>
    </>
  )
}
