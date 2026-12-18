import {
  formatDateTime,
  formatTemp,
  formatVisibility,
  formatWind,
  getRiskVariant,
} from '../utils/weatherFormatters'

function summarizeFrame(frame) {
  const points = frame?.points || []
  const available = points.filter(
    (pt) => pt.forecast_available && pt.forecast
  )

  if (available.length === 0) {
    return {
      availableCount: 0,
      totalCount: points.length,
      peakRiskScore: null,
      peakRiskLevel: 'Unknown',
      tempRange: 'N/A',
      maxPrecip: 'N/A',
      maxSnow: 'N/A',
      minVisibility: 'N/A',
      maxWind: 'N/A',
      maxGust: 'N/A',
    }
  }

  const peakPoint = available.reduce((best, cur) =>
    (cur.risk_score ?? 0) > (best.risk_score ?? 0) ? cur : best
  )

  const temps = available
    .map((pt) => pt.forecast.temperature_c)
    .filter((v) => typeof v === 'number')
  const precips = available
    .map((pt) => pt.forecast.precipitation_mm)
    .filter((v) => typeof v === 'number')
  const snows = available
    .map((pt) => pt.forecast.snowfall_cm)
    .filter((v) => typeof v === 'number')
  const visList = available
    .map((pt) => pt.forecast.visibility_m)
    .filter((v) => typeof v === 'number')
  const winds = available
    .map((pt) => pt.forecast.wind_speed_kmh)
    .filter((v) => typeof v === 'number')
  const gusts = available
    .map((pt) => pt.forecast.wind_gusts_kmh)
    .filter((v) => typeof v === 'number')

  const tempRange =
    temps.length > 0
      ? `${Math.min(...temps).toFixed(1)} to ${Math.max(...temps).toFixed(1)} °C`
      : 'N/A'

  return {
    availableCount: available.length,
    totalCount: points.length,
    peakRiskScore: peakPoint.risk_score,
    peakRiskLevel: peakPoint.risk_level,
    tempRange,
    maxPrecip:
      precips.length > 0 ? `${Math.max(...precips).toFixed(1)} mm` : 'N/A',
    maxSnow: snows.length > 0 ? `${Math.max(...snows).toFixed(1)} cm` : 'N/A',
    minVisibility:
      visList.length > 0 ? formatVisibility(Math.min(...visList)) : 'N/A',
    maxWind: winds.length > 0 ? formatWind(Math.max(...winds)) : 'N/A',
    maxGust: gusts.length > 0 ? formatWind(Math.max(...gusts)) : 'N/A',
    sampleTemp:
      temps.length > 0 ? formatTemp(Math.min(...temps)) : 'N/A',
  }
}

export default function ForecastSliderBar({
  heatmapData,
  forecastHour,
  onForecastHourChange,
  showHeatmap,
  onToggleHeatmap,
  isLoading,
  error,
}) {
  if (!isLoading && !heatmapData && !error) {
    return null
  }

  const frames = heatmapData?.frames || []
  const activeFrame =
    frames.find((frame) => frame.offset_hours === forecastHour) ||
    frames[forecastHour] ||
    null
  const summary = summarizeFrame(activeFrame)
  const hasAvailable = summary.availableCount > 0
  const riskVariant = getRiskVariant(summary.peakRiskLevel, hasAvailable)

  return (
    <section
      className="heatmap-controls-card"
      aria-label="0 to 48 Hour Weather Forecast Heatmap Controls"
    >
      <div className="heatmap-controls-top">
        <div>
          <h3>0–48 Hour Regional Weather Heatmap</h3>
          <p className="heatmap-subtitle">
            {activeFrame
              ? `Target time: ${formatDateTime(activeFrame.timestamp)} (+${forecastHour}h from departure) · Matched to nearest hourly ${
                  heatmapData?.weather_providers?.length
                    ? heatmapData.weather_providers.join(' / ')
                    : 'weather'
                } forecast`
              : 'Slide to inspect regional weather risks over the next 48 hours.'}
          </p>
        </div>

        <label className="heatmap-toggle">
          <input
            type="checkbox"
            checked={showHeatmap}
            onChange={(e) => onToggleHeatmap(e.target.checked)}
            disabled={isLoading || !heatmapData}
          />
          <span>{showHeatmap ? 'Heatmap Visible' : 'Heatmap Hidden'}</span>
        </label>
      </div>

      {isLoading && (
        <div className="heatmap-status-note" role="status">
          Loading 0–48 hour regional Open-Meteo heatmap grid...
        </div>
      )}

      {error && (
        <div className="weather-alert unavailable" role="alert">
          <strong>Weather Heatmap Unavailable:</strong> {error}
        </div>
      )}

      {heatmapData && activeFrame && (
        <>
          {heatmapData.heatmap_status === 'unavailable' && (
            <div className="weather-alert unavailable" role="status">
              <strong>Forecast Unavailable:</strong>{' '}
              {heatmapData.heatmap_warning ||
                'Forecast data is unavailable for this time window (not low risk).'}
            </div>
          )}

          <div className="slider-row">
            <button
              type="button"
              className="slider-step-btn"
              onClick={() =>
                onForecastHourChange(Math.max(0, forecastHour - 1))
              }
              disabled={forecastHour <= 0}
            >
              -1h
            </button>

            <input
              type="range"
              min={0}
              max={48}
              step={1}
              value={forecastHour}
              onChange={(e) => onForecastHourChange(Number(e.target.value))}
              className="forecast-range-slider"
              aria-label="Forecast hour offset (0 to 48 hours)"
            />

            <button
              type="button"
              className="slider-step-btn"
              onClick={() =>
                onForecastHourChange(Math.min(48, forecastHour + 1))
              }
              disabled={forecastHour >= 48}
            >
              +1h
            </button>

            <button
              type="button"
              className="slider-step-btn"
              onClick={() => onForecastHourChange(0)}
              disabled={forecastHour === 0}
            >
              0h
            </button>

            <span className="slider-hour-badge">+{forecastHour}h</span>
          </div>

          <div className="slider-ticks">
            <span>0h (Departure)</span>
            <span>+12h</span>
            <span>+24h</span>
            <span>+36h</span>
            <span>+48h</span>
          </div>

          <div className="heatmap-metrics-strip">
            <div>
              <span className="metric-label">Regional Peak Risk</span>
              <span className={`risk-badge ${riskVariant}`}>
                {hasAvailable
                  ? `${summary.peakRiskLevel} (${summary.peakRiskScore})`
                  : 'Forecast Unavailable'}
              </span>
            </div>
            <div>
              <span className="metric-label">Temp Range</span>
              <strong>{summary.tempRange}</strong>
            </div>
            <div>
              <span className="metric-label">Max Precip / Snow</span>
              <strong>
                {summary.maxPrecip} / {summary.maxSnow}
              </strong>
            </div>
            <div>
              <span className="metric-label">Min Visibility</span>
              <strong>{summary.minVisibility}</strong>
            </div>
            <div>
              <span className="metric-label">Max Wind / Gusts</span>
              <strong>
                {summary.maxWind} / {summary.maxGust}
              </strong>
            </div>
          </div>
        </>
      )}
    </section>
  )
}
