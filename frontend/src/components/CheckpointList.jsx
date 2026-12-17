import {
  formatDateTime,
  formatTemp,
  formatVisibility,
  formatWind,
  getRiskVariant,
  isCheckpointFreezing,
} from '../utils/weatherFormatters'

export default function CheckpointList({ route, intervalMiles }) {
  if (!route) return null
  const checkpoints = route.weather_checkpoints || []

  return (
    <section className="checkpoints-section" aria-label="Weather Checkpoints">
      <div className="checkpoints-header">
        <div>
          <h3>
            Weather Checkpoints — {route.label}
          </h3>
          <p>
            Sampled every {intervalMiles} miles ({checkpoints.length}{' '}
            checkpoints)
          </p>
        </div>
      </div>

      <div className="checkpoints-table-wrap">
        <table className="checkpoints-table">
          <thead>
            <tr>
              <th>#</th>
              <th>Mile</th>
              <th>ETA</th>
              <th>Temp</th>
              <th>Precip / Snow</th>
              <th>Visibility</th>
              <th>Wind / Gusts</th>
              <th>Risk</th>
            </tr>
          </thead>
          <tbody>
            {checkpoints.map((cp) => {
              const variant = getRiskVariant(
                cp.risk_level,
                cp.forecast_available
              )
              const freezing = isCheckpointFreezing(cp)
              const f = cp.forecast

              return (
                <tr key={cp.checkpoint_index}>
                  <td>{cp.checkpoint_index}</td>
                  <td>{cp.distance_from_start_miles} mi</td>
                  <td>{formatDateTime(cp.eta)}</td>
                  <td>
                    {f ? (
                      <span className={freezing ? 'temp-freezing' : ''}>
                        {formatTemp(f.temperature_c)}
                        {freezing && ' (Ice)'}
                      </span>
                    ) : (
                      'N/A'
                    )}
                  </td>
                  <td>
                    {f
                      ? `${f.precipitation_mm ?? 'N/A'} mm / ${
                          f.snowfall_cm ?? 'N/A'
                        } cm`
                      : 'N/A'}
                  </td>
                  <td>{f ? formatVisibility(f.visibility_m) : 'N/A'}</td>
                  <td>
                    {f
                      ? `${formatWind(f.wind_speed_kmh)} / ${formatWind(
                          f.wind_gusts_kmh
                        )}`
                      : 'N/A'}
                  </td>
                  <td>
                    <span className={`risk-badge ${variant}`}>
                      {cp.forecast_available
                        ? `${cp.risk_level} (${cp.risk_score})`
                        : 'Unavailable'}
                    </span>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </section>
  )
}
