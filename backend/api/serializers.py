from datetime import timezone
import math

from rest_framework import serializers

LBS_TO_METRIC_TONS = 0.00045359237
KG_TO_METRIC_TONS = 0.001
METRIC_TONS_TO_LBS = 2204.62262185
KG_TO_LBS = 2.20462262185
MIN_TRUCK_METRIC_TONS = 0.1
MAX_TRUCK_METRIC_TONS = 100.0


def _convert_weight(value, unit):
    """Return (metric_tons, lbs) for a positive weight value in tons, lbs, or kg."""
    if unit == 'lbs':
        return value * LBS_TO_METRIC_TONS, value
    if unit == 'kg':
        return value * KG_TO_METRIC_TONS, value * KG_TO_LBS
    return value, value * METRIC_TONS_TO_LBS


class LocationField(serializers.Field):
    """Accept either a place/address string or a {'lat': ..., 'lng'/'lon': ...} object."""

    def to_internal_value(self, data):
        if isinstance(data, str):
            cleaned = data.strip()
            if len(cleaned) < 2:
                raise serializers.ValidationError('Location string must be at least 2 characters.')
            return cleaned

        if isinstance(data, dict):
            lat_raw = data.get('lat')
            lng_raw = data.get('lng', data.get('lon'))
            if lat_raw is None or lng_raw is None:
                raise serializers.ValidationError(
                    "Coordinate object must include 'lat' and 'lng' (or 'lon')."
                )
            if isinstance(lat_raw, bool) or isinstance(lng_raw, bool):
                raise serializers.ValidationError('Coordinates must be numbers, not booleans.')
            try:
                lat = float(lat_raw)
                lng = float(lng_raw)
            except (TypeError, ValueError) as exc:
                raise serializers.ValidationError('Coordinates must be valid numbers.') from exc

            if not (math.isfinite(lat) and math.isfinite(lng)):
                raise serializers.ValidationError('Coordinates must be finite numbers.')
            if not (-90.0 <= lat <= 90.0):
                raise serializers.ValidationError('Latitude must be between -90 and 90.')
            if not (-180.0 <= lng <= 180.0):
                raise serializers.ValidationError('Longitude must be between -180 and 180.')

            return {'lat': lat, 'lng': lng}

        raise serializers.ValidationError(
            "Location must be a place name string or an object with 'lat' and 'lng'."
        )


class RouteRequestSerializer(serializers.Serializer):
    """Validate truck routing parameters before calling OpenRouteService."""

    origin = LocationField()
    destination = LocationField()
    departure_datetime = serializers.DateTimeField()
    truck_load_weight = serializers.FloatField()
    weight_unit = serializers.ChoiceField(
        choices=['tons', 'lbs', 'kg'],
        default='tons',
        required=False,
    )
    gross_vehicle_weight = serializers.FloatField(required=False, allow_null=True)
    gross_weight_unit = serializers.ChoiceField(
        choices=['tons', 'lbs', 'kg'],
        default='tons',
        required=False,
    )
    checkpoint_interval_miles = serializers.ChoiceField(
        choices=[10, 25, 50],
        default=25,
        required=False,
    )
    include_weather = serializers.BooleanField(default=True, required=False)

    def validate_departure_datetime(self, value):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value

    def validate_truck_load_weight(self, value):
        if not math.isfinite(value) or value <= 0:
            raise serializers.ValidationError('Cargo load weight must be a positive number.')
        return value

    def validate_gross_vehicle_weight(self, value):
        if value is not None and (not math.isfinite(value) or value <= 0):
            raise serializers.ValidationError('Gross vehicle weight must be a positive number.')
        return value

    def validate(self, attrs):
        origin = attrs['origin']
        destination = attrs['destination']

        if isinstance(origin, str) and isinstance(destination, str):
            if origin.casefold() == destination.casefold():
                raise serializers.ValidationError('Origin and destination must be different.')
        elif isinstance(origin, dict) and isinstance(destination, dict):
            if abs(origin['lat'] - destination['lat']) < 1e-5 and abs(origin['lng'] - destination['lng']) < 1e-5:
                raise serializers.ValidationError('Origin and destination coordinates must be different.')

        cargo_unit = attrs.get('weight_unit', 'tons')
        cargo_weight = attrs['truck_load_weight']
        cargo_tons, cargo_lbs = _convert_weight(cargo_weight, cargo_unit)

        if not (MIN_TRUCK_METRIC_TONS <= cargo_tons <= MAX_TRUCK_METRIC_TONS):
            raise serializers.ValidationError(
                {
                    'truck_load_weight': (
                        f'Converted cargo weight ({cargo_tons:.2f} metric tons) must be between '
                        f'{MIN_TRUCK_METRIC_TONS} and {MAX_TRUCK_METRIC_TONS} metric tons.'
                    )
                }
            )

        gross_weight = attrs.get('gross_vehicle_weight')
        gross_unit = attrs.get('gross_weight_unit', 'tons')
        if gross_weight is not None:
            gross_tons, gross_lbs = _convert_weight(gross_weight, gross_unit)
            if not (MIN_TRUCK_METRIC_TONS <= gross_tons <= MAX_TRUCK_METRIC_TONS):
                raise serializers.ValidationError(
                    {
                        'gross_vehicle_weight': (
                            f'Converted gross weight ({gross_tons:.2f} metric tons) must be between '
                            f'{MIN_TRUCK_METRIC_TONS} and {MAX_TRUCK_METRIC_TONS} metric tons.'
                        )
                    }
                )
        else:
            gross_tons = cargo_tons
            gross_lbs = cargo_lbs
            gross_weight = cargo_weight
            gross_unit = cargo_unit

        attrs['cargo_load_lbs'] = round(cargo_lbs, 2)
        attrs['weight_metric_tons'] = round(gross_tons, 2)
        attrs['gross_weight_resolved'] = {
            'value': gross_weight,
            'unit': gross_unit,
            'metric_tons': round(gross_tons, 2),
            'lbs': round(gross_lbs, 2),
        }
        return attrs


class WeatherHeatmapRequestSerializer(serializers.Serializer):
    """Validate corridor points or bounding box and reference time for 0-48h weather heatmap."""

    corridor_points = serializers.ListField(
        child=serializers.ListField(
            child=serializers.FloatField(),
            min_length=2,
            max_length=2,
        ),
        min_length=2,
        max_length=200,
        required=False,
    )
    min_lat = serializers.FloatField(min_value=-85.0, max_value=85.0, required=False)
    max_lat = serializers.FloatField(min_value=-85.0, max_value=85.0, required=False)
    min_lng = serializers.FloatField(min_value=-180.0, max_value=180.0, required=False)
    max_lng = serializers.FloatField(min_value=-180.0, max_value=180.0, required=False)
    reference_datetime = serializers.DateTimeField()
    cargo_load_lbs = serializers.FloatField(min_value=0.0, default=20000.0, required=False)
    truck_load_weight = serializers.FloatField(
        min_value=MIN_TRUCK_METRIC_TONS,
        max_value=MAX_TRUCK_METRIC_TONS,
        required=False,
    )

    def validate_reference_datetime(self, value):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value

    def validate(self, attrs):
        corridor_points = attrs.get('corridor_points')
        if corridor_points:
            cleaned = []
            for pt in corridor_points:
                lat, lng = float(pt[0]), float(pt[1])
                if not (math.isfinite(lat) and math.isfinite(lng)):
                    raise serializers.ValidationError({'corridor_points': 'Coordinates must be finite.'})
                if not (-85.0 <= lat <= 85.0 and -180.0 <= lng <= 180.0):
                    raise serializers.ValidationError({'corridor_points': 'Coordinates out of range.'})
                cleaned.append((lat, lng))
            attrs['corridor_points'] = cleaned
        else:
            required_bbox = ('min_lat', 'max_lat', 'min_lng', 'max_lng')
            missing = [k for k in required_bbox if attrs.get(k) is None]
            if missing:
                raise serializers.ValidationError(
                    {k: 'Provide either corridor_points or full bounding box coordinates.' for k in missing}
                )
            for key in required_bbox:
                if not math.isfinite(attrs[key]):
                    raise serializers.ValidationError({key: 'Must be a finite number.'})
            if attrs['min_lat'] > attrs['max_lat']:
                raise serializers.ValidationError(
                    {'min_lat': 'min_lat must be less than or equal to max_lat.'}
                )
            if attrs['min_lng'] > attrs['max_lng']:
                raise serializers.ValidationError(
                    {'min_lng': 'min_lng must be less than or equal to max_lng.'}
                )

        if 'cargo_load_lbs' not in attrs and attrs.get('truck_load_weight') is not None:
            attrs['cargo_load_lbs'] = attrs['truck_load_weight'] * METRIC_TONS_TO_LBS
        return attrs
