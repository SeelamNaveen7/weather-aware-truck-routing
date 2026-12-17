from datetime import timedelta
import math

EARTH_RADIUS_MILES = 3958.7613
DEFAULT_CHECKPOINT_INTERVAL_MILES = 25
MAX_CHECKPOINTS_PER_ROUTE = 25


def haversine_miles(lat1, lng1, lat2, lng2):
    """Calculate great-circle distance in miles between two [lat, lng] points."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_MILES * c


def _interpolate_point_at_distance(coordinates, cumulative_miles, target_mile):
    """Linearly interpolate [lat, lng] along the route polyline at target_mile."""
    if target_mile <= 0.0:
        return coordinates[0][0], coordinates[0][1]
    if target_mile >= cumulative_miles[-1]:
        return coordinates[-1][0], coordinates[-1][1]

    for idx in range(1, len(cumulative_miles)):
        prev_mile = cumulative_miles[idx - 1]
        next_mile = cumulative_miles[idx]
        if next_mile >= target_mile:
            seg_len = next_mile - prev_mile
            ratio = (target_mile - prev_mile) / seg_len if seg_len > 0 else 0.0
            lat = coordinates[idx - 1][0] + ratio * (coordinates[idx][0] - coordinates[idx - 1][0])
            lng = coordinates[idx - 1][1] + ratio * (coordinates[idx][1] - coordinates[idx - 1][1])
            return lat, lng

    return coordinates[-1][0], coordinates[-1][1]


def _build_target_miles(total_miles, interval_miles, max_checkpoints):
    """Choose sampled mile markers along a route, keeping start and end points."""
    if total_miles <= 0.5:
        return [0.0, round(total_miles, 2)]

    targets = [0.0]
    current = float(interval_miles)
    while current < total_miles - 0.5:
        targets.append(current)
        current += float(interval_miles)

    # Ensure even short routes (< interval_miles) get a midpoint sample.
    if len(targets) == 1 and total_miles > 2.0:
        targets.append(total_miles / 2.0)

    targets.append(total_miles)

    if len(targets) > max_checkpoints:
        # Evenly pick interior points so total stays within max_checkpoints.
        interior = targets[1:-1]
        keep_count = max_checkpoints - 2
        step = len(interior) / keep_count
        sampled_interior = [interior[int(i * step)] for i in range(keep_count)]
        targets = [targets[0], *sampled_interior, targets[-1]]

    return targets


def sample_route_checkpoints(
    coordinates,
    total_duration_seconds,
    departure_dt,
    interval_miles=DEFAULT_CHECKPOINT_INTERVAL_MILES,
    max_checkpoints=MAX_CHECKPOINTS_PER_ROUTE,
):
    """
    Sample checkpoints along a route's [lat, lng] polyline and estimate the
    arrival timestamp (ETA) at each checkpoint.
    """
    if not coordinates:
        return []

    if len(coordinates) == 1:
        return [
            {
                'checkpoint_index': 1,
                'lat': round(coordinates[0][0], 6),
                'lng': round(coordinates[0][1], 6),
                'distance_from_start_miles': 0.0,
                'eta': departure_dt,
            }
        ]

    cumulative_miles = [0.0]
    for idx in range(1, len(coordinates)):
        seg_miles = haversine_miles(
            coordinates[idx - 1][0],
            coordinates[idx - 1][1],
            coordinates[idx][0],
            coordinates[idx][1],
        )
        cumulative_miles.append(cumulative_miles[-1] + seg_miles)

    polyline_miles = cumulative_miles[-1]
    target_miles = _build_target_miles(polyline_miles, interval_miles, max_checkpoints)

    checkpoints = []
    for index, mile_marker in enumerate(target_miles, start=1):
        lat, lng = _interpolate_point_at_distance(coordinates, cumulative_miles, mile_marker)
        fraction = (mile_marker / polyline_miles) if polyline_miles > 0 else 0.0
        eta = departure_dt + timedelta(seconds=float(total_duration_seconds) * fraction)

        checkpoints.append(
            {
                'checkpoint_index': index,
                'lat': round(lat, 6),
                'lng': round(lng, 6),
                'distance_from_start_miles': round(mile_marker, 2),
                'eta': eta,
            }
        )

    return checkpoints
