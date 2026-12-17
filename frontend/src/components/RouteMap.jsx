import { useEffect } from 'react'
import {
  CircleMarker,
  MapContainer,
  Polyline,
  Popup,
  TileLayer,
  Tooltip,
  useMap,
} from 'react-leaflet'
import L from 'leaflet'
import {
  formatDateTime,
  formatTemp,
  formatVisibility,
  formatWind,
  getRiskVariant,
  getRouteColor,
  isCheckpointFreezing,
} from '../utils/weatherFormatters'
import WeatherHeatmapLayer from './WeatherHeatmapLayer'

const DEFAULT_CENTER = [39.8283, -98.5795]
const DEFAULT_ZOOM = 4

const RISK_MARKER_COLORS = {
  low: '#16a34a',
  moderate: '#d97706',
  high: '#ea580c',
  severe: '#dc2626',
  'no-travel': '#7e22ce',
  unavailable: '#64748b',
}

function FitBoundsController({ routeData, selectedRouteIndex }) {
  const map = useMap()

  useEffect(() => {
    if (!routeData?.routes?.length) {
      return
    }

    const activeRoute =
      routeData.routes.find((rt) => rt.route_index === selectedRouteIndex) ||
      routeData.routes[0]

    const allPoints = []
    if (routeData.origin?.lat != null && routeData.origin?.lng != null) {
      allPoints.push([routeData.origin.lat, routeData.origin.lng])
    }
    if (
      routeData.destination?.lat != null &&
      routeData.destination?.lng != null
    ) {
      allPoints.push([routeData.destination.lat, routeData.destination.lng])
    }

    const coordsToFit = activeRoute?.coordinates?.length
      ? activeRoute.coordinates
      : routeData.routes.flatMap((rt) => rt.coordinates || [])

    coordsToFit.forEach((pt) => allPoints.push(pt))

    if (allPoints.length >= 2) {
      const bounds = L.latLngBounds(allPoints)
      map.fitBounds(bounds, { padding: [40, 40], maxZoom: 12 })
    }
  }, [map, routeData, selectedRouteIndex])

  return null
}

export default function RouteMap({
  routeData,
  selectedRouteIndex,
  onSelectRoute,
  heatmapFrame,
  showHeatmap,
}) {
  const routes = routeData?.routes || []
  const recommendedIndex = routeData?.recommended_route_index
  const activeRoute =
    routes.find((rt) => rt.route_index === selectedRouteIndex) ||
    routes.find((rt) => rt.route_index === recommendedIndex) ||
    routes[0] ||
    null

  const checkpoints = activeRoute?.weather_checkpoints || []

  // Render non-selected routes first so the active/recommended route draws on top.
  const orderedRoutes = [...routes].sort((a, b) => {
    if (a.route_index === activeRoute?.route_index) return 1
    if (b.route_index === activeRoute?.route_index) return -1
    return 0
  })

  return (
    <div className="map-wrapper">
      <MapContainer
        center={DEFAULT_CENTER}
        zoom={DEFAULT_ZOOM}
        className="leaflet-map-container"
        scrollWheelZoom={true}
      >
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />

        <FitBoundsController
          routeData={routeData}
          selectedRouteIndex={activeRoute?.route_index}
        />

        <WeatherHeatmapLayer frame={heatmapFrame} visible={showHeatmap} />

        {orderedRoutes.map((route) => {
          const isSelected = route.route_index === activeRoute?.route_index
          const isRecommended = route.route_index === recommendedIndex
          const color = getRouteColor(route.route_index)

          return (
            <Polyline
              key={route.route_index}
              positions={route.coordinates}
              pathOptions={{
                color,
                weight: isSelected ? 6 : isRecommended ? 5 : 3.5,
                opacity: isSelected ? 0.95 : 0.55,
                dashArray: isSelected ? undefined : '8 6',
              }}
              eventHandlers={{
                click: () => onSelectRoute(route.route_index),
              }}
            >
              <Tooltip sticky>
                <div>
                  <strong>{route.label}</strong>
                  {isRecommended && ' ★ Recommended'}
                  <div>
                    {route.distance_miles} mi · {route.duration_minutes} min
                  </div>
                  <div>
                    Risk:{' '}
                    {route.weather_risk?.risk_score != null
                      ? `${route.weather_risk.risk_score} (${route.weather_risk.risk_level})`
                      : 'Weather Unavailable'}
                  </div>
                </div>
              </Tooltip>
            </Polyline>
          )
        })}

        {routeData?.origin && (
          <CircleMarker
            center={[routeData.origin.lat, routeData.origin.lng]}
            radius={8}
            pathOptions={{
              color: '#0f172a',
              weight: 2,
              fillColor: '#22c55e',
              fillOpacity: 1,
            }}
          >
            <Popup>
              <div className="map-popup">
                <strong>Origin</strong>
                <div>{routeData.origin.label}</div>
                <div className="popup-meta">
                  Departure: {formatDateTime(routeData.departure_datetime)}
                </div>
              </div>
            </Popup>
          </CircleMarker>
        )}

        {routeData?.destination && (
          <CircleMarker
            center={[routeData.destination.lat, routeData.destination.lng]}
            radius={8}
            pathOptions={{
              color: '#0f172a',
              weight: 2,
              fillColor: '#ef4444',
              fillOpacity: 1,
            }}
          >
            <Popup>
              <div className="map-popup">
                <strong>Destination</strong>
                <div>{routeData.destination.label}</div>
                {activeRoute && (
                  <div className="popup-meta">
                    ETA ({activeRoute.label}):{' '}
                    {formatDateTime(activeRoute.estimated_arrival)}
                  </div>
                )}
              </div>
            </Popup>
          </CircleMarker>
        )}

        {checkpoints.map((cp) => {
          const variant = getRiskVariant(cp.risk_level, cp.forecast_available)
          const fillColor = RISK_MARKER_COLORS[variant]
          const freezing = isCheckpointFreezing(cp)

          return (
            <CircleMarker
              key={`${activeRoute.route_index}-${cp.checkpoint_index}`}
              center={[cp.lat, cp.lng]}
              radius={freezing ? 8 : 6.5}
              pathOptions={{
                color: freezing ? '#0284c7' : '#ffffff',
                weight: freezing ? 2.5 : 2,
                fillColor,
                fillOpacity: 0.95,
              }}
            >
              <Popup>
                <div className="map-popup">
                  <div className="popup-title-row">
                    <strong>
                      Checkpoint #{cp.checkpoint_index} (Mile{' '}
                      {cp.distance_from_start_miles})
                    </strong>
                    <span className={`risk-badge ${variant}`}>
                      {cp.forecast_available
                        ? `${cp.risk_level} (${cp.risk_score})`
                        : 'Weather Unavailable'}
                    </span>
                  </div>

                  <div className="popup-meta">
                    ETA: {formatDateTime(cp.eta)}
                  </div>

                  {freezing && (
                    <div className="popup-ice-warning">
                      Freezing / Black Ice Alert: Temperature at or below 0 °C.
                    </div>
                  )}

                  {cp.forecast_available && cp.forecast ? (
                    <dl className="popup-weather-grid">
                      <div>
                        <dt>Temp</dt>
                        <dd>{formatTemp(cp.forecast.temperature_c)}</dd>
                      </div>
                      <div>
                        <dt>Precip</dt>
                        <dd>
                          {cp.forecast.precipitation_mm != null
                            ? `${cp.forecast.precipitation_mm} mm`
                            : 'N/A'}
                        </dd>
                      </div>
                      <div>
                        <dt>Snowfall</dt>
                        <dd>
                          {cp.forecast.snowfall_cm != null
                            ? `${cp.forecast.snowfall_cm} cm`
                            : 'N/A'}
                        </dd>
                      </div>
                      <div>
                        <dt>Visibility</dt>
                        <dd>{formatVisibility(cp.forecast.visibility_m)}</dd>
                      </div>
                      <div>
                        <dt>Wind</dt>
                        <dd>{formatWind(cp.forecast.wind_speed_kmh)}</dd>
                      </div>
                      <div>
                        <dt>Gusts</dt>
                        <dd>{formatWind(cp.forecast.wind_gusts_kmh)}</dd>
                      </div>
                    </dl>
                  ) : (
                    <p className="popup-unavailable">
                      {cp.forecast_note ||
                        'Weather forecast unavailable for this checkpoint.'}
                    </p>
                  )}

                  {cp.risk_factors?.length > 0 && (
                    <ul className="popup-factors">
                      {cp.risk_factors.map((factor) => (
                        <li key={factor}>{factor}</li>
                      ))}
                    </ul>
                  )}
                </div>
              </Popup>
            </CircleMarker>
          )
        })}
      </MapContainer>

      <div className="map-legend">
        <span className="legend-item">
          <span className="legend-dot origin" /> Origin
        </span>
        <span className="legend-item">
          <span className="legend-dot destination" /> Destination
        </span>
        <span className="legend-item">
          <span className="legend-dot low" /> Low
        </span>
        <span className="legend-item">
          <span className="legend-dot moderate" /> Moderate
        </span>
        <span className="legend-item">
          <span className="legend-dot high" /> High
        </span>
        <span className="legend-item">
          <span className="legend-dot severe" /> Severe
        </span>
        <span className="legend-item">
          <span className="legend-dot no-travel" /> No Travel
        </span>
        <span className="legend-item">
          <span className="legend-dot unavailable" /> Unavailable
        </span>
        <span className="legend-item">
          <span className="legend-dot freezing" /> Freezing / Ice Ring
        </span>
        {showHeatmap && heatmapFrame && (
          <span className="legend-item heatmap-legend-note">
            <span className="legend-heatmap-gradient" /> Corridor Heatmap
          </span>
        )}
      </div>
    </div>
  )
}
