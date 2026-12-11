"""Weather of one city for the card above the menu and the forecast window.

The server asks Open-Meteo (free, no key) and caches the answer for everyone:
visitors' browsers never contact the weather service and nothing about a
visitor is sent. If the service cannot be reached the card shows only the
date and time. The city is set by WEATHER_LATITUDE / WEATHER_LONGITUDE /
WEATHER_TIMEZONE in settings (Tashkent by default).
"""
import requests
from django.conf import settings
from django.core.cache import cache

API_URL = "https://api.open-meteo.com/v1/forecast"
CURRENT_SECONDS = 15 * 60
FORECAST_SECONDS = 30 * 60
RETRY_SECONDS = 2 * 60  # after a failure: do not ask again on every page view


def _place():
    return {
        "latitude": float(getattr(settings, "WEATHER_LATITUDE", 41.31)),
        "longitude": float(getattr(settings, "WEATHER_LONGITUDE", 69.28)),
        "timezone": getattr(settings, "WEATHER_TIMEZONE", "Asia/Tashkent"),
    }


def _cached(key, seconds, params, parse, timeout):
    cached = cache.get(key)
    if cached is not None:
        return cached or None
    try:
        response = requests.get(API_URL, params={**_place(), **params}, timeout=timeout)
        response.raise_for_status()
        data = parse(response.json())
    except (requests.RequestException, KeyError, IndexError, TypeError, ValueError):
        data = {}
    cache.set(key, data, seconds if data else RETRY_SECONDS)
    return data or None


def _parse_current(raw):
    current = raw["current"]
    return {
        "temp": round(current["temperature_2m"]),
        "code": int(current["weather_code"]),
        "day": bool(current["is_day"]),
    }


def current_weather():
    """{"temp", "code", "day"} or None when the service is unavailable."""
    return _cached(
        "weather-current-v2", CURRENT_SECONDS,
        {"current": "temperature_2m,weather_code,is_day"}, _parse_current, 4,
    )


def _round(value, digits=0):
    return None if value is None else (round(value, digits) if digits else round(value))


def parse_forecast(raw):
    """Open-Meteo answer -> what the weather window shows."""
    cur, hourly, daily = raw["current"], raw["hourly"], raw["daily"]
    hour_now = cur["time"][:13]
    start = next((i for i, moment in enumerate(hourly["time"]) if moment[:13] >= hour_now), 0)
    hours = [{
        "time": hourly["time"][i][11:16], "temp": _round(hourly["temperature_2m"][i]),
        "code": hourly["weather_code"][i], "day": bool(hourly["is_day"][i]),
        "rain": hourly["precipitation_probability"][i],
    } for i in range(start, min(start + 24, len(hourly["time"])))]
    days = [{
        "date": moment, "code": daily["weather_code"][i], "max": _round(daily["temperature_2m_max"][i]),
        "min": _round(daily["temperature_2m_min"][i]), "rain": daily["precipitation_probability_max"][i],
        "sunrise": (daily["sunrise"][i] or "")[11:16], "sunset": (daily["sunset"][i] or "")[11:16],
        "uv": _round(daily["uv_index_max"][i], 1),
    } for i, moment in enumerate(daily["time"])]
    return {
        "current": {
            "temp": _round(cur["temperature_2m"]), "feels": _round(cur["apparent_temperature"]),
            "humidity": cur["relative_humidity_2m"], "wind": _round(cur["wind_speed_10m"]),
            "wind_dir": cur["wind_direction_10m"], "pressure": _round(cur["pressure_msl"]),
            "code": cur["weather_code"], "day": bool(cur.get("is_day", 1)), "time": cur["time"][11:16],
        },
        "hours": hours, "days": days,
    }


def weather_forecast():
    """Now, the next 24 hours and 10 days, or None when the service is unavailable."""
    return _cached(
        "weather-forecast-v2", FORECAST_SECONDS,
        {
            "forecast_days": 10,
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,"
                       "wind_direction_10m,pressure_msl,weather_code,is_day",
            "hourly": "temperature_2m,weather_code,is_day,precipitation_probability",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,"
                     "sunrise,sunset,uv_index_max",
        },
        parse_forecast, 6,
    )
