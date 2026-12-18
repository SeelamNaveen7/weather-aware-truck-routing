from datetime import timedelta, timezone
import math

from django.conf import settings

from .openmeteo import (
    _extract_forecast_at_eta,
    _fetch_forecast_batch,
)
from .weather_risk import score_checkpoint_weather

HEATMAP_GRID_SIZE = 3
HEATMAP_HORIZON_HOURS = 48
MIN_SPAN_DEGREES = 0.25
CORRIDOR_OFFSET_DEGREES = 0.08


def _build_grid_coordinates(min_lat, max_lat, min_lng, max_lng, grid_size=HEATMAP_GRID_SIZE):
    """Build a padded grid_size x grid_size list of (lat, lng) tuples."""
    lat_span = max(max_lat - min_lat, MIN_SPAN_DEGREES)
    lng_span = max(max_lng - min_lng, MIN_SPAN_DEGREES)

    lat_center = (min_lat + max_lat) / 2.0
    lng_center = (min_lng + max_lng) / 2.0

    padded_min_lat = max(-85.0, lat_center - (lat_span * 1.25) / 2.0)
    padded_max_lat = min(85.0, lat_center + (lat_span * 1.25) / 2.0)
    padded_min_lng = max(-180.0, lng_center - (lng_span * 1.25) / 2.0)
    padded_max_lng = min(180.0, lng_center + (lng_span * 1.25) / 2.0)

    lat_step = (padded_max_lat - padded_min_lat) / max(1, grid_size - 1)
    lng_step = (padded_max_lng - padded_min_lng) / max(1, grid_size - 1)

    coords = []
    for row in range(grid_size):
        lat = round(padded_min_lat + row * lat_step, 5)
        for col in range(grid_size):
            lng = round(padded_min_lng + col * lng_step, 5)
            coords.append((lat, lng))
    return coords


def _build_corridor_coordinates(corridor_points, max_points=25):
    """
    Build up to 25 (lat, lng) points hugging the trip corridor (centerline +
    left/right lateral buffers perpendicular to travel direction).
    """
    if len(corridor_points) < 2:
        lat, lng = corridor_points[0]
        return _build_grid_coordinates(lat, lat, lng, lng)

    # Pick 8 evenly spaced spine stations along the corridor
    spine_count = min(3, len(corridor_points))
    if spine_count == 1:
        spine = [corridor_points[0]]
    else:
        step = (len(corridor_points) - 1) / (spine_count - 1)
        spine = [corridor_points[int(round(i * step))] for i in range(spine_count)]

    coords = []
    for idx, (lat, lng) in enumerate(spine):
        prev_pt = spine[max(0, idx - 1)]
        next_pt = spine[min(len(spine) - 1, idx + 1)]
        d_lat = next_pt[0] - prev_pt[0]
        d_lng = next_pt[1] - prev_pt[1]
        norm = math.hypot(d_lat, d_lng) or 1.0
        # Perpendicular unit vector
        perp_lat = -d_lng / norm
        perp_lng = d_lat / norm

        coords.append((round(lat, 5), round(lng, 5)))
        if len(coords) < max_points:
            coords.append(
                (
                    round(max(-85.0, min(85.0, lat + perp_lat * CORRIDOR_OFFSET_DEGREES)), 5),
                    round(max(-180.0, min(180.0, lng + perp_lng * CORRIDOR_OFFSET_DEGREES)), 5),
                )
            )
        if len(coords) < max_points:
            coords.append(
                (
                    round(max(-85.0, min(85.0, lat - perp_lat * CORRIDOR_OFFSET_DEGREES)), 5),
                    round(max(-180.0, min(180.0, lng - perp_lng * CORRIDOR_OFFSET_DEGREES)), 5),
                )
            )

    if len(coords) < max_points:
        end_lat, end_lng = corridor_points[-1]
        coords.append((round(end_lat, 5), round(end_lng, 5)))

    return coords[:max_points]


def get_weather_heatmap(
    min_lat=None,
    max_lat=None,
    min_lng=None,
    max_lng=None,
    reference_dt=None,
    cargo_load_lbs=20000.0,
    corridor_points=None,
):
    """
    Fetch a single Open-Meteo batch for the trip corridor (or fallback bbox grid)
    and build 0-48 hour weather risk frames for interactive slider playback.
    """
    base_dt = reference_dt.astimezone(timezone.utc)
    if corridor_points:
        coords = _build_corridor_coordinates(corridor_points)
        coverage_mode = 'corridor'
    else:
        coords = _build_grid_coordinates(min_lat, max_lat, min_lng, max_lng)
        coverage_mode = 'bbox_grid'

    base_url = getattr(settings, 'OPENMETEO_BASE_URL', 'https://api.open-meteo.com').rstrip('/')
    timeout = int(getattr(settings, 'OPENMETEO_TIMEOUT_SECONDS', 10))

    batch_data = _fetch_forecast_batch(coords, base_url=base_url, timeout=timeout)

    frames = []
    total_available = 0
    total_slots = 0

    for offset_hours in range(HEATMAP_HORIZON_HOURS + 1):
        target_dt = base_dt + timedelta(hours=offset_hours)
        points = []

        for idx, (lat, lng) in enumerate(coords):
            loc_data = batch_data[idx] if idx < len(batch_data) else {}
            forecast, note = _extract_forecast_at_eta(loc_data, target_dt)
            risk_score, risk_level, risk_factors = score_checkpoint_weather(
                forecast, cargo_load_lbs
            )
            available = forecast is not None
            total_slots += 1
            if available:
                total_available += 1

            points.append(
                {
                    'lat': lat,
                    'lng': lng,
                    'forecast_available': available,
                    'forecast_note': note,
                    'forecast': forecast,
                    'risk_score': risk_score,
                    'risk_level': risk_level,
                    'risk_factors': risk_factors,
                }
            )

        frames.append(
            {
                'offset_hours': offset_hours,
                'timestamp': target_dt.isoformat(),
                'points': points,
            }
        )

    if total_available == 0:
        heatmap_status = 'unavailable'
        heatmap_warning = (
            'Weather forecast data is unavailable for the requested 0-48 hour window.'
        )
    elif total_available < total_slots:
        heatmap_status = 'partial'
        heatmap_warning = (
            'Some corridor cells or forecast hours are missing Open-Meteo data.'
        )
    else:
        heatmap_status = 'ok'
        heatmap_warning = None

    return {
        'reference_datetime': base_dt.isoformat(),
        'coverage_mode': coverage_mode,
        'hours_count': len(frames),
        'grid_size': HEATMAP_GRID_SIZE,
        'points_per_hour': len(coords),
        'heatmap_status': heatmap_status,
        'heatmap_warning': heatmap_warning,
        'weather_providers': sorted(
            {
                pt['forecast']['provider']
                for frame in frames
                for pt in frame.get('points', [])
                if pt.get('forecast') and pt['forecast'].get('provider')
            }
        ),
        'frames': frames,
    }
