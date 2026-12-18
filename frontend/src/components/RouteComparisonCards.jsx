import {
  formatDateTime,
  getRiskVariant,
  getRouteColor,
  routeHasFreezingWarning,
} from '../utils/weatherFormatters'

export default function RouteComparisonCards({
  routeData,
  selectedRouteIndex,
  onSelectRoute,
}) {
  if (!routeData) return null

  const {
    routes = [],
    recommended_route_index: recommendedIndex,
    recommendation_reason: recommendationReason,
    weather_status: weatherStatus,
    weather_warning: weatherWarning,
    warning: routeWarning,
  } = routeData

  const anyFreezing = routes.some(routeHasFreezingWarning)

  return (
    <section className="comparison-section" aria-label="Route Comparison">
      {recommendedIndex != null && recommendationReason && (
        <div className="recommendation-banner">
          <div className="banner-title">
            Safest Route Recommendation: Route {recommendedIndex}
          </div>
          <p>{recommendationReason}</p>
        </div>
      )}

      {recommendedIndex == null &&
        recommendationReason &&
        weatherStatus !== 'unavailable' && (
          <div className="no-travel-banner" role="alert">
            <div className="banner-title">No Safe Route Recommended</div>
            <p>{recommendationReason}</p>
          </div>
        )}

      {weatherStatus === 'unavailable' && (
        <div className="weather-alert unavailable" role="status">
          <strong>Weather Data Unavailable:</strong>{' '}
          {weatherWarning ||
            'Forecasts could not be retrieved. Route risk is unknown (not low risk).'}
        </div>
      )}

      {weatherStatus === 'partial' && (
        <div className="weather-alert partial" role="status">
          <strong>Partial Weather Coverage:</strong> {weatherWarning}
        </div>
      )}

      {routeWarning && (
        <div className="weather-alert info" role="status">
          <strong>Routing Note:</strong> {routeWarning}
        </div>
      )}

      {anyFreezing && (
        <div className="freezing-banner" role="alert">
          <strong>Freezing Temperature &amp; Black Ice Warning:</strong> One or
          more checkpoints along these routes are at or below 0 °C (32 °F).
          Watch for black ice on bridges, overpasses, and shaded highways.
        </div>
      )}

      <div className="cards-header">
        <h3>
          {routes.length === 1
            ? 'Single Route Returned (No Alternative Route Comparison Possible)'
            : `Alternative Routes (${routes.length})`}
        </h3>
        <span className="cards-hint">
          Click any route card to inspect its weather checkpoints on the map.
        </span>
      </div>

      <div className="route-cards-grid">
        {routes.map((route) => {
          const isRecommended = route.route_index === recommendedIndex
          const isSelected = route.route_index === selectedRouteIndex
          const color = getRouteColor(route.route_index)
          const risk = route.weather_risk || {}
          const hasForecasts = (risk.checkpoints_evaluated || 0) > 0
          const riskVariant = getRiskVariant(risk.risk_level, hasForecasts)
          const hasFreezing = routeHasFreezingWarning(route)

          return (
            <button
              key={route.route_index}
              type="button"
              className={`route-card ${isSelected ? 'selected' : ''} ${
                isRecommended ? 'recommended' : ''
              }`}
              onClick={() => onSelectRoute(route.route_index)}
            >
              <div className="route-card-top">
                <div className="route-title-wrap">
                  <span
                    className="route-color-swatch"
                    style={{ backgroundColor: color }}
                  />
                  <span className="route-name">{route.label}</span>
                </div>

                <div className="route-badges">
                  {isRecommended && (
                    <span className="recommended-pill">Recommended</span>
                  )}
                  <span className={`risk-badge ${riskVariant}`}>
                    {hasForecasts
                      ? `${risk.risk_level} (${risk.risk_score})`
                      : 'Weather Unavailable'}
                  </span>
                </div>
              </div>

              <div className="route-metrics">
                <div>
                  <span className="metric-label">Distance</span>
                  <strong className="metric-value">
                    {route.distance_miles} mi
                  </strong>
                </div>
                <div>
                  <span className="metric-label">Duration</span>
                  <strong className="metric-value">
                    {route.duration_minutes} min
                  </strong>
                </div>
                <div>
                  <span className="metric-label">Est. Arrival</span>
                  <strong className="metric-value">
                    {formatDateTime(route.estimated_arrival)}
                  </strong>
                </div>
              </div>

              {risk.no_travel_miles > 0 || risk.risk_level === 'No Travel' ? (
                <div className="card-no-travel-tag">
                  No Travel Condition ({risk.no_travel_miles} mi) — Unsafe
                </div>
              ) : null}

              {hasForecasts && (
                <div className="card-risk-miles">
                  <span>Severe: {risk.severe_miles ?? 0} mi</span>
                  <span>High: {risk.high_miles ?? 0} mi</span>
                  <span>
                    Mod: {risk.risk_miles?.moderate ?? 0} mi
                  </span>
                </div>
              )}

              {hasFreezing && (
                <div className="card-ice-tag">
                  Freezing / Black Ice Risk Detected
                </div>
              )}

              {risk.dominant_hazards?.length > 0 ? (
                <ul className="card-hazards">
                  {risk.dominant_hazards.map((hazard) => (
                    <li key={hazard}>{hazard}</li>
                  ))}
                </ul>
              ) : (
                <p className="card-no-hazards">
                  {hasForecasts
                    ? 'No significant weather hazards detected along checkpoints.'
                    : 'Weather forecast unavailable for checkpoints.'}
                </p>
              )}
            </button>
          )
        })}
      </div>

      <p className="risk-disclaimer">
        Note: Weather risk scores are forecast-based estimates
        {routeData.weather_providers?.length
          ? ` (Data: ${routeData.weather_providers.join(' & ')})`
          : ''}
        {' '}and do not guarantee road safety. Always verify live road conditions,
        bridge weight limits, and local weather advisories.
      </p>
    </section>
  )
}
