"""Live weather integration using Open-Meteo Forecast API with graceful fallback."""

import time
import requests

_CACHE: dict[tuple[float, float], tuple[float, dict]] = {}
_TTL_SECONDS = 900

WMO_CODES = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Foggy",
    48: "Rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    71: "Light snow",
    73: "Moderate snow",
    75: "Heavy snow",
    80: "Rain showers",
    81: "Moderate showers",
    82: "Violent showers",
    95: "Thunderstorm",
}


def get_live_weather(latitude: float, longitude: float) -> dict:
    key = (round(float(latitude), 3), round(float(longitude), 3))
    now = time.time()
    if key in _CACHE and now - _CACHE[key][0] < _TTL_SECONDS:
        return _CACHE[key][1]

    try:
        resp = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": latitude,
                "longitude": longitude,
                "current": "temperature_2m,relative_humidity_2m,precipitation,weather_code,wind_speed_10m",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max",
                "timezone": "Asia/Kolkata",
                "forecast_days": 5,
            },
            timeout=8,
        )
        resp.raise_for_status()
        data = resp.json()
        cur = data.get("current", {})
        daily = data.get("daily", {})

        forecast = []
        dates = daily.get("time", [])
        for idx, dt in enumerate(dates):
            code = int((daily.get("weather_code") or [0])[idx] or 0)
            forecast.append({
                "date": dt,
                "condition": WMO_CODES.get(code, "Variable"),
                "weather_code": code,
                "temp_max_c": (daily.get("temperature_2m_max") or [None])[idx],
                "temp_min_c": (daily.get("temperature_2m_min") or [None])[idx],
                "precipitation_mm": (daily.get("precipitation_sum") or [0])[idx],
                "wind_max_kmh": (daily.get("wind_speed_10m_max") or [None])[idx],
            })

        cur_code = int(cur.get("weather_code", 0) or 0)
        result = {
            "available": True,
            "source": "Open-Meteo Live Forecast API",
            "fetched_at": cur.get("time"),
            "current": {
                "temperature_c": cur.get("temperature_2m"),
                "humidity_pct": cur.get("relative_humidity_2m"),
                "precipitation_mm": cur.get("precipitation"),
                "wind_speed_kmh": cur.get("wind_speed_10m"),
                "condition": WMO_CODES.get(cur_code, "Variable"),
                "weather_code": cur_code,
            },
            "forecast": forecast,
        }
        _CACHE[key] = (now, result)
        return result
    except Exception as exc:
        return {
            "available": False,
            "source": "Open-Meteo Live Forecast API",
            "error": f"Live weather temporarily unavailable ({type(exc).__name__}). Refer to SeasonSmart historical climate insights below.",
            "current": None,
            "forecast": [],
        }
