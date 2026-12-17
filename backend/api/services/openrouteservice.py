from datetime import timedelta
import json
import socket
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

METERS_PER_MILE = 1609.344
TARGET_ALTERNATIVE_ROUTES = 3
TELANGANA_LOCALITIES = {
    'adilabad',
    'hyderabad',
    'jagtial',
    'kamareddy',
    'karimnagar',
    'khammam',
    'mahabubnagar',
    'mancherial',
    'medak',
    'miryalaguda',
    'nalgonda',
    'nizamabad',
    'ramagundam',
    'rangareddy',
    'sangareddy',
    'secunderabad',
    'siddipet',
    'suryapet',
    'vikarabad',
    'warangal',
}


def _normalize_pelias_label(properties, fallback):
    """Correct known outdated Pelias/Who's On First administrative region labels."""
    label = str(properties.get('label') or fallback)
    country = str(properties.get('country_a') or properties.get('country') or '').casefold()
    region = str(properties.get('region_a') or properties.get('region') or '').casefold()
    place_candidates = {
        str(properties.get(key) or '').strip().casefold()
        for key in ('locality', 'county', 'name')
        if properties.get(key)
    }

    if country in ('ind', 'india') and region in ('ap', 'andhra pradesh'):
        if place_candidates & TELANGANA_LOCALITIES:
            label = label.replace(', AP, India', ', Telangana, India').replace(
                ', Andhra Pradesh, India', ', Telangana, India'
            )

    return label


class RoutingServiceError(Exception):
    """Base exception for routing failures."""


class RoutingConfigurationError(RoutingServiceError):
    """Raised when required backend routing configuration (such as API key) is missing."""


class LocationNotFoundError(RoutingServiceError):
    """Raised when geocoding finds no matching coordinates for an address or place."""


class RouteNotFoundError(RoutingServiceError):
    """Raised when OpenRouteService cannot find any drivable truck route."""


class OpenRouteServiceTimeoutError(RoutingServiceError):
    """Raised when an upstream OpenRouteService request times out."""


class OpenRouteServiceError(RoutingServiceError):
    """Raised when OpenRouteService returns an error or unreachable/invalid response."""


def _perform_json_request(url, api_key, method='GET', payload=None, timeout=10):
    """Send an HTTP request to OpenRouteService and return parsed JSON."""
    headers = {
        'Authorization': api_key,
        'Accept': 'application/json, application/geo+json',
    }
    body = None
    if payload is not None:
        body = json.dumps(payload).encode('utf-8')
        headers['Content-Type'] = 'application/json; charset=utf-8'

    request = urllib.request.Request(url, data=body, headers=headers, method=method)

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw_text = response.read().decode('utf-8')
            return json.loads(raw_text)
    except urllib.error.HTTPError as exc:
        error_detail = _extract_ors_error_message(exc)
        raise OpenRouteServiceHttpError(exc.code, error_detail) from exc
    except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
        reason = getattr(exc, 'reason', exc)
        if isinstance(reason, (TimeoutError, socket.timeout)) or 'timed out' in str(reason).lower():
            raise OpenRouteServiceTimeoutError(
                'OpenRouteService request timed out. Please try again.'
            ) from exc
        raise OpenRouteServiceError(
            'Unable to connect to OpenRouteService. Please check network connectivity.'
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise OpenRouteServiceError('Received invalid JSON from OpenRouteService.') from exc


class OpenRouteServiceHttpError(OpenRouteServiceError):
    """HTTP-level error returned by OpenRouteService."""

    def __init__(self, status_code, detail):
        self.status_code = status_code
        self.detail = detail
        super().__init__(f'OpenRouteService returned HTTP {status_code}: {detail}')


def _extract_ors_error_message(http_error):
    """Read a safe error message from an OpenRouteService HTTPError without exposing secrets."""
    try:
        raw_body = http_error.read().decode('utf-8', errors='replace')
        parsed = json.loads(raw_body)
        if isinstance(parsed, dict):
            err = parsed.get('error')
            if isinstance(err, dict) and err.get('message'):
                return str(err['message'])
            if isinstance(err, str):
                return err
            if parsed.get('message'):
                return str(parsed['message'])
    except (ValueError, OSError):
        pass
    return http_error.reason or 'Request rejected by OpenRouteService.'


def resolve_location(location, api_key, geocode_base_url, timeout):
    """
    Resolve an input location (coordinate dict or place string) into (lat, lng, label).
    """
    if isinstance(location, dict):
        lat = float(location['lat'])
        lng = float(location['lng'])
        return lat, lng, f'{lat:.5f}, {lng:.5f}'

    query = urllib.parse.urlencode({'text': location, 'size': 1})
    url = f'{geocode_base_url}/search?{query}'
    try:
        data = _perform_json_request(url, api_key=api_key, method='GET', timeout=timeout)
    except OpenRouteServiceHttpError as exc:
        if exc.status_code in (401, 403):
            raise OpenRouteServiceError(
                'OpenRouteService authentication failed. Verify OPENROUTESERVICE_API_KEY.'
            ) from exc
        raise OpenRouteServiceError(f'Location lookup failed: {exc.detail}') from exc

    features = data.get('features') or []
    if not features:
        raise LocationNotFoundError(f'Could not find coordinates for "{location}".')

    first = features[0]
    coords = (first.get('geometry') or {}).get('coordinates') or []
    if len(coords) < 2:
        raise OpenRouteServiceError('Geocoding response did not include valid coordinates.')

    lon, lat = float(coords[0]), float(coords[1])
    properties = first.get('properties') or {}
    label = _normalize_pelias_label(properties, location)
    return lat, lon, label


def _should_fallback_without_alternatives(http_error):
    """
    Detect OpenRouteService errors caused by the alternative-routes distance limit
    so longer truck trips can still return the primary route.
    """
    if http_error.status_code != 400:
        return False
    lowered = http_error.detail.lower()
    return (
        'alternative' in lowered
        or 'maximum' in lowered
        or 'distance' in lowered
    )


def _build_directions_payload(origin_lat, origin_lng, dest_lat, dest_lng, weight_metric_tons, include_alternatives):
    """Build the POST body for OpenRouteService driving-hgv GeoJSON directions."""
    payload = {
        'coordinates': [
            [origin_lng, origin_lat],
            [dest_lng, dest_lat],
        ],
        'options': {
            'profile_params': {
                'restrictions': {
                    'weight': round(weight_metric_tons, 2),
                }
            }
        },
    }
    if include_alternatives:
        payload['alternative_routes'] = {
            'target_count': TARGET_ALTERNATIVE_ROUTES,
            'weight_factor': 2,
            'share_factor': 0.6,
        }
    return payload


def _parse_route_features(features, departure_dt):
    """Convert ORS GeoJSON route features into clean, Leaflet-ready route dictionaries."""
    routes = []
    for index, feature in enumerate(features[:TARGET_ALTERNATIVE_ROUTES], start=1):
        geometry = feature.get('geometry') or {}
        raw_coords = geometry.get('coordinates') or []
        summary = (feature.get('properties') or {}).get('summary') or {}

        if not raw_coords:
            continue

        # ORS GeoJSON uses [lon, lat]; convert to [lat, lng] for Leaflet compatibility.
        lat_lng_coords = [[float(coord[1]), float(coord[0])] for coord in raw_coords if len(coord) >= 2]
        if not lat_lng_coords:
            continue

        distance_meters = float(summary.get('distance', 0.0))
        duration_seconds = float(summary.get('duration', 0.0))
        estimated_arrival = (departure_dt + timedelta(seconds=duration_seconds)).isoformat()

        routes.append(
            {
                'route_index': index,
                'label': 'Route 1 (Primary)' if index == 1 else f'Route {index} (Alternative)',
                'distance_meters': round(distance_meters, 1),
                'distance_miles': round(distance_meters / METERS_PER_MILE, 2),
                'duration_seconds': round(duration_seconds, 1),
                'duration_minutes': round(duration_seconds / 60.0, 1),
                'estimated_arrival': estimated_arrival,
                'coordinates': lat_lng_coords,
            }
        )

    return routes


def get_truck_routes(origin, destination, departure_dt, weight_metric_tons):
    """
    Resolve origin/destination and fetch up to three alternative HGV routes
    from OpenRouteService.
    """
    api_key = getattr(settings, 'OPENROUTESERVICE_API_KEY', '').strip()
    if not api_key:
        raise RoutingConfigurationError(
            'OPENROUTESERVICE_API_KEY is not configured in backend environment variables.'
        )

    base_url = getattr(
        settings,
        'OPENROUTESERVICE_BASE_URL',
        'https://api.heigit.org/openrouteservice',
    ).rstrip('/')
    geocode_base_url = getattr(
        settings,
        'OPENROUTESERVICE_GEOCODE_BASE_URL',
        'https://api.heigit.org/pelias/v1',
    ).rstrip('/')
    timeout = int(getattr(settings, 'OPENROUTESERVICE_TIMEOUT_SECONDS', 10))

    origin_lat, origin_lng, origin_label = resolve_location(
        origin, api_key, geocode_base_url, timeout
    )
    dest_lat, dest_lng, dest_label = resolve_location(
        destination, api_key, geocode_base_url, timeout
    )

    if abs(origin_lat - dest_lat) < 1e-5 and abs(origin_lng - dest_lng) < 1e-5:
        raise RouteNotFoundError('Resolved origin and destination point to the same location.')

    directions_url = f'{base_url}/v2/directions/driving-hgv/geojson'
    warning = None

    try:
        data = _perform_json_request(
            directions_url,
            api_key=api_key,
            method='POST',
            payload=_build_directions_payload(
                origin_lat,
                origin_lng,
                dest_lat,
                dest_lng,
                weight_metric_tons,
                include_alternatives=True,
            ),
            timeout=timeout,
        )
    except OpenRouteServiceHttpError as exc:
        if exc.status_code in (401, 403):
            raise OpenRouteServiceError(
                'OpenRouteService authentication failed. Verify OPENROUTESERVICE_API_KEY.'
            ) from exc
        if exc.status_code == 404:
            raise RouteNotFoundError('No truck route could be found between the selected locations.') from exc
        if _should_fallback_without_alternatives(exc):
            warning = (
                'Alternative routes are unavailable from OpenRouteService for this route '
                '(e.g., route exceeds alternative-route distance limits); returning primary route.'
            )
            try:
                data = _perform_json_request(
                    directions_url,
                    api_key=api_key,
                    method='POST',
                    payload=_build_directions_payload(
                        origin_lat,
                        origin_lng,
                        dest_lat,
                        dest_lng,
                        weight_metric_tons,
                        include_alternatives=False,
                    ),
                    timeout=timeout,
                )
            except OpenRouteServiceHttpError as retry_exc:
                if retry_exc.status_code == 404:
                    raise RouteNotFoundError(
                        'No truck route could be found between the selected locations.'
                    ) from retry_exc
                raise OpenRouteServiceError(f'Routing failed: {retry_exc.detail}') from retry_exc
        else:
            raise OpenRouteServiceError(f'Routing failed: {exc.detail}') from exc

    features = data.get('features') or []
    routes = _parse_route_features(features, departure_dt)
    if not routes:
        raise RouteNotFoundError('No drivable truck routes were returned for these locations.')

    return {
        'origin': {
            'label': origin_label,
            'lat': origin_lat,
            'lng': origin_lng,
        },
        'destination': {
            'label': dest_label,
            'lat': dest_lat,
            'lng': dest_lng,
        },
        'departure_datetime': departure_dt.isoformat(),
        'coordinate_order': 'lat_lng',
        'routes_requested': TARGET_ALTERNATIVE_ROUTES,
        'routes_returned': len(routes),
        'warning': warning,
        'routes': routes,
    }
