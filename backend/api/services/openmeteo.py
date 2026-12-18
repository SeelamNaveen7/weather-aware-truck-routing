from datetime import datetime, timezone
import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.core.cache import cache

from .metnorway import MetNorwayError, fetch_metnorway_batch

HOURLY_VARIABLES = (
    'temperature_2m',
    'rain',
    'precipitation',
    'snowfall',
    'visibility',
    'wind_speed_10m',
    'wind_gusts_10m',
)
MAX_BATCH_COORDINATES = 25
MAX_FORECAST_DIFF_SECONDS = 5400  # 90 minutes
CELL_PRECISION_DECIMALS = 2  # ~1.1 km grid cell deduplication
MAX_RETRY_AFTER_SECONDS = 2.0
OPENMETEO_COOLDOWN_KEY = 'weather:openmeteo:cooldown'


class OpenMeteoError(Exception):
    """Base exception for weather forecast retrieval failures."""


class OpenMeteoTimeoutError(OpenMeteoError):
    """Raised when upstream weather forecast requests time out."""


class OpenMeteoRateLimitError(OpenMeteoError):
    """Raised when Open-Meteo rejects a request with HTTP 429."""


def _parse_utc_timestamp(time_str):
    """Parse an ISO-8601 UTC timestamp string into an aware datetime."""
    dt = datetime.fromisoformat(time_str)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _snap_coord(lat, lng):
    """Snap coordinates to a ~0.01 deg (~1.1 km) weather cell for deduplication."""
    return (round(float(lat), CELL_PRECISION_DECIMALS), round(float(lng), CELL_PRECISION_DECIMALS))


def _cell_cache_key(base_url, snapped_lat, snapped_lng):
    """Build a Django cache key for a single weather grid cell."""
    return f'weather:cell:{base_url}:{snapped_lat:.2f}:{snapped_lng:.2f}'


def _parse_retry_after(http_error):
    """Parse numeric Retry-After header seconds if present."""
    try:
        raw = http_error.headers.get('Retry-After') if http_error.headers else None
        if raw is not None:
            return max(0.0, float(raw))
    except (TypeError, ValueError):
        pass
    return None


def _is_daily_quota_error(error_body):
    """Detect daily quota exhaustion so we do not waste retries."""
    lowered = (error_body or '').lower()
    return 'daily' in lowered or 'day' in lowered and 'limit' in lowered


def _request_openmeteo_batch(coords, base_url, timeout):
    """Execute a single Open-Meteo HTTP batch request with bounded 429 retry."""
    latitudes = ','.join(f'{lat:.4f}' for lat, _ in coords)
    longitudes = ','.join(f'{lng:.4f}' for _, lng in coords)
    query = urllib.parse.urlencode(
        {
            'latitude': latitudes,
            'longitude': longitudes,
            'hourly': ','.join(HOURLY_VARIABLES),
            'timezone': 'UTC',
            'forecast_days': 3,
        }
    )
    url = f'{base_url}/v1/forecast?{query}'

    for attempt in range(2):
        request = urllib.request.Request(url, headers={'Accept': 'application/json'}, method='GET')
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode('utf-8'))
            break
        except urllib.error.HTTPError as exc:
            error_body = exc.read().decode('utf-8', errors='replace')
            if exc.code == 429:
                cooldown = int(getattr(settings, 'WEATHER_OPENMETEO_COOLDOWN_SECONDS', 300))
                if _is_daily_quota_error(error_body):
                    cache.set(OPENMETEO_COOLDOWN_KEY, True, cooldown)
                    raise OpenMeteoRateLimitError(
                        'Open-Meteo daily request quota exceeded.'
                    ) from exc
                if attempt == 0:
                    retry_after = _parse_retry_after(exc)
                    wait_seconds = retry_after if retry_after is not None else 1.0
                    if wait_seconds <= MAX_RETRY_AFTER_SECONDS:
                        time.sleep(wait_seconds)
                        continue
                cache.set(OPENMETEO_COOLDOWN_KEY, True, cooldown)
                raise OpenMeteoRateLimitError('Open-Meteo rate limit exceeded (HTTP 429).') from exc
            raise OpenMeteoError(f'Open-Meteo returned HTTP {exc.code}.') from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
            reason = getattr(exc, 'reason', exc)
            if isinstance(reason, (TimeoutError, socket.timeout)) or 'timed out' in str(reason).lower():
                raise OpenMeteoTimeoutError('Open-Meteo forecast request timed out.') from exc
            raise OpenMeteoError('Unable to reach Open-Meteo forecast service.') from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise OpenMeteoError('Received invalid JSON from Open-Meteo.') from exc

    if isinstance(payload, dict):
        if payload.get('error'):
            reason = str(payload.get('reason') or 'Open-Meteo rejected request.')
            if 'limit' in reason.lower():
                cooldown = int(getattr(settings, 'WEATHER_OPENMETEO_COOLDOWN_SECONDS', 300))
                cache.set(OPENMETEO_COOLDOWN_KEY, True, cooldown)
                raise OpenMeteoRateLimitError(reason)
            raise OpenMeteoError(reason)
        items = [payload]
    elif isinstance(payload, list):
        items = payload
    else:
        raise OpenMeteoError('Unexpected response format from Open-Meteo.')

    for item in items:
        if isinstance(item, dict) and 'provider' not in item:
            item['provider'] = 'Open-Meteo'
    return items


def _fetch_forecast_batch(coords, base_url, timeout):
    """
    Fetch weather forecasts for coords using per-cell spatial deduplication,
    Django cache, Open-Meteo primary batching, and automatic MET Norway fallback.
    """
    if not coords:
        return []

    cache_ttl = int(getattr(settings, 'WEATHER_CACHE_TTL_SECONDS', 1800))
    snapped_per_input = [_snap_coord(lat, lng) for lat, lng in coords]

    cell_data_map = {}
    uncached_cells = []
    seen_uncached = set()

    for cell in snapped_per_input:
        if cell in cell_data_map or cell in seen_uncached:
            continue
        cached = cache.get(_cell_cache_key(base_url, cell[0], cell[1]))
        if cached is not None:
            cell_data_map[cell] = cached
        else:
            seen_uncached.add(cell)
            uncached_cells.append(cell)

    if uncached_cells:
        fetched_items = None
        openmeteo_err = None

        if not cache.get(OPENMETEO_COOLDOWN_KEY):
            try:
                fetched_items = []
                for start in range(0, len(uncached_cells), MAX_BATCH_COORDINATES):
                    chunk = uncached_cells[start : start + MAX_BATCH_COORDINATES]
                    fetched_items.extend(_request_openmeteo_batch(chunk, base_url, timeout))
            except OpenMeteoError as exc:
                openmeteo_err = exc
                fetched_items = None
        else:
            openmeteo_err = OpenMeteoRateLimitError('Open-Meteo in rate-limit cooldown.')

        if fetched_items is None:
            try:
                fetched_items = fetch_metnorway_batch(uncached_cells)
            except MetNorwayError as met_exc:
                if isinstance(openmeteo_err, OpenMeteoTimeoutError) and 'timed out' in str(met_exc).lower():
                    raise OpenMeteoTimeoutError(
                        f'{openmeteo_err} Fallback failed: {met_exc}'
                    ) from met_exc
                if isinstance(openmeteo_err, OpenMeteoTimeoutError):
                    raise OpenMeteoTimeoutError(
                        f'{openmeteo_err} Fallback failed: {met_exc}'
                    ) from met_exc
                raise OpenMeteoError(
                    f'{openmeteo_err} Fallback failed: {met_exc}'
                ) from met_exc

        for idx, cell in enumerate(uncached_cells):
            item = fetched_items[idx] if idx < len(fetched_items) else {}
            if isinstance(item, dict) and item.get('hourly') and 'error' not in item:
                cache.set(_cell_cache_key(base_url, cell[0], cell[1]), item, cache_ttl)
            cell_data_map[cell] = item

    return [cell_data_map[cell] for cell in snapped_per_input]


def _extract_forecast_at_eta(location_data, eta):
    """Find the closest hourly forecast matching eta within MAX_FORECAST_DIFF_SECONDS."""
    hourly = location_data.get('hourly') if isinstance(location_data, dict) else None
    if not isinstance(hourly, dict):
        return None, 'Missing hourly forecast data.'

    times = hourly.get('time') or []
    if not times:
        return None, 'No forecast timestamps returned.'

    target_utc = eta.astimezone(timezone.utc) if eta.tzinfo else eta.replace(tzinfo=timezone.utc)
    best_index = None
    best_diff = None

    for idx, time_str in enumerate(times):
        try:
            slot_dt = _parse_utc_timestamp(time_str)
        except ValueError:
            continue
        diff = abs((slot_dt - target_utc).total_seconds())
        if best_diff is None or diff < best_diff:
            best_diff = diff
            best_index = idx

    if best_index is None or best_diff is None or best_diff > MAX_FORECAST_DIFF_SECONDS:
        return None, 'ETA falls outside forecast window.'

    def _value_at(key):
        series = hourly.get(key)
        if not isinstance(series, list) or best_index >= len(series):
            return None
        val = series[best_index]
        return float(val) if val is not None else None

    forecast = {
        'forecast_time': _parse_utc_timestamp(times[best_index]).isoformat(),
        'provider': location_data.get('provider', 'Open-Meteo'),
        'temperature_c': _value_at('temperature_2m'),
        'rain_mm': _value_at('rain'),
        'precipitation_mm': _value_at('precipitation'),
        'snowfall_cm': _value_at('snowfall'),
        'visibility_m': _value_at('visibility'),
        'wind_speed_kmh': _value_at('wind_speed_10m'),
        'wind_gusts_kmh': _value_at('wind_gusts_10m'),
    }

    has_any_metric = any(
        forecast[key] is not None
        for key in (
            'temperature_c',
            'rain_mm',
            'precipitation_mm',
            'snowfall_cm',
            'visibility_m',
            'wind_speed_kmh',
            'wind_gusts_kmh',
        )
    )
    if not has_any_metric:
        return None, 'All weather variables were null for this ETA.'

    return forecast, None


def fetch_forecasts_for_checkpoints(checkpoints):
    """
    Batch-fetch hourly weather forecasts for a list of checkpoints
    (each having 'lat', 'lng', and 'eta'), deduplicating overlapping cells.
    Returns a list of (forecast_dict_or_none, note_or_none) matching checkpoints order.
    """
    if not checkpoints:
        return []

    base_url = getattr(settings, 'OPENMETEO_BASE_URL', 'https://api.open-meteo.com').rstrip('/')
    timeout = int(getattr(settings, 'OPENMETEO_TIMEOUT_SECONDS', 10))

    coords = [(cp['lat'], cp['lng']) for cp in checkpoints]
    batch_data = _fetch_forecast_batch(coords, base_url=base_url, timeout=timeout)

    results = []
    for idx, cp in enumerate(checkpoints):
        loc_data = batch_data[idx] if idx < len(batch_data) else {}
        forecast, note = _extract_forecast_at_eta(loc_data, cp['eta'])
        results.append((forecast, note))

    return results
