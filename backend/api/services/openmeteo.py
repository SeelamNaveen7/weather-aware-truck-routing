from datetime import datetime, timezone
import json
import socket
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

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


class OpenMeteoError(Exception):
    """Base exception for Open-Meteo forecast retrieval failures."""


class OpenMeteoTimeoutError(OpenMeteoError):
    """Raised when an Open-Meteo request times out."""


def _parse_utc_timestamp(time_str):
    """Parse an Open-Meteo ISO-8601 UTC timestamp string into an aware datetime."""
    dt = datetime.fromisoformat(time_str)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)

from functools import lru_cache
from time import time


def _fetch_forecast_batch(coords, base_url, timeout):
    return _cached_forecast_batch(
        tuple(tuple(c) for c in coords),
        base_url,
        timeout,
        int(time() // 600)
    )


@lru_cache(maxsize=128)
def _cached_forecast_batch(coords, base_url, timeout, cache_slot):
    """Fetch Open-Meteo hourly forecasts for a batch of (lat, lng) tuples."""
    latitudes = ','.join(f'{lat:.6f}' for lat, _ in coords)
    longitudes = ','.join(f'{lng:.6f}' for _, lng in coords)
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
    request = urllib.request.Request(url, headers={'Accept': 'application/json'}, method='GET')

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        error_body = exc.read().decode('utf-8', errors='replace')
        print(f'Open-Meteo HTTP {exc.code}: {error_body}', flush=True)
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
            raise OpenMeteoError(str(payload.get('reason') or 'Open-Meteo rejected request.'))
        return [payload]
    if isinstance(payload, list):
        return payload
    raise OpenMeteoError('Unexpected response format from Open-Meteo.')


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
        return None, 'ETA falls outside Open-Meteo 16-day forecast window.'

    def _value_at(key):
        series = hourly.get(key)
        if not isinstance(series, list) or best_index >= len(series):
            return None
        val = series[best_index]
        return float(val) if val is not None else None

    forecast = {
        'forecast_time': _parse_utc_timestamp(times[best_index]).isoformat(),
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
    Batch-fetch hourly weather forecasts from Open-Meteo for a list of
    checkpoints (each having 'lat', 'lng', and 'eta').
    Returns a list of (forecast_dict_or_none, note_or_none) matching checkpoints order.
    """
    if not checkpoints:
        return []

    base_url = getattr(settings, 'OPENMETEO_BASE_URL', 'https://api.open-meteo.com').rstrip('/')
    timeout = int(getattr(settings, 'OPENMETEO_TIMEOUT_SECONDS', 10))

    results = []
    for start in range(0, len(checkpoints), MAX_BATCH_COORDINATES):
        chunk = checkpoints[start : start + MAX_BATCH_COORDINATES]
        coords = [(cp['lat'], cp['lng']) for cp in chunk]
        batch_data = _fetch_forecast_batch(coords, base_url=base_url, timeout=timeout)

        for idx, cp in enumerate(chunk):
            loc_data = batch_data[idx] if idx < len(batch_data) else {}
            forecast, note = _extract_forecast_at_eta(loc_data, cp['eta'])
            results.append((forecast, note))

    return results
