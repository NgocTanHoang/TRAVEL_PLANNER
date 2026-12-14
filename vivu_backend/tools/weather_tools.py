"""Weather Tools - Open-Meteo primary keyless provider with optional OpenWeather fallback."""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import requests

try:
    from utils.cache import cache_get, cache_set, generate_cache_key
    CACHE_AVAILABLE = True
except ImportError:
    CACHE_AVAILABLE = False
    cache_get = cache_set = generate_cache_key = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
OPENWEATHER_CURRENT_URL = "https://api.openweathermap.org/data/2.5/weather"
WEATHER_CACHE_TTL_SECONDS = 6 * 3600  # 6 hours

WMO_WEATHER_MAP: Dict[int, Dict[str, str]] = {
    0: {"main": "Clear", "description": "Trời quang đãng"},
    1: {"main": "Clear", "description": "Ít mây, trời nắng"},
    2: {"main": "Clouds", "description": "Có mây rải rác"},
    3: {"main": "Clouds", "description": "Nhiều mây"},
    45: {"main": "Fog", "description": "Sương mù nhẹ"},
    48: {"main": "Fog", "description": "Sương mù dày"},
    51: {"main": "Drizzle", "description": "Mưa phùn nhẹ"},
    53: {"main": "Drizzle", "description": "Mưa phùn vừa"},
    55: {"main": "Drizzle", "description": "Mưa phùn dày"},
    61: {"main": "Rain", "description": "Mưa rào nhẹ"},
    63: {"main": "Rain", "description": "Mưa vừa"},
    65: {"main": "Rain", "description": "Mưa to"},
    80: {"main": "Rain", "description": "Mưa rào rải rác"},
    81: {"main": "Rain", "description": "Mưa rào vừa"},
    82: {"main": "Rain", "description": "Mưa rào lớn"},
    95: {"main": "Thunderstorm", "description": "Dông"},
    96: {"main": "Thunderstorm", "description": "Dông kèm mưa đá nhẹ"},
    99: {"main": "Thunderstorm", "description": "Dông mạnh kèm mưa đá"},
}


def describe_wmo_code(code: Optional[int]) -> Dict[str, str]:
    try:
        int_code = int(code) if code is not None else 1
    except (TypeError, ValueError):
        int_code = 1
    if int_code in WMO_WEATHER_MAP:
        return WMO_WEATHER_MAP[int_code]
    if int_code >= 95:
        return {"main": "Thunderstorm", "description": "Có dông"}
    if int_code >= 61:
        return {"main": "Rain", "description": "Có mưa"}
    if int_code >= 51:
        return {"main": "Drizzle", "description": "Có mưa phùn"}
    if int_code >= 45:
        return {"main": "Fog", "description": "Có sương mù"}
    if int_code >= 2:
        return {"main": "Clouds", "description": "Nhiều mây"}
    return {"main": "Clear", "description": "Trời quang đãng"}


def build_day_weather_entry(
    *,
    date_str: str,
    temp_min_c: Optional[float],
    temp_max_c: Optional[float],
    humidity_pct: Optional[float],
    rain_probability_pct: Optional[float],
    wind_speed_kmh: Optional[float],
    weather_code: Optional[int],
    precipitation_mm: Optional[float] = None,
    provider: str = "open-meteo",
) -> Dict[str, Any]:
    wmo = describe_wmo_code(weather_code)
    rain_prob = int(round(float(rain_probability_pct))) if rain_probability_pct is not None else 0
    precip_val = round(float(precipitation_mm), 1) if precipitation_mm is not None else 0.0
    wind_val = round(float(wind_speed_kmh), 1) if wind_speed_kmh is not None else None
    int_code = int(weather_code) if weather_code is not None else 1

    if precip_val >= 10.0 or (rain_prob >= 70 and int_code >= 63) or int_code >= 81 or (wind_val is not None and wind_val >= 40.0):
        rain_severity = "heavy"
    elif precip_val >= 4.0 or rain_prob >= 60 or int_code >= 61:
        rain_severity = "moderate"
    elif rain_prob >= 35 or (51 <= int_code <= 55) or precip_val > 0.0:
        rain_severity = "light"
    else:
        rain_severity = "clear"

    is_ideal = rain_prob < 50 and int_code < 61 and precip_val < 4.0
    if is_ideal:
        status_label = "Thời tiết tốt"
        if rain_severity == "light":
            advice = "Có thể có mưa nhẹ thoáng qua; vẫn tham quan ngoài trời bình thường và mang theo ô nhỏ."
        else:
            advice = "Thuận lợi cho tham quan ngoài trời, dạo biển và chụp ảnh."
    else:
        status_label = "Thời tiết không lý tưởng"
        advice = "Nên ưu tiên hoạt động trong nhà như bảo tàng, trung tâm thương mại và mang theo áo mưa/ô."

    return {
        "date": date_str,
        "temp_min_c": round(float(temp_min_c), 1) if temp_min_c is not None else None,
        "temp_max_c": round(float(temp_max_c), 1) if temp_max_c is not None else None,
        "humidity_pct": int(round(float(humidity_pct))) if humidity_pct is not None else None,
        "rain_probability_pct": rain_prob,
        "precipitation_mm": precip_val,
        "rain_severity": rain_severity,
        "wind_speed_kmh": wind_val,
        "weather_code": int_code,
        "condition": wmo["description"],
        "condition_main": wmo["main"],
        "status": status_label,
        "is_ideal": is_ideal,
        "advice": advice,
        "provider": provider,
    }


class WeatherTools:
    """Open-Meteo primary keyless weather tool with 6h caching & OpenWeather fallback."""

    def fetch_open_meteo_payload(self, lat: float, lon: float) -> Optional[Dict[str, Any]]:
        cache_key = None
        if CACHE_AVAILABLE and generate_cache_key and cache_get:
            cache_key = generate_cache_key("open_meteo_forecast", round(float(lat), 3), round(float(lon), 3))
            cached = cache_get(cache_key)
            if isinstance(cached, dict) and cached.get("daily"):
                return cached

        try:
            resp = requests.get(
                OPEN_METEO_FORECAST_URL,
                params={
                    "latitude": round(float(lat), 4),
                    "longitude": round(float(lon), 4),
                    "daily": ",".join([
                        "weather_code",
                        "temperature_2m_max",
                        "temperature_2m_min",
                        "precipitation_probability_max",
                        "precipitation_sum",
                        "wind_speed_10m_max",
                        "relative_humidity_2m_mean",
                    ]),
                    "current": ",".join([
                        "temperature_2m",
                        "relative_humidity_2m",
                        "wind_speed_10m",
                        "weather_code",
                    ]),
                    "timezone": "Asia/Ho_Chi_Minh",
                    "forecast_days": 16,
                },
                timeout=6,
            )
            resp.raise_for_status()
            payload = resp.json()
            if isinstance(payload, dict) and payload.get("daily"):
                if CACHE_AVAILABLE and cache_key and cache_set:
                    cache_set(cache_key, payload, ttl=WEATHER_CACHE_TTL_SECONDS)
                return payload
        except Exception as exc:
            logger.warning("Open-Meteo forecast failed for (%.4f, %.4f): %s", lat, lon, exc)
        return None

    def get_daily_forecast(
        self,
        lat: float,
        lon: float,
        start_date: Optional[str] = None,
        days: int = 3,
    ) -> List[Dict[str, Any]]:
        days = max(1, int(days or 1))
        if start_date:
            try:
                base_dt = datetime.strptime(str(start_date)[:10], "%Y-%m-%d").date()
            except ValueError:
                base_dt = datetime.utcnow().date()
        else:
            base_dt = datetime.utcnow().date()

        payload = self.fetch_open_meteo_payload(lat, lon)
        by_date: Dict[str, Dict[str, Any]] = {}
        if payload:
            daily = payload.get("daily") or {}
            dates = daily.get("time") or []
            codes = daily.get("weather_code") or []
            tmax = daily.get("temperature_2m_max") or []
            tmin = daily.get("temperature_2m_min") or []
            rain = daily.get("precipitation_probability_max") or []
            precip = daily.get("precipitation_sum") or []
            wind = daily.get("wind_speed_10m_max") or []
            hum = daily.get("relative_humidity_2m_mean") or []
            for idx, d_str in enumerate(dates):
                by_date[str(d_str)] = build_day_weather_entry(
                    date_str=str(d_str),
                    temp_min_c=tmin[idx] if idx < len(tmin) else None,
                    temp_max_c=tmax[idx] if idx < len(tmax) else None,
                    humidity_pct=hum[idx] if idx < len(hum) else None,
                    rain_probability_pct=rain[idx] if idx < len(rain) else 0,
                    precipitation_mm=precip[idx] if idx < len(precip) else None,
                    wind_speed_kmh=wind[idx] if idx < len(wind) else None,
                    weather_code=codes[idx] if idx < len(codes) else 1,
                    provider="open-meteo",
                )

        forecast: List[Dict[str, Any]] = []
        fallback_entries = list(by_date.values())
        for idx in range(days):
            target_date = (base_dt + timedelta(days=idx)).strftime("%Y-%m-%d")
            if target_date in by_date:
                forecast.append(by_date[target_date])
            elif fallback_entries:
                template = dict(fallback_entries[idx % len(fallback_entries)])
                template["date"] = target_date
                template["provider"] = "open-meteo-seasonal"
                forecast.append(template)
            else:
                forecast.append(
                    build_day_weather_entry(
                        date_str=target_date,
                        temp_min_c=24.0,
                        temp_max_c=31.0,
                        humidity_pct=75,
                        rain_probability_pct=20,
                        wind_speed_kmh=12.0,
                        weather_code=2,
                        provider="estimated",
                    )
                )
        return forecast

    def get_current_weather_snapshot(
        self,
        lat: float,
        lon: float,
        start_date: Optional[str] = None,
        days: int = 3,
    ) -> Optional[Dict[str, Any]]:
        payload = self.fetch_open_meteo_payload(lat, lon)
        daily_forecast = self.get_daily_forecast(lat, lon, start_date=start_date, days=days)
        if payload:
            current = payload.get("current") or {}
            wmo = describe_wmo_code(current.get("weather_code"))
            temp = current.get("temperature_2m")
            if temp is None and daily_forecast:
                temp = daily_forecast[0].get("temp_max_c") or 28.0
            humidity = current.get("relative_humidity_2m")
            if humidity is None and daily_forecast:
                humidity = daily_forecast[0].get("humidity_pct") or 75
            wind_kmh = float(current.get("wind_speed_10m") or 0.0)
            return {
                "coord": {"lat": float(lat), "lon": float(lon)},
                "main": {
                    "temp": round(float(temp or 28.0), 1),
                    "humidity": int(round(float(humidity or 75))),
                },
                "wind": {"speed": round(wind_kmh / 3.6, 1)},
                "weather": [{"main": wmo["main"], "description": wmo["description"]}],
                "daily_forecast": daily_forecast,
                "provider": "open-meteo",
            }

        api_key = os.getenv("OPENWEATHER_API_KEY", "").strip()
        if api_key:
            try:
                resp = requests.get(
                    OPENWEATHER_CURRENT_URL,
                    params={"lat": lat, "lon": lon, "appid": api_key, "units": "metric", "lang": "vi"},
                    timeout=6,
                )
                if resp.ok:
                    ow_data = resp.json()
                    if isinstance(ow_data, dict):
                        ow_data["daily_forecast"] = daily_forecast
                        ow_data["provider"] = "openweather"
                        return ow_data
            except Exception as exc:
                logger.warning("OpenWeather fallback failed for (%.4f, %.4f): %s", lat, lon, exc)

        if daily_forecast:
            first = daily_forecast[0]
            return {
                "coord": {"lat": float(lat), "lon": float(lon)},
                "main": {
                    "temp": first.get("temp_max_c") or 28.0,
                    "humidity": first.get("humidity_pct") or 75,
                },
                "wind": {"speed": round(float(first.get("wind_speed_kmh") or 10.0) / 3.6, 1)},
                "weather": [{"main": first.get("condition_main", "Clouds"), "description": first.get("condition", "Có mây")}],
                "daily_forecast": daily_forecast,
                "provider": first.get("provider", "estimated"),
            }
        return None


_weather_tools: Optional[WeatherTools] = None


def get_weather_tools() -> WeatherTools:
    global _weather_tools
    if _weather_tools is None:
        _weather_tools = WeatherTools()
    return _weather_tools
