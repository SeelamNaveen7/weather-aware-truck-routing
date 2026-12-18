from .openmeteo import OpenMeteoError, fetch_forecasts_for_checkpoints
from .route_sampling import sample_route_checkpoints
from .weather_risk import (
    score_checkpoint_weather,
    select_safest_route,
    summarize_route_weather_risk,
)


def _format_checkpoint(cp, forecast, note, cargo_load_lbs):
    """Build the serialized checkpoint dictionary with forecast and risk metadata."""
    risk_score, risk_level, risk_factors = score_checkpoint_weather(forecast, cargo_load_lbs)
    return {
        'checkpoint_index': cp['checkpoint_index'],
        'lat': cp['lat'],
        'lng': cp['lng'],
        'distance_from_start_miles': cp['distance_from_start_miles'],
        'eta': cp['eta'].isoformat(),
        'forecast_available': forecast is not None,
        'forecast_note': note,
        'forecast': forecast,
        'risk_score': risk_score,
        'risk_level': risk_level,
        'risk_factors': risk_factors,
    }


def enrich_routes_with_weather(route_data, departure_dt, cargo_load_lbs, interval_miles=25):
    """
    Sample checkpoints along each route, fetch Open-Meteo forecasts for each
    checkpoint's ETA, score weather risks, and recommend the safest route.
    """
    routes = route_data.get('routes', [])
    sampled_per_route = []
    flat_checkpoints = []

    for route in routes:
        checkpoints = sample_route_checkpoints(
            coordinates=route['coordinates'],
            total_duration_seconds=route['duration_seconds'],
            departure_dt=departure_dt,
            interval_miles=interval_miles,
        )
        sampled_per_route.append(checkpoints)
        flat_checkpoints.extend(checkpoints)

    weather_error = None
    try:
        flat_results = fetch_forecasts_for_checkpoints(flat_checkpoints)
    except OpenMeteoError as exc:
        weather_error = str(exc)
        flat_results = [(None, weather_error) for _ in flat_checkpoints]

    cursor = 0
    total_evaluated = 0
    total_missing = 0

    for route, checkpoints in zip(routes, sampled_per_route):
        count = len(checkpoints)
        route_results = flat_results[cursor : cursor + count]
        cursor += count

        evaluated_checkpoints = [
            _format_checkpoint(cp, forecast, note, cargo_load_lbs)
            for cp, (forecast, note) in zip(checkpoints, route_results)
        ]
        risk_summary = summarize_route_weather_risk(
            evaluated_checkpoints,
            total_route_miles=route.get('distance_miles'),
        )
        total_evaluated += risk_summary['checkpoints_evaluated']
        total_missing += risk_summary['checkpoints_missing']

        route['weather_checkpoints'] = evaluated_checkpoints
        route['weather_risk'] = risk_summary

    recommended_index, recommendation_reason = select_safest_route(routes)

    if weather_error is not None:
        weather_status = 'unavailable'
        weather_warning = weather_error
    elif total_evaluated == 0:
        weather_status = 'unavailable'
        weather_warning = 'No weather forecasts were available for the requested ETA window.'
    elif total_missing > 0:
        weather_status = 'partial'
        weather_warning = (
            f'Forecasts were unavailable for {total_missing} of '
            f'{total_evaluated + total_missing} checkpoint(s).'
        )
    else:
        weather_status = 'ok'
        weather_warning = None

    route_data['checkpoint_interval_miles'] = interval_miles
    route_data['weather_status'] = weather_status
    route_data['weather_warning'] = weather_warning
    route_data['weather_providers'] = sorted(
        {
            cp['forecast']['provider']
            for route in routes
            for cp in route.get('weather_checkpoints', [])
            if cp.get('forecast') and cp['forecast'].get('provider')
        }
    )
    route_data['recommended_route_index'] = recommended_index
    route_data['recommendation_reason'] = recommendation_reason
    return route_data
