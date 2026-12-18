from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

MS_TO_KMH = 3.6
MAX_RETRY_AFTER_SECONDS = 2.0


class MetNorwayError(Exception):
    """Raised when MET Norway forecast retrieval fails."""


def _parse_retry_after(http_error):
    """Parse Retry-After header as seconds if numeric, otherwise None."""
    try:
        raw = http_error.headers.get('Retry-After') if http_error.headers else None
        if raw is not None:
            return max(0.0, float(raw))
    except (TypeError, ValueError):
        pass
    return None


def _convert_met_timeseries_to_hourly(payload):
    """
    Convert MET Norway Locationforecast 2.0 GeoJSON timeseries into the
    normalized hourly dictionary structure expected by _extract_forecast_at_eta.
    Never invents missing values.
    """
    properties = payload.get('properties') if isinstance(payload, dict) else None
    timeseries = properties.get('timeseries') if isinstance(properties, dict) else None
    if not isinstance(timeseries, list) or not timeseries:
        raise MetNorwayError('MET Norway response did not include timeseries data.')

    times = []
    temps = []
    rains = []
    precips = []
    snows = []
    visibilities = []
    winds = []
    gusts = []

    for entry in timeseries:
        time_str = entry.get('time')
        data = entry.get('data') or {}
        instant = (data.get('instant') or {}).get('details') or {}
        if not time_str:
            continue

        # Normalize trailing 'Z' to '+00:00' for Python <3.11 compatibility & consistency
        normalized_time = time_str.replace('Z', '+00:00')
        times.append(normalized_time)

        temp_c = instant.get('air_temperature')
        temps.append(float(temp_c) if temp_c is not None else None)

        wind_ms = instant.get('wind_speed')
        winds.append(round(float(wind_ms) * MS_TO_KMH, 2) if wind_ms is not None else None)

        gust_ms = instant.get('wind_speed_of_gust')
        gusts.append(round(float(gust_ms) * MS_TO_KMH, 2) if gust_ms is not None else None)

        # MET Norway Locationforecast 2.0 does not provide visibility; keep None.
        visibilities.append(None)

        next_1h = data.get('next_1_hours')
        if isinstance(next_1h, dict):
            precip_mm = (next_1h.get('details') or {}).get('precipitation_amount')
            symbol = str((next_1h.get('summary') or {}).get('symbol_code') or '').lower()
            if precip_mm is not None:
                precip_val = float(precip_mm)
                precips.append(precip_val)
                if 'snow' in symbol:
                    snows.append(round(precip_val, 3))
                    rains.append(0.0)
                elif 'sleet' in symbol:
                    snows.append(round(precip_val * 0.5, 3))
                    rains.append(round(precip_val * 0.5, 3))
                else:
                    rains.append(precip_val)
                    snows.append(0.0)
            else:
                precips.append(None)
                rains.append(None)
                snows.append(None)
        else:
            precips.append(None)
            rains.append(None)
            snows.append(None)

    return {
        'provider': 'MET Norway',
        'hourly': {
            'time': times,
            'temperature_2m': temps,
            'rain': rains,
            'precipitation': precips,
            'snowfall': snows,
            'visibility': visibilities,
            'wind_speed_10m': winds,
            'wind_gusts_10m': gusts,
        },
    }


def fetch_metnorway_location(lat, lng, base_url, user_agent, timeout):
    """Fetch and normalize a single coordinate's forecast from MET Norway."""
    query = urllib.parse.urlencode({'lat': f'{lat:.4f}', 'lon': f'{lng:.4f}'})
    url = f'{base_url}/complete?{query}'
    headers = {
        'User-Agent': user_agent,
        'Accept': 'application/json',
    }

    for attempt in range(2):
        request = urllib.request.Request(url, headers=headers, method='GET')
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode('utf-8'))
            return _convert_met_timeseries_to_hourly(payload)
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt == 0:
                retry_after = _parse_retry_after(exc)
                if retry_after is not None and retry_after <= MAX_RETRY_AFTER_SECONDS:
                    time.sleep(retry_after)
                    continue
            raise MetNorwayError(f'MET Norway returned HTTP {exc.code}.') from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
            reason = getattr(exc, 'reason', exc)
            if isinstance(reason, (TimeoutError, socket.timeout)) or 'timed out' in str(reason).lower():
                raise MetNorwayError('MET Norway forecast request timed out.') from exc
            raise MetNorwayError('Unable to reach MET Norway forecast service.') from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MetNorwayError('Received invalid JSON from MET Norway.') from exc


def fetch_metnorway_batch(coords):
    """
    Fetch forecasts for a list of unique (lat, lng) coordinates from MET Norway
    using bounded concurrency and timeouts.
    """
    if not coords:
        return []

    base_url = getattr(
        settings,
        'METNORWAY_BASE_URL',
        'https://api.met.no/weatherapi/locationforecast/2.0',
    ).rstrip('/')
    user_agent = getattr(
        settings,
        'METNORWAY_USER_AGENT',
        'WeatherAwareTruckRouting/1.0 (https://github.com/SeelamNaveen7/weather-aware-truck-routing)',
    )
    timeout = int(getattr(settings, 'METNORWAY_TIMEOUT_SECONDS', 8))
    max_workers = max(1, min(int(getattr(settings, 'METNORWAY_MAX_WORKERS', 4)), len(coords)))

    results = [None] * len(coords)
    errors = []

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_map = {
            executor.submit(fetch_metnorway_location, lat, lng, base_url, user_agent, timeout): idx
            for idx, (lat, lng) in enumerate(coords)
        }
        for future in as_completed(future_map):
            idx = future_map[future]
            try:
                results[idx] = future.result()
            except MetNorwayError as exc:
                errors.append(str(exc))
                results[idx] = {'provider': 'MET Norway', 'hourly': {}, 'error': str(exc)}

    if all('error' in (item or {}) for item in results):
        raise MetNorwayError(errors[0] if errors else 'MET Norway forecast retrieval failed.')

    return results
