export const ROUTE_COLORS = ['#2563eb', '#7c3aed', '#0d9488']

export function getRouteColor(routeIndex) {
  return ROUTE_COLORS[(routeIndex - 1) % ROUTE_COLORS.length] || '#2563eb'
}

export function getRiskVariant(riskLevel, forecastAvailable = true) {
  if (!forecastAvailable || !riskLevel || riskLevel === 'Unknown') {
    return 'unavailable'
  }
  const normalized = riskLevel.toLowerCase()
  if (normalized.includes('no travel')) return 'no-travel'
  if (normalized.includes('severe')) return 'severe'
  if (normalized.includes('high')) return 'high'
  if (normalized.includes('moderate')) return 'moderate'
  if (normalized.includes('low')) return 'low'
  return 'unavailable'
}

export function isCheckpointFreezing(checkpoint) {
  if (!checkpoint) return false
  const temp = checkpoint.forecast?.temperature_c
  if (typeof temp === 'number' && temp <= 0) {
    return true
  }
  const factors = checkpoint.risk_factors || []
  return factors.some((factor) => {
    const lower = factor.toLowerCase()
    return (
      lower.includes('freezing') ||
      lower.includes('black ice') ||
      lower.includes('snowfall')
    )
  })
}

export function routeHasFreezingWarning(route) {
  const checkpoints = route?.weather_checkpoints || []
  if (checkpoints.some(isCheckpointFreezing)) {
    return true
  }
  const hazards = route?.weather_risk?.dominant_hazards || []
  return hazards.some((hazard) => {
    const lower = hazard.toLowerCase()
    return (
      lower.includes('freezing') ||
      lower.includes('black ice') ||
      lower.includes('snowfall')
    )
  })
}

export function formatDateTime(isoString) {
  if (!isoString) return 'N/A'
  const date = new Date(isoString)
  if (Number.isNaN(date.getTime())) return isoString
  return new Intl.DateTimeFormat(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    timeZoneName: 'short',
  }).format(date)
}

export function formatTemp(celsius) {
  if (typeof celsius !== 'number') return 'N/A'
  const fahrenheit = (celsius * 9) / 5 + 32
  return `${celsius.toFixed(1)} °C (${fahrenheit.toFixed(1)} °F)`
}

export function formatVisibility(meters) {
  if (typeof meters !== 'number') return 'N/A'
  if (meters >= 1000) {
    return `${(meters / 1000).toFixed(1)} km`
  }
  return `${Math.round(meters)} m`
}

export function formatWind(kmh) {
  if (typeof kmh !== 'number') return 'N/A'
  const mph = kmh * 0.621371
  return `${kmh.toFixed(1)} km/h (${mph.toFixed(1)} mph)`
}

export function parseLocationInput(rawValue) {
  const trimmed = rawValue.trim()
  const coordMatch = trimmed.match(
    /^(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)$/
  )
  if (coordMatch) {
    const lat = Number(coordMatch[1])
    const lng = Number(coordMatch[2])
    if (
      Number.isFinite(lat) &&
      Number.isFinite(lng) &&
      lat >= -90 &&
      lat <= 90 &&
      lng >= -180 &&
      lng <= 180
    ) {
      return { lat, lng }
    }
  }
  return trimmed
}

export function getDefaultDepartureValues() {
  const target = new Date(Date.now() + 2 * 60 * 60 * 1000)
  target.setMinutes(0, 0, 0)
  const year = target.getFullYear()
  const month = String(target.getMonth() + 1).padStart(2, '0')
  const day = String(target.getDate()).padStart(2, '0')
  const hours = String(target.getHours()).padStart(2, '0')
  const minutes = String(target.getMinutes()).padStart(2, '0')
  return {
    departureDate: `${year}-${month}-${day}`,
    departureTime: `${hours}:${minutes}`,
  }
}
