from datetime import datetime, timezone

from django.conf import settings
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .serializers import RouteRequestSerializer, WeatherHeatmapRequestSerializer
from .services.openmeteo import OpenMeteoError, OpenMeteoTimeoutError
from .services.openrouteservice import (
    LocationNotFoundError,
    OpenRouteServiceError,
    OpenRouteServiceTimeoutError,
    RouteNotFoundError,
    RoutingConfigurationError,
    get_truck_routes,
)
from .services.weather_heatmap import get_weather_heatmap
from .services.weather_routing import enrich_routes_with_weather


@api_view(['GET'])
def health_check(request):
    """Return basic service health metadata for verifying frontend-backend connectivity."""
    return Response(
        {
            'status': 'ok',
            'service': 'weather-aware-truck-routing-api',
            'environment': settings.ENVIRONMENT,
            'timestamp': datetime.now(timezone.utc).isoformat(),
        }
    )


@api_view(['POST'])
def plan_routes(request):
    """
    Calculate up to three alternative truck routes via OpenRouteService
    using origin, destination, departure date/time, and truck load weight.
    """
    serializer = RouteRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(
            {
                'error': 'Invalid routing request parameters.',
                'details': serializer.errors,
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    validated = serializer.validated_data

    try:
        route_data = get_truck_routes(
            origin=validated['origin'],
            destination=validated['destination'],
            departure_dt=validated['departure_datetime'],
            weight_metric_tons=validated['weight_metric_tons'],
        )
    except RoutingConfigurationError as exc:
        return Response({'error': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
    except (LocationNotFoundError, RouteNotFoundError) as exc:
        return Response({'error': str(exc)}, status=status.HTTP_404_NOT_FOUND)
    except OpenRouteServiceTimeoutError as exc:
        return Response({'error': str(exc)}, status=status.HTTP_504_GATEWAY_TIMEOUT)
    except OpenRouteServiceError as exc:
        return Response({'error': str(exc)}, status=status.HTTP_502_BAD_GATEWAY)

    route_data['truck_load_weight'] = {
        'value': validated['truck_load_weight'],
        'unit': validated.get('weight_unit', 'tons'),
        'metric_tons': round(validated['cargo_load_lbs'] / 2204.62262185, 2),
        'lbs': validated['cargo_load_lbs'],
    }
    route_data['gross_vehicle_weight'] = validated['gross_weight_resolved']

    interval_miles = int(validated.get('checkpoint_interval_miles', 25))
    if validated.get('include_weather', True):
        enrich_routes_with_weather(
            route_data=route_data,
            departure_dt=validated['departure_datetime'],
            cargo_load_lbs=validated['cargo_load_lbs'],
            interval_miles=interval_miles,
        )
    else:
        route_data['checkpoint_interval_miles'] = interval_miles
        route_data['weather_status'] = 'skipped'
        route_data['weather_warning'] = None
        route_data['recommended_route_index'] = None
        route_data['recommendation_reason'] = None

    return Response(route_data, status=status.HTTP_200_OK)


@api_view(['POST'])
def weather_heatmap(request):
    """
    Return a 0-48 hour regional weather risk grid for the requested bounding box
    using real Open-Meteo hourly forecast data.
    """
    serializer = WeatherHeatmapRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(
            {
                'error': 'Invalid weather heatmap request parameters.',
                'details': serializer.errors,
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    validated = serializer.validated_data

    try:
        heatmap_data = get_weather_heatmap(
            min_lat=validated.get('min_lat'),
            max_lat=validated.get('max_lat'),
            min_lng=validated.get('min_lng'),
            max_lng=validated.get('max_lng'),
            reference_dt=validated['reference_datetime'],
            cargo_load_lbs=validated.get('cargo_load_lbs', 20000.0),
            corridor_points=validated.get('corridor_points'),
        )
    except OpenMeteoTimeoutError as exc:
        return Response({'error': str(exc)}, status=status.HTTP_504_GATEWAY_TIMEOUT)
    except OpenMeteoError as exc:
        return Response({'error': str(exc)}, status=status.HTTP_502_BAD_GATEWAY)

    return Response(heatmap_data, status=status.HTTP_200_OK)
