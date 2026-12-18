from datetime import datetime, timedelta, timezone
import io
import json
import socket
from unittest.mock import patch
import urllib.error

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from api.services.openrouteservice import _normalize_pelias_label
from api.services.route_sampling import sample_route_checkpoints
from api.services.weather_risk import (
    classify_rain_inches,
    classify_snow_inches,
    classify_wind_mph,
    score_checkpoint_weather,
    select_safest_route,
    summarize_route_weather_risk,
)


class FakeHttpResponse:
    """Minimal context-manager mock for urllib.request.urlopen responses."""

    def __init__(self, payload):
        self._body = json.dumps(payload).encode('utf-8')

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False


def make_http_error(code, reason, payload=None):
    """Build a urllib.error.HTTPError with an optional JSON body."""
    body_bytes = json.dumps(payload).encode('utf-8') if payload is not None else b''
    return urllib.error.HTTPError(
        url='https://api.openrouteservice.org/v2/directions/driving-hgv/geojson',
        code=code,
        msg=reason,
        hdrs={},
        fp=io.BytesIO(body_bytes),
    )


def make_ors_geojson(feature_count=3):
    """Build a realistic OpenRouteService GeoJSON FeatureCollection for tests."""
    features = []
    for idx in range(feature_count):
        features.append(
            {
                'type': 'Feature',
                'geometry': {
                    'type': 'LineString',
                    'coordinates': [
                        [-87.6298, 41.8781],
                        [-87.7000 - idx * 0.01, 41.9000 + idx * 0.01],
                        [-87.9065, 42.0334],
                    ],
                },
                'properties': {
                    'summary': {
                        'distance': 35000.0 + idx * 2500.0,
                        'duration': 2100.0 + idx * 180.0,
                    }
                },
            }
        )
    return {'type': 'FeatureCollection', 'features': features}


class HealthEndpointTests(APITestCase):
    def test_health_endpoint_remains_available(self):
        response = self.client.get(reverse('health-check'))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['status'], 'ok')


@override_settings(
    OPENROUTESERVICE_API_KEY='test-ors-secret-key',
    OPENROUTESERVICE_BASE_URL='https://api.heigit.org/openrouteservice',
    OPENROUTESERVICE_GEOCODE_BASE_URL='https://api.heigit.org/pelias/v1',
    OPENROUTESERVICE_TIMEOUT_SECONDS=10,
)
class RoutePlanningEndpointTests(APITestCase):
    def setUp(self):
        self.url = reverse('plan-routes')
        self.valid_payload = {
            'origin': {'lat': 41.8781, 'lng': -87.6298},
            'destination': {'lat': 42.0334, 'lng': -87.9065},
            'departure_datetime': '2026-12-18T08:00:00Z',
            'truck_load_weight': 20.0,
            'weight_unit': 'tons',
        }

    def test_missing_required_fields_returns_400(self):
        response = self.client.post(self.url, {}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('details', response.data)
        for field in ('origin', 'destination', 'departure_datetime', 'truck_load_weight'):
            self.assertIn(field, response.data['details'])

    def test_invalid_inputs_return_400(self):
        invalid_cases = [
            {**self.valid_payload, 'departure_datetime': 'not-a-date'},
            {**self.valid_payload, 'truck_load_weight': -5},
            {**self.valid_payload, 'truck_load_weight': 500},
            {**self.valid_payload, 'origin': {'lat': 95.0, 'lng': -87.6}},
            {**self.valid_payload, 'origin': {'lat': True, 'lng': -87.6}},
            {**self.valid_payload, 'destination': {'lat': 41.8781, 'lng': -87.6298}},
        ]
        for payload in invalid_cases:
            response = self.client.post(self.url, payload, format='json')
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    @override_settings(OPENROUTESERVICE_API_KEY='')
    def test_missing_api_key_returns_503(self):
        response = self.client.post(self.url, self.valid_payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertIn('OPENROUTESERVICE_API_KEY', response.data['error'])

    @patch('api.services.openrouteservice.urllib.request.urlopen')
    def test_returns_three_alternative_routes_and_converts_weight(self, mock_urlopen):
        mock_urlopen.return_value = FakeHttpResponse(make_ors_geojson(feature_count=3))

        payload = {
            **self.valid_payload,
            'truck_load_weight': 44092.45,
            'weight_unit': 'lbs',
            'include_weather': False,
        }
        response = self.client.post(self.url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['routes_requested'], 3)
        self.assertEqual(response.data['routes_returned'], 3)
        self.assertEqual(response.data['coordinate_order'], 'lat_lng')
        self.assertIsNone(response.data['warning'])
        self.assertEqual(response.data['truck_load_weight']['metric_tons'], 20.0)

        first_route = response.data['routes'][0]
        self.assertEqual(first_route['route_index'], 1)
        self.assertEqual(first_route['distance_meters'], 35000.0)
        self.assertEqual(first_route['duration_seconds'], 2100.0)
        self.assertEqual(first_route['coordinates'][0], [41.8781, -87.6298])
        self.assertEqual(first_route['estimated_arrival'], '2026-12-18T08:35:00+00:00')

        # Verify request sent to OpenRouteService
        sent_request = mock_urlopen.call_args[0][0]
        self.assertEqual(
            sent_request.full_url,
            'https://api.heigit.org/openrouteservice/v2/directions/driving-hgv/geojson',
        )
        self.assertEqual(sent_request.get_header('Authorization'), 'test-ors-secret-key')
        sent_body = json.loads(sent_request.data.decode('utf-8'))
        self.assertEqual(sent_body['alternative_routes']['target_count'], 3)
        self.assertEqual(sent_body['options']['profile_params']['restrictions']['weight'], 20.0)
        self.assertEqual(sent_body['coordinates'], [[-87.6298, 41.8781], [-87.9065, 42.0334]])

    @patch('api.services.openrouteservice.urllib.request.urlopen')
    def test_geocodes_place_names_and_falls_back_for_long_routes(self, mock_urlopen):
        mock_urlopen.side_effect = [
            FakeHttpResponse(
                {
                    'features': [
                        {
                            'geometry': {'coordinates': [-87.6298, 41.8781]},
                            'properties': {'label': 'Chicago, IL, USA'},
                        }
                    ]
                }
            ),
            FakeHttpResponse(
                {
                    'features': [
                        {
                            'geometry': {'coordinates': [-96.7970, 32.7767]},
                            'properties': {'label': 'Dallas, TX, USA'},
                        }
                    ]
                }
            ),
            make_http_error(
                400,
                'Bad Request',
                {'error': {'message': 'Route exceeds the maximum distance for alternative_routes.'}},
            ),
            FakeHttpResponse(make_ors_geojson(feature_count=1)),
        ]

        payload = {
            **self.valid_payload,
            'origin': 'Chicago, IL',
            'destination': 'Dallas, TX',
            'include_weather': False,
        }
        response = self.client.post(self.url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['origin']['label'], 'Chicago, IL, USA')
        self.assertEqual(response.data['destination']['label'], 'Dallas, TX, USA')
        self.assertEqual(response.data['routes_returned'], 1)
        self.assertIsNotNone(response.data['warning'])

    @patch('api.services.openrouteservice.urllib.request.urlopen')
    def test_missing_location_returns_404(self, mock_urlopen):
        mock_urlopen.return_value = FakeHttpResponse({'features': []})

        payload = {
            **self.valid_payload,
            'origin': 'Nowhere Imaginary Place',
            'destination': 'Dallas, TX',
        }
        response = self.client.post(self.url, payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    @patch('api.services.openrouteservice.urllib.request.urlopen')
    def test_empty_routes_returns_404(self, mock_urlopen):
        mock_urlopen.return_value = FakeHttpResponse({'type': 'FeatureCollection', 'features': []})
        response = self.client.post(self.url, self.valid_payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    @patch('api.services.openrouteservice.urllib.request.urlopen')
    def test_upstream_auth_failure_returns_502_without_exposing_key(self, mock_urlopen):
        mock_urlopen.side_effect = make_http_error(401, 'Unauthorized', {'error': 'Invalid token'})
        response = self.client.post(self.url, self.valid_payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertNotIn('test-ors-secret-key', json.dumps(response.data))

    @patch('api.services.openrouteservice.urllib.request.urlopen')
    def test_upstream_timeout_returns_504(self, mock_urlopen):
        mock_urlopen.side_effect = socket.timeout('timed out')
        response = self.client.post(self.url, self.valid_payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_504_GATEWAY_TIMEOUT)


class RouteSamplingTests(TestCase):
    def test_samples_checkpoints_at_requested_interval_with_etas(self):
        # Roughly ~69 miles per degree of latitude; 0 -> 1.0 deg lat is ~69 miles.
        coords = [[41.0, -87.6], [41.5, -87.6], [42.0, -87.6]]
        departure = datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc)

        checkpoints = sample_route_checkpoints(
            coordinates=coords,
            total_duration_seconds=3600.0,
            departure_dt=departure,
            interval_miles=25,
        )

        # ~69 miles at 25-mile interval -> 0, 25, 50, ~69 miles = 4 checkpoints
        self.assertEqual(len(checkpoints), 4)
        self.assertEqual(checkpoints[0]['distance_from_start_miles'], 0.0)
        self.assertEqual(checkpoints[0]['eta'], departure)
        self.assertEqual(checkpoints[1]['distance_from_start_miles'], 25.0)
        self.assertEqual(checkpoints[2]['distance_from_start_miles'], 50.0)
        self.assertAlmostEqual(checkpoints[-1]['distance_from_start_miles'], 69.09, delta=0.5)
        self.assertEqual(checkpoints[-1]['eta'], departure + timedelta(hours=1))

        # Verify 10-mile and 50-mile intervals on the same ~69-mile route
        cp_10 = sample_route_checkpoints(coords, 3600.0, departure, interval_miles=10)
        cp_50 = sample_route_checkpoints(coords, 3600.0, departure, interval_miles=50)
        self.assertEqual(len(cp_10), 8)  # 0, 10, 20, 30, 40, 50, 60, ~69.09
        self.assertEqual(len(cp_50), 3)  # 0, 50, ~69.09

    def test_short_route_includes_midpoint_sample(self):
        coords = [[41.80, -87.60], [41.90, -87.60]]  # ~6.9 miles
        departure = datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc)
        checkpoints = sample_route_checkpoints(
            coordinates=coords,
            total_duration_seconds=600.0,
            departure_dt=departure,
            interval_miles=50,
        )
        self.assertEqual(len(checkpoints), 3)
        self.assertEqual(checkpoints[1]['eta'], departure + timedelta(seconds=300))


class WeatherRiskScoringTests(TestCase):
    def test_wind_rain_snow_exact_boundary_thresholds(self):
        # Wind (mph): <25 Low, 25-34 Moderate, 35-44 High, 45-54 Severe, >=55 No Travel
        self.assertEqual(classify_wind_mph(24.9), 'Low')
        self.assertEqual(classify_wind_mph(25.0), 'Moderate')
        self.assertEqual(classify_wind_mph(34.9), 'Moderate')
        self.assertEqual(classify_wind_mph(35.0), 'High')
        self.assertEqual(classify_wind_mph(44.9), 'High')
        self.assertEqual(classify_wind_mph(45.0), 'Severe')
        self.assertEqual(classify_wind_mph(54.9), 'Severe')
        self.assertEqual(classify_wind_mph(55.0), 'No Travel')

        # Rain (in/hr): <0.10 Low, 0.10-0.25 Mod, 0.25-0.50 High, 0.50-1.00 Severe, >1.00 No Travel
        self.assertEqual(classify_rain_inches(0.09), 'Low')
        self.assertEqual(classify_rain_inches(0.10), 'Moderate')
        self.assertEqual(classify_rain_inches(0.24), 'Moderate')
        self.assertEqual(classify_rain_inches(0.25), 'High')
        self.assertEqual(classify_rain_inches(0.49), 'High')
        self.assertEqual(classify_rain_inches(0.50), 'Severe')
        self.assertEqual(classify_rain_inches(1.00), 'Severe')
        self.assertEqual(classify_rain_inches(1.01), 'No Travel')

        # Snow (in/hr): <0.5 Low, 0.5-1.0 Mod, 1.0-2.0 High, 2.0-3.0 Severe, >3.0 No Travel
        self.assertEqual(classify_snow_inches(0.49), 'Low')
        self.assertEqual(classify_snow_inches(0.50), 'Moderate')
        self.assertEqual(classify_snow_inches(0.99), 'Moderate')
        self.assertEqual(classify_snow_inches(1.00), 'High')
        self.assertEqual(classify_snow_inches(1.99), 'High')
        self.assertEqual(classify_snow_inches(2.00), 'Severe')
        self.assertEqual(classify_snow_inches(3.00), 'Severe')
        self.assertEqual(classify_snow_inches(3.01), 'No Travel')

    def test_exact_load_rules_with_metric_to_imperial_conversion(self):
        # 55 mph = 88.51392 km/h -> No Travel for any load
        _, level_55, _ = score_checkpoint_weather(
            {'wind_speed_kmh': 88.52, 'wind_gusts_kmh': 88.52}, cargo_load_lbs=1000
        )
        self.assertEqual(level_55, 'No Travel')

        # 46 mph = 74.03 km/h: 30,000 lbs -> Severe; 30,001 lbs -> No Travel
        _, level_30k, _ = score_checkpoint_weather(
            {'wind_speed_kmh': 74.03, 'wind_gusts_kmh': 74.03}, cargo_load_lbs=30000
        )
        _, level_30k_plus, _ = score_checkpoint_weather(
            {'wind_speed_kmh': 74.03, 'wind_gusts_kmh': 74.03}, cargo_load_lbs=30001
        )
        self.assertEqual(level_30k, 'Severe')
        self.assertEqual(level_30k_plus, 'No Travel')

        # 36 mph = 57.94 km/h: 40,000 lbs -> High; 40,001 lbs -> Severe
        _, level_40k, _ = score_checkpoint_weather(
            {'wind_speed_kmh': 57.94, 'wind_gusts_kmh': 57.94}, cargo_load_lbs=40000
        )
        _, level_40k_plus, _ = score_checkpoint_weather(
            {'wind_speed_kmh': 57.94, 'wind_gusts_kmh': 57.94}, cargo_load_lbs=40001
        )
        self.assertEqual(level_40k, 'High')
        self.assertEqual(level_40k_plus, 'Severe')

    def test_distance_weighted_risk_miles_and_recommendation_priority_order(self):
        # Priority 1: Fewest Severe miles beats fewer High miles / faster duration
        routes = [
            {
                'route_index': 1,
                'label': 'Route 1 (Primary)',
                'duration_seconds': 2000.0,
                'duration_minutes': 33.3,
                'weather_risk': {
                    'risk_score': 30.0,
                    'risk_level': 'Severe',
                    'severe_miles': 10.0,
                    'high_miles': 0.0,
                    'no_travel_miles': 0.0,
                    'average_checkpoint_risk_score': 30.0,
                },
            },
            {
                'route_index': 2,
                'label': 'Route 2 (Alternative)',
                'duration_seconds': 3600.0,
                'duration_minutes': 60.0,
                'weather_risk': {
                    'risk_score': 40.0,
                    'risk_level': 'High',
                    'severe_miles': 0.0,
                    'high_miles': 20.0,
                    'no_travel_miles': 0.0,
                    'average_checkpoint_risk_score': 40.0,
                },
            },
        ]
        idx, _ = select_safest_route(routes)
        self.assertEqual(idx, 2)

        # Priority 2: Fewest High miles when Severe miles tie
        routes[0]['weather_risk']['severe_miles'] = 0.0
        routes[0]['weather_risk']['high_miles'] = 5.0
        idx2, _ = select_safest_route(routes)
        self.assertEqual(idx2, 1)

        # Never recommend No Travel as safe
        all_no_travel = [
            {
                'route_index': 1,
                'label': 'Route 1 (Primary)',
                'duration_seconds': 2000.0,
                'duration_minutes': 33.3,
                'weather_risk': {
                    'risk_score': 95.0,
                    'risk_level': 'No Travel',
                    'severe_miles': 0.0,
                    'high_miles': 0.0,
                    'no_travel_miles': 15.0,
                    'average_checkpoint_risk_score': 95.0,
                },
            }
        ]
        idx_none, reason_none = select_safest_route(all_no_travel)
        self.assertIsNone(idx_none)
        self.assertIn('no safe route', reason_none.lower())

    def test_distance_weighted_segment_miles_sum_to_route_distance(self):
        checkpoints = [
            {'distance_from_start_miles': 0.0, 'risk_score': 5.0, 'risk_level': 'Low', 'risk_factors': []},
            {'distance_from_start_miles': 10.0, 'risk_score': 55.0, 'risk_level': 'High', 'risk_factors': []},
            {'distance_from_start_miles': 30.0, 'risk_score': 5.0, 'risk_level': 'Low', 'risk_factors': []},
        ]
        summary = summarize_route_weather_risk(checkpoints, total_route_miles=30.0)
        total_bucket_miles = sum(summary['risk_miles'].values())
        self.assertAlmostEqual(total_bucket_miles, 30.0, places=2)
        self.assertEqual(summary['high_miles'], 15.0)
        self.assertEqual(summary['risk_miles']['low'], 15.0)

    def test_tie_breaker_prefers_fastest_route_and_explains(self):
        routes = [
            {
                'route_index': 1,
                'label': 'Route 1 (Primary)',
                'duration_seconds': 3600.0,
                'duration_minutes': 60.0,
                'weather_risk': {
                    'risk_score': 10.0,
                    'risk_level': 'Low',
                    'severe_miles': 0.0,
                    'high_miles': 0.0,
                    'no_travel_miles': 0.0,
                    'average_checkpoint_risk_score': 10.0,
                },
            },
            {
                'route_index': 2,
                'label': 'Route 2 (Alternative)',
                'duration_seconds': 3000.0,
                'duration_minutes': 50.0,
                'weather_risk': {
                    'risk_score': 10.0,
                    'risk_level': 'Low',
                    'severe_miles': 0.0,
                    'high_miles': 0.0,
                    'no_travel_miles': 0.0,
                    'average_checkpoint_risk_score': 10.0,
                },
            },
        ]
        idx, reason = select_safest_route(routes)
        self.assertEqual(idx, 2)
        self.assertIn('ties', reason.lower())
        self.assertIn('fastest', reason.lower())
        self.assertIn('50.0 min', reason)

    def test_single_route_states_no_alternative_comparison_possible(self):
        routes = [
            {
                'route_index': 1,
                'label': 'Route 1 (Primary)',
                'duration_seconds': 3600.0,
                'duration_minutes': 60.0,
                'weather_risk': {
                    'risk_score': 10.0,
                    'risk_level': 'Low',
                    'severe_miles': 0.0,
                    'high_miles': 0.0,
                    'no_travel_miles': 0.0,
                    'average_checkpoint_risk_score': 10.0,
                },
            }
        ]
        idx, reason = select_safest_route(routes)
        self.assertEqual(idx, 1)
        self.assertIn('no alternative route comparison was possible', reason.lower())

    def test_normalizes_outdated_hyderabad_pelias_label(self):
        props = {
            'country_a': 'IND',
            'region_a': 'AP',
            'locality': 'Hyderabad',
            'label': 'Hyderabad, AP, India',
        }
        self.assertEqual(_normalize_pelias_label(props, 'Hyderabad'), 'Hyderabad, Telangana, India')


def make_openmeteo_hourly_entry(
    times,
    temp=15.0,
    precip=0.0,
    snow=0.0,
    vis=20000.0,
    wind=10.0,
    gusts=18.0,
):
    """Build a single location's hourly forecast block matching Open-Meteo schema."""
    n = len(times)
    return {
        'hourly': {
            'time': times,
            'temperature_2m': [temp] * n,
            'precipitation': [precip] * n,
            'snowfall': [snow] * n,
            'visibility': [vis] * n,
            'wind_speed_10m': [wind] * n,
            'wind_gusts_10m': [gusts] * n,
        }
    }


def route_mock_urlopen(ors_result, meteo_result, metno_result=None):
    """Dispatch mocked urllib.request.urlopen calls by target host."""

    def _side_effect(request, timeout=10):
        url = request.full_url if hasattr(request, 'full_url') else str(request)
        if 'open-meteo.com' in url:
            if isinstance(meteo_result, Exception):
                raise meteo_result
            return FakeHttpResponse(meteo_result)
        if 'api.met.no' in url:
            target = meteo_result if metno_result is None else metno_result
            if isinstance(target, Exception):
                raise target
            return FakeHttpResponse(target)
        if isinstance(ors_result, Exception):
            raise ors_result
        return FakeHttpResponse(ors_result)

    return _side_effect


def make_metnorway_payload(
    times,
    temp=12.0,
    wind_ms=5.0,
    gust_ms=9.0,
    precip_mm=0.0,
    symbol_code='clearsky_day',
):
    """Build a realistic MET Norway Locationforecast 2.0 response payload."""
    timeseries = []
    for t in times:
        instant_details = {'air_temperature': temp, 'wind_speed': wind_ms}
        if gust_ms is not None:
            instant_details['wind_speed_of_gust'] = gust_ms
        entry = {
            'time': t if t.endswith('Z') or '+' in t else f'{t}:00Z',
            'data': {
                'instant': {'details': instant_details},
            },
        }
        if precip_mm is not None:
            entry['data']['next_1_hours'] = {
                'summary': {'symbol_code': symbol_code},
                'details': {'precipitation_amount': precip_mm},
            }
        timeseries.append(entry)
    return {'type': 'Feature', 'properties': {'timeseries': timeseries}}


@override_settings(
    OPENROUTESERVICE_API_KEY='test-ors-secret-key',
    OPENROUTESERVICE_BASE_URL='https://api.heigit.org/openrouteservice',
    OPENROUTESERVICE_GEOCODE_BASE_URL='https://api.heigit.org/pelias/v1',
    OPENROUTESERVICE_TIMEOUT_SECONDS=10,
    OPENMETEO_BASE_URL='https://api.open-meteo.com',
    OPENMETEO_TIMEOUT_SECONDS=10,
)
class WeatherIntegrationApiTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.url = reverse('plan-routes')
        self.payload = {
            'origin': {'lat': 41.8781, 'lng': -87.6298},
            'destination': {'lat': 42.0334, 'lng': -87.9065},
            'departure_datetime': '2026-12-18T08:00:00Z',
            'truck_load_weight': 20.0,
            'weight_unit': 'tons',
            'checkpoint_interval_miles': 10,
        }

    def test_invalid_checkpoint_interval_returns_400(self):
        response = self.client.post(
            self.url,
            {**self.payload, 'checkpoint_interval_miles': 15},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('checkpoint_interval_miles', response.data['details'])

    @patch('urllib.request.urlopen')
    def test_enriches_routes_with_weather_risk_and_recommends_safest(self, mock_urlopen):
        times = ['2026-12-18T08:00', '2026-12-18T09:00', '2026-12-18T10:00']
        calm = make_openmeteo_hourly_entry(times, temp=14.0, precip=0.0, snow=0.0, vis=20000.0)
        no_travel = make_openmeteo_hourly_entry(times, temp=-11.0, snow=8.0, vis=400.0, gusts=90.0)
        moderate = make_openmeteo_hourly_entry(times, temp=5.0, precip=3.0, vis=4000.0, wind=48.3, gusts=48.3)

        distinct_ors = {
            'type': 'FeatureCollection',
            'features': [
                {
                    'type': 'Feature',
                    'geometry': {
                        'type': 'LineString',
                        'coordinates': [[-87.6298, 41.8781], [-87.0, 41.0], [-87.9065, 42.0334]],
                    },
                    'properties': {'summary': {'distance': 35000.0, 'duration': 2100.0}},
                },
                {
                    'type': 'Feature',
                    'geometry': {
                        'type': 'LineString',
                        'coordinates': [[-87.6298, 41.8781], [-88.0, 42.5], [-87.9065, 42.0334]],
                    },
                    'properties': {'summary': {'distance': 37500.0, 'duration': 2280.0}},
                },
                {
                    'type': 'Feature',
                    'geometry': {
                        'type': 'LineString',
                        'coordinates': [[-87.6298, 41.8781], [-89.0, 43.0], [-87.9065, 42.0334]],
                    },
                    'properties': {'summary': {'distance': 40000.0, 'duration': 2460.0}},
                },
            ],
        }

        def _side_effect(request, timeout=10):
            url = request.full_url
            if 'open-meteo.com' in url:
                import urllib.parse
                qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
                lats = [float(x) for x in qs['latitude'][0].split(',')]
                entries = []
                for lat in lats:
                    if lat < 41.5:
                        entries.append(no_travel)
                    elif lat > 42.6:
                        entries.append(moderate)
                    else:
                        entries.append(calm)
                return FakeHttpResponse(entries)
            return FakeHttpResponse(distinct_ors)

        mock_urlopen.side_effect = _side_effect

        response = self.client.post(self.url, self.payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['weather_status'], 'ok')
        self.assertIsNone(response.data['weather_warning'])
        self.assertEqual(response.data['checkpoint_interval_miles'], 10)
        self.assertEqual(response.data['recommended_route_index'], 2)
        self.assertIn('Route 2 (Alternative)', response.data['recommendation_reason'])

        routes = response.data['routes']
        self.assertEqual(routes[0]['weather_risk']['risk_level'], 'No Travel')
        self.assertEqual(routes[1]['weather_risk']['risk_level'], 'Low')
        self.assertEqual(routes[2]['weather_risk']['risk_level'], 'Moderate')
        self.assertGreaterEqual(len(routes[0]['weather_checkpoints']), 3)
        self.assertTrue(routes[0]['weather_checkpoints'][0]['forecast_available'])

    @patch('urllib.request.urlopen')
    def test_openmeteo_timeout_degrades_gracefully_with_routes_intact(self, mock_urlopen):
        mock_urlopen.side_effect = route_mock_urlopen(
            ors_result=make_ors_geojson(feature_count=2),
            meteo_result=socket.timeout('timed out'),
        )

        response = self.client.post(self.url, self.payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['routes_returned'], 2)
        self.assertEqual(response.data['weather_status'], 'unavailable')
        self.assertIn('timed out', response.data['weather_warning'].lower())
        self.assertIsNone(response.data['recommended_route_index'])
        self.assertEqual(response.data['routes'][0]['weather_risk']['risk_level'], 'Unknown')
        self.assertFalse(response.data['routes'][0]['weather_checkpoints'][0]['forecast_available'])

    @patch('urllib.request.urlopen')
    def test_partial_missing_forecast_sets_partial_status(self, mock_urlopen):
        times = ['2026-12-18T08:00', '2026-12-18T09:00']
        meteo_batch = [
            make_openmeteo_hourly_entry(times),
            make_openmeteo_hourly_entry(times),
            make_openmeteo_hourly_entry(
                times, temp=None, precip=None, snow=None, vis=None, wind=None, gusts=None
            ),
        ]
        mock_urlopen.side_effect = route_mock_urlopen(
            ors_result=make_ors_geojson(feature_count=1),
            meteo_result=meteo_batch,
        )

        response = self.client.post(self.url, self.payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['weather_status'], 'partial')
        self.assertIsNotNone(response.data['weather_warning'])
        self.assertEqual(response.data['routes'][0]['weather_risk']['checkpoints_evaluated'], 2)
        self.assertEqual(response.data['routes'][0]['weather_risk']['checkpoints_missing'], 1)

    @patch('urllib.request.urlopen')
    def test_eta_outside_forecast_window_marks_unavailable(self, mock_urlopen):
        times = ['2026-12-18T08:00', '2026-12-18T09:00']
        mock_urlopen.side_effect = route_mock_urlopen(
            ors_result=make_ors_geojson(feature_count=1),
            meteo_result=[make_openmeteo_hourly_entry(times)] * 3,
        )

        far_future_payload = {
            **self.payload,
            'departure_datetime': '2027-02-01T08:00:00Z',
        }
        response = self.client.post(self.url, far_future_payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['weather_status'], 'unavailable')
        self.assertEqual(response.data['routes'][0]['weather_risk']['risk_level'], 'Unknown')

    @patch('urllib.request.urlopen')
    def test_long_route_fallback_preserves_weather_enrichment(self, mock_urlopen):
        times = ['2026-12-18T08:00', '2026-12-18T09:00']
        ors_calls = {'count': 0}

        def _side_effect(request, timeout=10):
            url = request.full_url if hasattr(request, 'full_url') else str(request)
            if 'open-meteo.com' in url:
                return FakeHttpResponse([make_openmeteo_hourly_entry(times)] * 3)
            ors_calls['count'] += 1
            if ors_calls['count'] == 1:
                raise make_http_error(
                    400,
                    'Bad Request',
                    {'error': {'message': 'Route exceeds the maximum distance for alternative_routes.'}},
                )
            return FakeHttpResponse(make_ors_geojson(feature_count=1))

        mock_urlopen.side_effect = _side_effect

        response = self.client.post(self.url, self.payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['routes_returned'], 1)
        self.assertIsNotNone(response.data['warning'])
        self.assertEqual(response.data['weather_status'], 'ok')
        self.assertEqual(response.data['recommended_route_index'], 1)


@override_settings(
    OPENMETEO_BASE_URL='https://api.open-meteo.com',
    OPENMETEO_TIMEOUT_SECONDS=10,
)
class WeatherHeatmapApiTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.url = reverse('weather-heatmap')
        self.payload = {
            'min_lat': 41.7,
            'max_lat': 42.1,
            'min_lng': -88.2,
            'max_lng': -87.6,
            'reference_datetime': '2026-12-18T08:00:00Z',
            'truck_load_weight': 20.0,
        }

    def test_invalid_bounds_returns_400(self):
        response = self.client.post(
            self.url,
            {**self.payload, 'min_lat': 43.0},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('details', response.data)

    @patch('urllib.request.urlopen')
    def test_returns_49_hourly_frames_with_25_grid_points(self, mock_urlopen):
        base = datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc)
        times = [(base + timedelta(hours=h)).strftime('%Y-%m-%dT%H:%M') for h in range(49)]
        meteo_batch = [
            make_openmeteo_hourly_entry(
                times,
                temp=-1.0,
                precip=3.0,
                snow=0.6,
                vis=4000.0,
                wind=32.0,
                gusts=50.0,
            )
            for _ in range(25)
        ]
        mock_urlopen.return_value = FakeHttpResponse(meteo_batch)

        response = self.client.post(self.url, self.payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['hours_count'], 49)
        self.assertEqual(response.data['points_per_hour'], 9)
        self.assertEqual(response.data['heatmap_status'], 'ok')
        self.assertEqual(len(response.data['frames']), 49)
        self.assertEqual(response.data['frames'][0]['offset_hours'], 0)
        self.assertEqual(response.data['frames'][-1]['offset_hours'], 48)

        sample_point = response.data['frames'][0]['points'][0]
        self.assertTrue(sample_point['forecast_available'])
        self.assertEqual(sample_point['risk_level'], 'Moderate')
        self.assertEqual(sample_point['forecast']['temperature_c'], -1.0)
        self.assertEqual(mock_urlopen.call_count, 1)

    @patch('urllib.request.urlopen')
    def test_corridor_points_heatmap_builds_corridor_coverage(self, mock_urlopen):
        base = datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc)
        times = [(base + timedelta(hours=h)).strftime('%Y-%m-%dT%H:%M') for h in range(49)]
        mock_urlopen.return_value = FakeHttpResponse(
            [make_openmeteo_hourly_entry(times) for _ in range(25)]
        )

        response = self.client.post(
            self.url,
            {
                'corridor_points': [
                    [41.8781, -87.6298],
                    [41.8200, -87.8500],
                    [41.7508, -88.1535],
                ],
                'reference_datetime': '2026-12-18T08:00:00Z',
                'cargo_load_lbs': 25000,
            },
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['coverage_mode'], 'corridor')
        self.assertLessEqual(response.data['points_per_hour'], 25)

    @patch('urllib.request.urlopen')
    def test_out_of_window_reference_marks_heatmap_unavailable(self, mock_urlopen):
        times = ['2026-12-18T08:00', '2026-12-18T09:00']
        mock_urlopen.return_value = FakeHttpResponse(
            [make_openmeteo_hourly_entry(times) for _ in range(25)]
        )

        response = self.client.post(
            self.url,
            {**self.payload, 'reference_datetime': '2027-03-01T08:00:00Z'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['heatmap_status'], 'unavailable')
        self.assertFalse(response.data['frames'][0]['points'][0]['forecast_available'])
        self.assertEqual(response.data['frames'][0]['points'][0]['risk_level'], 'Unknown')

    @patch('urllib.request.urlopen')
    def test_openmeteo_timeout_returns_504(self, mock_urlopen):
        mock_urlopen.side_effect = socket.timeout('timed out')
        response = self.client.post(self.url, self.payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_504_GATEWAY_TIMEOUT)

    @patch('urllib.request.urlopen')
    def test_partial_heatmap_data_sets_partial_status(self, mock_urlopen):
        base = datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc)
        times = [(base + timedelta(hours=h)).strftime('%Y-%m-%dT%H:%M') for h in range(49)]
        meteo_batch = [make_openmeteo_hourly_entry(times) for _ in range(8)] + [
            make_openmeteo_hourly_entry(
                times, temp=None, precip=None, snow=None, vis=None, wind=None, gusts=None
            )
        ]
        mock_urlopen.return_value = FakeHttpResponse(meteo_batch)

        response = self.client.post(self.url, self.payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['heatmap_status'], 'partial')
        self.assertIsNotNone(response.data['heatmap_warning'])

    @patch('urllib.request.urlopen')
    def test_preserves_half_hour_timezone_offset_in_heatmap_timestamps(self, mock_urlopen):
        base = datetime(2026, 12, 18, 2, 0, tzinfo=timezone.utc)
        times = [(base + timedelta(hours=h)).strftime('%Y-%m-%dT%H:%M') for h in range(50)]
        mock_urlopen.return_value = FakeHttpResponse(
            [make_openmeteo_hourly_entry(times) for _ in range(25)]
        )

        # 08:00+05:30 = 02:30Z; +0h frame must stay 02:30Z (not shift by 30m to 02:00Z)
        response = self.client.post(
            self.url,
            {**self.payload, 'reference_datetime': '2026-12-18T08:00:00+05:30'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['frames'][0]['timestamp'], '2026-12-18T02:30:00+00:00')
        self.assertTrue(response.data['frames'][0]['points'][0]['forecast_available'])


@override_settings(
    OPENROUTESERVICE_API_KEY='test-ors-secret-key',
    OPENROUTESERVICE_BASE_URL='https://api.heigit.org/openrouteservice',
    OPENROUTESERVICE_GEOCODE_BASE_URL='https://api.heigit.org/pelias/v1',
    OPENROUTESERVICE_TIMEOUT_SECONDS=10,
    OPENMETEO_BASE_URL='https://api.open-meteo.com',
    OPENMETEO_TIMEOUT_SECONDS=10,
    METNORWAY_BASE_URL='https://api.met.no/weatherapi/locationforecast/2.0',
    METNORWAY_USER_AGENT='WeatherAwareTruckRoutingTest/1.0 (test@example.com)',
    METNORWAY_TIMEOUT_SECONDS=5,
)
class WeatherResilienceAndFallbackTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.routes_url = reverse('plan-routes')
        self.heatmap_url = reverse('weather-heatmap')
        self.payload = {
            'origin': {'lat': 41.8781, 'lng': -87.6298},
            'destination': {'lat': 42.0334, 'lng': -87.9065},
            'departure_datetime': '2026-12-18T08:00:00Z',
            'truck_load_weight': 25000.0,
            'weight_unit': 'lbs',
            'checkpoint_interval_miles': 10,
        }

    @patch('urllib.request.urlopen')
    def test_spatial_deduplication_and_per_cell_cache_reuse(self, mock_urlopen):
        times = ['2026-12-18T08:00', '2026-12-18T09:00', '2026-12-18T10:00']
        meteo_calls = {'count': 0}

        def _side_effect(request, timeout=10):
            url = request.full_url
            if 'open-meteo.com' in url:
                meteo_calls['count'] += 1
                # Return enough entries for however many unique cells were requested
                return FakeHttpResponse([make_openmeteo_hourly_entry(times)] * 25)
            return FakeHttpResponse(make_ors_geojson(feature_count=3))

        mock_urlopen.side_effect = _side_effect

        res1 = self.client.post(self.routes_url, self.payload, format='json')
        self.assertEqual(res1.status_code, status.HTTP_200_OK)
        self.assertEqual(meteo_calls['count'], 1)

        # Second identical route request should reuse per-cell cache with 0 Open-Meteo calls
        res2 = self.client.post(self.routes_url, self.payload, format='json')
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        self.assertEqual(meteo_calls['count'], 1)

    @patch('urllib.request.urlopen')
    def test_openmeteo_daily_429_triggers_metnorway_fallback_without_retry(self, mock_urlopen):
        times = ['2026-12-18T08:00:00Z', '2026-12-18T09:00:00Z']
        openmeteo_calls = {'count': 0}
        metno_user_agents = []

        def _side_effect(request, timeout=10):
            url = request.full_url
            if 'open-meteo.com' in url:
                openmeteo_calls['count'] += 1
                raise make_http_error(
                    429,
                    'Too Many Requests',
                    {'error': True, 'reason': 'Daily API request limit exceeded.'},
                )
            if 'api.met.no' in url:
                metno_user_agents.append(request.get_header('User-agent'))
                return FakeHttpResponse(
                    make_metnorway_payload(
                        times,
                        temp=-2.0,
                        wind_ms=10.0,  # 36 km/h = 22.37 mph
                        gust_ms=None,  # Missing gust must stay None
                        precip_mm=2.0,
                        symbol_code='snow',
                    )
                )
            return FakeHttpResponse(make_ors_geojson(feature_count=2))

        mock_urlopen.side_effect = _side_effect

        res = self.client.post(self.routes_url, self.payload, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data['weather_status'], 'ok')
        self.assertEqual(res.data['weather_providers'], ['MET Norway'])
        # Daily quota 429 must NOT retry Open-Meteo
        self.assertEqual(openmeteo_calls['count'], 1)
        self.assertTrue(all('WeatherAwareTruckRoutingTest' in ua for ua in metno_user_agents))

        cp0 = res.data['routes'][0]['weather_checkpoints'][0]
        self.assertEqual(cp0['forecast']['provider'], 'MET Norway')
        self.assertIsNone(cp0['forecast']['wind_gusts_kmh'])
        self.assertIsNone(cp0['forecast']['visibility_m'])
        self.assertEqual(cp0['forecast']['snowfall_cm'], 2.0)

        # Subsequent request skips Open-Meteo while cooldown is active
        res2 = self.client.post(
            self.heatmap_url,
            {
                'min_lat': 41.7,
                'max_lat': 42.1,
                'min_lng': -88.2,
                'max_lng': -87.6,
                'reference_datetime': '2026-12-18T08:00:00Z',
            },
            format='json',
        )
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        self.assertEqual(openmeteo_calls['count'], 1)
        self.assertEqual(res2.data['weather_providers'], ['MET Norway'])

    @patch('urllib.request.urlopen')
    def test_openmeteo_transient_429_retries_once_and_succeeds(self, mock_urlopen):
        times = ['2026-12-18T08:00', '2026-12-18T09:00']
        om_attempts = {'count': 0}

        def _side_effect(request, timeout=10):
            url = request.full_url
            if 'open-meteo.com' in url:
                om_attempts['count'] += 1
                if om_attempts['count'] == 1:
                    err = make_http_error(429, 'Too Many Requests', {'reason': 'Minutely limit'})
                    err.headers = {'Retry-After': '0'}
                    raise err
                return FakeHttpResponse([make_openmeteo_hourly_entry(times)] * 25)
            return FakeHttpResponse(make_ors_geojson(feature_count=1))

        mock_urlopen.side_effect = _side_effect

        res = self.client.post(self.routes_url, self.payload, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(om_attempts['count'], 2)
        self.assertEqual(res.data['weather_providers'], ['Open-Meteo'])

    @patch('urllib.request.urlopen')
    def test_dual_provider_failure_degrades_gracefully_never_marks_safe(self, mock_urlopen):
        def _side_effect(request, timeout=10):
            url = request.full_url
            if 'open-meteo.com' in url:
                raise make_http_error(
                    429, 'Too Many Requests', {'reason': 'Daily limit exceeded'}
                )
            if 'api.met.no' in url:
                raise make_http_error(503, 'Service Unavailable')
            return FakeHttpResponse(make_ors_geojson(feature_count=2))

        mock_urlopen.side_effect = _side_effect

        res = self.client.post(self.routes_url, self.payload, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data['weather_status'], 'unavailable')
        self.assertIsNone(res.data['recommended_route_index'])
        self.assertEqual(res.data['routes'][0]['weather_risk']['risk_level'], 'Unknown')
