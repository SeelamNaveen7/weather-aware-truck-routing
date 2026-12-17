import { useCallback, useEffect, useState } from 'react'
import './App.css'
import CheckpointList from './components/CheckpointList'
import ForecastSliderBar from './components/ForecastSliderBar'
import RouteComparisonCards from './components/RouteComparisonCards'
import RouteForm from './components/RouteForm'
import RouteMap from './components/RouteMap'

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000'
const HEALTH_ENDPOINT = `${API_BASE_URL}/api/health/`
const ROUTES_ENDPOINT = `${API_BASE_URL}/api/routes/`
const HEATMAP_ENDPOINT = `${API_BASE_URL}/api/weather-heatmap/`

function buildCorridorPoints(routeData) {
  const routes = routeData?.routes || []
  if (routes.length === 0) return []

  const sampled = []
  routes.forEach((route) => {
    const coords = route.coordinates || []
    if (coords.length === 0) return
    const targetCount = Math.min(12, coords.length)
    if (targetCount === 1) {
      sampled.push(coords[0])
      return
    }
    const step = (coords.length - 1) / (targetCount - 1)
    for (let i = 0; i < targetCount; i += 1) {
      sampled.push(coords[Math.round(i * step)])
    }
  })
  return sampled.slice(0, 60)
}

function computeRouteBounds(routeData) {
  const allCoords = (routeData?.routes || []).flatMap(
    (rt) => rt.coordinates || []
  )
  if (allCoords.length === 0) return null

  let minLat = 90
  let maxLat = -90
  let minLng = 180
  let maxLng = -180

  allCoords.forEach(([lat, lng]) => {
    if (lat < minLat) minLat = lat
    if (lat > maxLat) maxLat = lat
    if (lng < minLng) minLng = lng
    if (lng > maxLng) maxLng = lng
  })

  return { minLat, maxLat, minLng, maxLng }
}

function extractApiError(payload, fallbackMessage) {
  if (!payload || typeof payload !== 'object') {
    return fallbackMessage
  }
  if (payload.details && typeof payload.details === 'object') {
    const firstKey = Object.keys(payload.details)[0]
    const detailValue = payload.details[firstKey]
    const detailText = Array.isArray(detailValue)
      ? detailValue[0]
      : String(detailValue)
    return `${payload.error || fallbackMessage} (${firstKey}: ${detailText})`
  }
  if (payload.error) {
    return String(payload.error)
  }
  return fallbackMessage
}

function App() {
  const [backendStatus, setBackendStatus] = useState('checking')
  const [isRouting, setIsRouting] = useState(false)
  const [routeError, setRouteError] = useState('')
  const [routeData, setRouteData] = useState(null)
  const [selectedRouteIndex, setSelectedRouteIndex] = useState(null)
  const [heatmapData, setHeatmapData] = useState(null)
  const [isHeatmapLoading, setIsHeatmapLoading] = useState(false)
  const [heatmapError, setHeatmapError] = useState('')
  const [showHeatmap, setShowHeatmap] = useState(true)
  const [forecastHour, setForecastHour] = useState(0)

  const fetchHealth = useCallback(async () => {
    const response = await fetch(HEALTH_ENDPOINT)
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`)
    }
    return response.json()
  }, [])

  const handleRecheckHealth = useCallback(async () => {
    setBackendStatus('checking')
    try {
      await fetchHealth()
      setBackendStatus('connected')
    } catch {
      setBackendStatus('error')
    }
  }, [fetchHealth])

  useEffect(() => {
    let ignore = false

    fetchHealth()
      .then(() => {
        if (!ignore) {
          setBackendStatus('connected')
        }
      })
      .catch(() => {
        if (!ignore) {
          setBackendStatus('error')
        }
      })

    return () => {
      ignore = true
    }
  }, [fetchHealth])

  const fetchHeatmapForRoutes = async (data) => {
    const bounds = computeRouteBounds(data)
    const corridorPoints = buildCorridorPoints(data)
    if (!bounds && corridorPoints.length < 2) return

    setIsHeatmapLoading(true)
    setHeatmapError('')
    setHeatmapData(null)
    setForecastHour(0)

    try {
      const response = await fetch(HEATMAP_ENDPOINT, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          corridor_points: corridorPoints.length >= 2 ? corridorPoints : undefined,
          min_lat: bounds?.minLat,
          max_lat: bounds?.maxLat,
          min_lng: bounds?.minLng,
          max_lng: bounds?.maxLng,
          reference_datetime: data.departure_datetime,
          cargo_load_lbs: data.truck_load_weight?.lbs ?? 25000.0,
        }),
      })

      const payload = await response.json().catch(() => null)
      if (!response.ok) {
        throw new Error(
          extractApiError(
            payload,
            `Weather heatmap request failed (${response.status}).`
          )
        )
      }
      setHeatmapData(payload)
    } catch (error) {
      setHeatmapError(
        error instanceof Error
          ? error.message
          : 'Unable to load regional weather heatmap.'
      )
    } finally {
      setIsHeatmapLoading(false)
    }
  }

  const handlePlanRoutes = async (requestBody) => {
    setIsRouting(true)
    setRouteError('')

    try {
      const response = await fetch(ROUTES_ENDPOINT, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(requestBody),
      })

      const data = await response.json().catch(() => null)
      if (!response.ok) {
        throw new Error(
          extractApiError(
            data,
            `Routing request failed (${response.status} ${response.statusText}).`
          )
        )
      }

      setRouteData(data)
      const initialRoute =
        data.recommended_route_index ?? data.routes?.[0]?.route_index ?? null
      setSelectedRouteIndex(initialRoute)
      void fetchHeatmapForRoutes(data)
    } catch (error) {
      setRouteError(
        error instanceof Error
          ? error.message
          : 'Unable to calculate truck routes. Please try again.'
      )
    } finally {
      setIsRouting(false)
    }
  }

  const activeHeatmapFrame =
    heatmapData?.frames?.find(
      (frame) => frame.offset_hours === forecastHour
    ) ||
    heatmapData?.frames?.[forecastHour] ||
    null

  const activeRoute =
    routeData?.routes?.find(
      (rt) => rt.route_index === selectedRouteIndex
    ) ||
    routeData?.routes?.[0] ||
    null

  const healthLabel = {
    checking: 'API Checking...',
    connected: 'API Connected',
    error: 'API Offline',
  }[backendStatus]

  return (
    <div className="dashboard-shell">
      <header className="top-bar">
        <div className="brand-block">
          <span className="brand-tag">HGV Logistics &amp; Weather Intelligence</span>
          <h1>Weather-Aware Truck Routing</h1>
        </div>

        <div className="health-status-wrap">
          <span className={`health-pill ${backendStatus}`}>{healthLabel}</span>
          <button
            type="button"
            className="health-recheck-btn"
            onClick={handleRecheckHealth}
            disabled={backendStatus === 'checking'}
          >
            Check API
          </button>
        </div>
      </header>

      <main className="dashboard-grid">
        <aside className="sidebar-panel">
          <RouteForm onSubmit={handlePlanRoutes} isLoading={isRouting} />

          {routeError && (
            <div className="api-error-banner" role="alert">
              <strong>Unable to Plan Route:</strong> {routeError}
            </div>
          )}

          {routeData && (
            <div className="trip-summary-box">
              <h4>Trip Parameters</h4>
              <p>
                <strong>Origin:</strong> {routeData.origin?.label}
              </p>
              <p>
                <strong>Destination:</strong> {routeData.destination?.label}
              </p>
              <p>
                <strong>Cargo Load:</strong>{' '}
                {routeData.truck_load_weight?.value}{' '}
                {routeData.truck_load_weight?.unit} (
                {routeData.truck_load_weight?.lbs?.toLocaleString()} lbs)
              </p>
              <p>
                <strong>Gross Weight (HGV):</strong>{' '}
                {routeData.gross_vehicle_weight?.value}{' '}
                {routeData.gross_vehicle_weight?.unit} (
                {routeData.gross_vehicle_weight?.metric_tons} t)
              </p>
              <p>
                <strong>Checkpoints:</strong> Every{' '}
                {routeData.checkpoint_interval_miles} miles
              </p>
            </div>
          )}
        </aside>

        <section className="main-content">
          <div className="map-card">
            {isRouting && (
              <div className="loading-overlay" role="status" aria-live="polite">
                <div className="spinner" />
                <span>
                  Fetching HGV routes &amp; Open-Meteo checkpoint forecasts...
                </span>
              </div>
            )}

            <RouteMap
              routeData={routeData}
              selectedRouteIndex={selectedRouteIndex}
              onSelectRoute={setSelectedRouteIndex}
              heatmapFrame={activeHeatmapFrame}
              showHeatmap={showHeatmap}
            />
          </div>

          <ForecastSliderBar
            heatmapData={heatmapData}
            forecastHour={forecastHour}
            onForecastHourChange={setForecastHour}
            showHeatmap={showHeatmap}
            onToggleHeatmap={setShowHeatmap}
            isLoading={isHeatmapLoading}
            error={heatmapError}
          />

          {!routeData && !isRouting && (
            <div className="empty-state-card">
              <h3>Ready to Plan a Weather-Aware Truck Route</h3>
              <p>
                Enter an origin, destination, departure date/time, truck gross
                weight, and checkpoint interval on the left to compare up to 3
                HGV routes with ETA-based Open-Meteo weather risk scores.
              </p>
            </div>
          )}

          <RouteComparisonCards
            routeData={routeData}
            selectedRouteIndex={selectedRouteIndex}
            onSelectRoute={setSelectedRouteIndex}
          />

          <CheckpointList
            route={activeRoute}
            intervalMiles={routeData?.checkpoint_interval_miles}
          />
        </section>
      </main>
    </div>
  )
}

export default App
