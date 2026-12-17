from django.urls import path

from .views import health_check, plan_routes, weather_heatmap

urlpatterns = [
    path('health/', health_check, name='health-check'),
    path('routes/', plan_routes, name='plan-routes'),
    path('weather-heatmap/', weather_heatmap, name='weather-heatmap'),
]
