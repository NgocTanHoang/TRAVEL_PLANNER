"""Weather proxy views for the API app (Open-Meteo primary + OpenWeather fallback)."""
from __future__ import annotations

from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from tools.weather_tools import get_weather_tools


class WeatherProxyView(APIView):
    """Serve current weather and multi-day forecast via Open-Meteo (with OpenWeather fallback)."""

    permission_classes = [AllowAny]

    def get(self, request):
        lat = request.query_params.get("lat")
        lon = request.query_params.get("lon")
        start_date = request.query_params.get("start_date")
        days_raw = request.query_params.get("days", "3")

        if lat is None or lon is None:
            return Response(
                {"error": "Thiếu tham số lat hoặc lon."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            lat_value = float(lat)
            lon_value = float(lon)
            days_value = max(1, min(16, int(days_raw)))
        except (TypeError, ValueError):
            return Response(
                {"error": "lat hoặc lon không hợp lệ."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        payload = get_weather_tools().get_current_weather_snapshot(
            lat_value,
            lon_value,
            start_date=start_date,
            days=days_value,
        )
        if not payload:
            return Response(
                {"error": "Không thể lấy dữ liệu thời tiết."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        return Response(payload, status=status.HTTP_200_OK)
