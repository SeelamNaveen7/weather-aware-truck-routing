KMH_TO_MPH = 1.0 / 1.609344
MM_TO_INCHES = 1.0 / 25.4
CM_TO_INCHES = 1.0 / 2.54
METRIC_TONS_TO_LBS = 2204.62262185

RISK_LEVELS = ('Low', 'Moderate', 'High', 'Severe', 'No Travel')
RISK_RANK = {level: idx for idx, level in enumerate(RISK_LEVELS)}
RISK_BASE_SCORE = {
    'Low': 0.0,
    'Moderate': 25.0,
    'High': 50.0,
    'Severe': 75.0,
    'No Travel': 95.0,
}


def classify_wind_mph(wind_mph):
    """
    Classify wind speed/gusts (mph) into the 5 assessment risk categories:
    Low (<25), Moderate (25-34.99), High (35-44.99), Severe (45-54.99), No Travel (>=55).
    """
    if wind_mph is None:
        return None
    if wind_mph >= 55.0:
        return 'No Travel'
    if wind_mph >= 45.0:
        return 'Severe'
    if wind_mph >= 35.0:
        return 'High'
    if wind_mph >= 25.0:
        return 'Moderate'
    return 'Low'


def classify_rain_inches(rain_in):
    """
    Classify rain rate (inches/hour) into the 5 assessment risk categories:
    Low (<0.10), Moderate [0.10, 0.25), High [0.25, 0.50), Severe [0.50, 1.00], No Travel (>1.00).
    """
    if rain_in is None:
        return None
    if rain_in > 1.00:
        return 'No Travel'
    if rain_in >= 0.50:
        return 'Severe'
    if rain_in >= 0.25:
        return 'High'
    if rain_in >= 0.10:
        return 'Moderate'
    return 'Low'


def classify_snow_inches(snow_in):
    """
    Classify snowfall rate (inches/hour) into the 5 assessment risk categories:
    Low (<0.5), Moderate [0.5, 1.0), High [1.0, 2.0), Severe [2.0, 3.0], No Travel (>3.0).
    """
    if snow_in is None:
        return None
    if snow_in > 3.0:
        return 'No Travel'
    if snow_in >= 2.0:
        return 'Severe'
    if snow_in >= 1.0:
        return 'High'
    if snow_in >= 0.5:
        return 'Moderate'
    return 'Low'


def _max_risk_level(levels):
    """Return the highest-severity risk level from an iterable of valid levels."""
    valid = [lvl for lvl in levels if lvl in RISK_RANK]
    if not valid:
        return 'Unknown'
    return max(valid, key=lambda lvl: RISK_RANK[lvl])


def _extract_imperial_metrics(forecast):
    """Convert Open-Meteo metric values into mph and inches/hour."""
    wind_speed_kmh = forecast.get('wind_speed_kmh')
    wind_gusts_kmh = forecast.get('wind_gusts_kmh')
    wind_speed_mph = wind_speed_kmh * KMH_TO_MPH if wind_speed_kmh is not None else None
    wind_gusts_mph = wind_gusts_kmh * KMH_TO_MPH if wind_gusts_kmh is not None else None

    if wind_speed_mph is not None and wind_gusts_mph is not None:
        effective_wind_mph = max(wind_speed_mph, wind_gusts_mph)
    else:
        effective_wind_mph = wind_speed_mph if wind_speed_mph is not None else wind_gusts_mph

    rain_mm = forecast.get('rain_mm')
    precip_mm = forecast.get('precipitation_mm')
    snow_cm = forecast.get('snowfall_cm')

    if rain_mm is not None:
        liquid_rain_mm = rain_mm
    elif precip_mm is not None:
        # Open-Meteo precipitation includes melted snow (~1 cm snow ~ 1 mm water).
        snow_equiv_mm = snow_cm if snow_cm is not None else 0.0
        liquid_rain_mm = max(0.0, precip_mm - snow_equiv_mm)
    else:
        liquid_rain_mm = None

    rain_in = liquid_rain_mm * MM_TO_INCHES if liquid_rain_mm is not None else None
    snow_in = snow_cm * CM_TO_INCHES if snow_cm is not None else None

    return {
        'wind_speed_mph': round(wind_speed_mph, 2) if wind_speed_mph is not None else None,
        'wind_gusts_mph': round(wind_gusts_mph, 2) if wind_gusts_mph is not None else None,
        'effective_wind_mph': round(effective_wind_mph, 2) if effective_wind_mph is not None else None,
        'rain_in_hr': round(rain_in, 3) if rain_in is not None else None,
        'snow_in_hr': round(snow_in, 3) if snow_in is not None else None,
    }


def score_checkpoint_weather(forecast, cargo_load_lbs=None):
    """
    Evaluate a checkpoint against the 5 assessment risk categories (Low, Moderate,
    High, Severe, No Travel) using Wind (mph), Rain (in/hr), Snow (in/hr), and
    cargo load rules. Returns (risk_score, risk_level, risk_factors).
    """
    if not forecast:
        return None, 'Unknown', []

    load_lbs = float(cargo_load_lbs) if cargo_load_lbs is not None else 0.0
    imperial = _extract_imperial_metrics(forecast)

    eff_wind = imperial['effective_wind_mph']
    rain_in = imperial['rain_in_hr']
    snow_in = imperial['snow_in_hr']

    wind_level = classify_wind_mph(eff_wind)
    rain_level = classify_rain_inches(rain_in)
    snow_level = classify_snow_inches(snow_in)

    candidate_levels = [lvl for lvl in (wind_level, rain_level, snow_level) if lvl is not None]
    factors = []

    if wind_level and wind_level != 'Low':
        factors.append(f'Wind {eff_wind:.1f} mph ({wind_level})')
    if rain_level and rain_level != 'Low':
        factors.append(f'Rain {rain_in:.2f} in/hr ({rain_level})')
    if snow_level and snow_level != 'Low':
        factors.append(f'Snow {snow_in:.2f} in/hr ({snow_level})')

    # Exact assessment cargo load rules
    if eff_wind is not None:
        if eff_wind >= 55.0:
            candidate_levels.append('No Travel')
            if 'Wind' not in ' '.join(factors):
                factors.append(f'Wind {eff_wind:.1f} mph >= 55 mph (No Travel for any load)')
        elif 45.0 <= eff_wind < 55.0 and load_lbs > 30000.0:
            candidate_levels.append('No Travel')
            factors.append(
                f'Load rule: Wind {eff_wind:.1f} mph (45-54 mph) with cargo {load_lbs:,.0f} lbs > 30,000 lbs -> No Travel'
            )
        elif 35.0 <= eff_wind < 45.0 and load_lbs > 40000.0:
            candidate_levels.append('Severe')
            factors.append(
                f'Load rule: Wind {eff_wind:.1f} mph (35-44 mph) with cargo {load_lbs:,.0f} lbs > 40,000 lbs -> Severe'
            )

    # Advisory hazard notes (freezing / low visibility) without overriding assessment categories
    temp_c = forecast.get('temperature_c')
    if temp_c is not None and temp_c <= 0.0:
        factors.append(f'Freezing temperature / black ice advisory ({temp_c:.1f} C)')

    vis_m = forecast.get('visibility_m')
    if vis_m is not None and vis_m < 1000.0:
        factors.append(f'Low visibility advisory ({vis_m:.0f} m)')

    if not candidate_levels:
        return None, 'Unknown', factors

    risk_level = _max_risk_level(candidate_levels)
    base_score = RISK_BASE_SCORE[risk_level]

    # Add small within-band tie-breaker precision so average risk differentiates routes cleanly.
    sub_offset = 0.0
    if eff_wind is not None:
        sub_offset += min(8.0, eff_wind / 10.0)
    if rain_in is not None:
        sub_offset += min(6.0, rain_in * 5.0)
    if snow_in is not None:
        sub_offset += min(6.0, snow_in * 2.0)
    if temp_c is not None and temp_c <= 0.0:
        sub_offset += 3.0

    band_cap = 24.0 if risk_level == 'Low' else (base_score + 20.0 if risk_level != 'No Travel' else 100.0)
    risk_score = round(min(band_cap, base_score + sub_offset), 1)
    return risk_score, risk_level, factors


def compute_checkpoint_segment_miles(checkpoints, total_route_miles=None):
    """
    Compute distance-weighted segment miles for each checkpoint using midpoint
    boundaries along the route so segment miles sum to total route distance.
    """
    if not checkpoints:
        return []
    distances = [float(cp['distance_from_start_miles']) for cp in checkpoints]
    end_mile = float(total_route_miles) if total_route_miles is not None else distances[-1]
    end_mile = max(end_mile, distances[-1])

    if len(distances) == 1:
        return [round(end_mile, 3)]

    segments = []
    for idx, dist in enumerate(distances):
        left_bound = 0.0 if idx == 0 else (distances[idx - 1] + dist) / 2.0
        right_bound = end_mile if idx == len(distances) - 1 else (dist + distances[idx + 1]) / 2.0
        segments.append(max(0.0, right_bound - left_bound))
    return segments


def summarize_route_weather_risk(evaluated_checkpoints, total_route_miles=None):
    """
    Aggregate checkpoint risk using actual distance-weighted risk miles across
    Low, Moderate, High, Severe, No Travel, and Unknown categories.
    """
    segment_miles_list = compute_checkpoint_segment_miles(
        evaluated_checkpoints, total_route_miles=total_route_miles
    )

    miles_by_level = {
        'low': 0.0,
        'moderate': 0.0,
        'high': 0.0,
        'severe': 0.0,
        'no_travel': 0.0,
        'unknown': 0.0,
    }
    level_to_bucket = {
        'Low': 'low',
        'Moderate': 'moderate',
        'High': 'high',
        'Severe': 'severe',
        'No Travel': 'no_travel',
        'Unknown': 'unknown',
    }

    weighted_score_sum = 0.0
    evaluated_miles = 0.0
    evaluated_count = 0
    missing_count = 0
    max_score = None
    evaluated_levels = []
    hazards = []
    seen_hazards = set()

    for cp, seg_miles in zip(evaluated_checkpoints, segment_miles_list):
        cp['segment_miles'] = round(seg_miles, 2)
        level = cp.get('risk_level') or 'Unknown'
        bucket = level_to_bucket.get(level, 'unknown')
        miles_by_level[bucket] += seg_miles

        score = cp.get('risk_score')
        if score is not None and level != 'Unknown':
            evaluated_count += 1
            evaluated_miles += seg_miles
            weighted_score_sum += score * seg_miles
            max_score = score if max_score is None else max(max_score, score)
            evaluated_levels.append(level)
        else:
            missing_count += 1

        for factor in cp.get('risk_factors', []):
            if factor not in seen_hazards:
                seen_hazards.add(factor)
                hazards.append(factor)

    rounded_miles = {k: round(v, 2) for k, v in miles_by_level.items()}

    if evaluated_count == 0:
        return {
            'risk_score': None,
            'risk_level': 'Unknown',
            'max_checkpoint_risk_score': None,
            'average_checkpoint_risk_score': None,
            'risk_miles': rounded_miles,
            'severe_miles': rounded_miles['severe'],
            'high_miles': rounded_miles['high'],
            'no_travel_miles': rounded_miles['no_travel'],
            'checkpoints_evaluated': 0,
            'checkpoints_missing': missing_count,
            'dominant_hazards': hazards[:5],
            'scoring_method': 'Distance-weighted 5-level risk miles (Low/Moderate/High/Severe/No Travel)',
        }

    avg_score = round(
        weighted_score_sum / evaluated_miles if evaluated_miles > 0 else 0.0,
        1,
    )
    overall_level = _max_risk_level(evaluated_levels)

    return {
        'risk_score': avg_score,
        'risk_level': overall_level,
        'max_checkpoint_risk_score': round(max_score, 1),
        'average_checkpoint_risk_score': avg_score,
        'risk_miles': rounded_miles,
        'severe_miles': rounded_miles['severe'],
        'high_miles': rounded_miles['high'],
        'no_travel_miles': rounded_miles['no_travel'],
        'checkpoints_evaluated': evaluated_count,
        'checkpoints_missing': missing_count,
        'dominant_hazards': hazards[:5],
        'scoring_method': 'Distance-weighted 5-level risk miles (Low/Moderate/High/Severe/No Travel)',
    }


def select_safest_route(routes):
    """
    Recommend the safest route using exact assessment priority order:
    1. Exclude routes with No Travel conditions (never recommend No Travel as safe).
    2. Fewest Severe miles.
    3. Fewest High miles.
    4. Lowest distance-weighted average risk score.
    5. Shortest travel time (duration_seconds).
    """
    scored_routes = [
        rt for rt in routes if (rt.get('weather_risk') or {}).get('risk_score') is not None
    ]
    if not scored_routes:
        return None, None

    safe_candidates = [
        rt
        for rt in scored_routes
        if rt['weather_risk'].get('no_travel_miles', 0) == 0
        and rt['weather_risk'].get('risk_level') != 'No Travel'
    ]

    if not safe_candidates:
        return (
            None,
            'No safe route recommended: all available routes encounter No Travel weather conditions.',
        )

    def _priority_key(rt):
        risk = rt['weather_risk']
        return (
            risk.get('severe_miles', 0.0),
            risk.get('high_miles', 0.0),
            risk.get('average_checkpoint_risk_score', 0.0),
            rt['duration_seconds'],
            rt['route_index'],
        )

    safest = min(safe_candidates, key=_priority_key)
    risk = safest['weather_risk']

    if len(routes) == 1:
        reason = (
            f"Only 1 route was available ({safest['label']}, {risk['risk_level']}, "
            f"avg risk {risk['average_checkpoint_risk_score']}); no alternative route comparison was possible."
        )
        return safest['route_index'], reason

    # Explain which priority rule decided the recommendation
    if len(safe_candidates) < len(scored_routes):
        excluded_count = len(scored_routes) - len(safe_candidates)
        reason = (
            f"{safest['label']} is recommended ({risk['risk_level']}, {risk['severe_miles']} Severe mi, "
            f"{risk['high_miles']} High mi, avg risk {risk['average_checkpoint_risk_score']}); "
            f"{excluded_count} route(s) excluded due to No Travel conditions."
        )
        return safest['route_index'], reason

    min_severe = risk.get('severe_miles', 0.0)
    min_high = risk.get('high_miles', 0.0)
    min_avg = risk.get('average_checkpoint_risk_score', 0.0)

    tied_all_risk = [
        rt
        for rt in safe_candidates
        if rt['weather_risk'].get('severe_miles', 0.0) == min_severe
        and rt['weather_risk'].get('high_miles', 0.0) == min_high
        and rt['weather_risk'].get('average_checkpoint_risk_score', 0.0) == min_avg
    ]

    if len(tied_all_risk) > 1:
        reason = (
            f"{safest['label']} ties with {len(tied_all_risk) - 1} other route(s) on Severe miles "
            f"({min_severe} mi), High miles ({min_high} mi), and average risk ({min_avg}, {risk['risk_level']}), "
            f"and is recommended as the fastest option ({safest['duration_minutes']} min)."
        )
    else:
        reason = (
            f"{safest['label']} is recommended by priority order "
            f"({min_severe} Severe mi, {min_high} High mi, avg risk {min_avg}, {safest['duration_minutes']} min)."
        )
    return safest['route_index'], reason
