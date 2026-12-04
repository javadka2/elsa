"""Weather from Open-Meteo (free, no API key). The only network call is the city name + coordinates."""
from __future__ import annotations

import httpx

from config import HOME_CITY
from tools.mac.common import msg

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# WMO weather codes -> (fa, en)
WMO = {
    0: ("آفتابی", "clear sky"), 1: ("تقریباً صاف", "mostly clear"), 2: ("کمی ابری", "partly cloudy"),
    3: ("ابری", "overcast"), 45: ("مه‌آلود", "fog"), 48: ("مه یخ‌زده", "rime fog"),
    51: ("نم‌نم باران", "light drizzle"), 53: ("نم‌نم باران", "drizzle"), 55: ("نم‌نم شدید", "heavy drizzle"),
    61: ("باران ملایم", "light rain"), 63: ("باران", "rain"), 65: ("باران شدید", "heavy rain"),
    71: ("برف ملایم", "light snow"), 73: ("برف", "snow"), 75: ("برف شدید", "heavy snow"),
    80: ("رگبار", "rain showers"), 81: ("رگبار", "rain showers"), 82: ("رگبار شدید", "violent showers"),
    95: ("رعد و برق", "thunderstorm"), 96: ("رعد و برق با تگرگ", "thunderstorm with hail"), 99: ("رعد و برق با تگرگ", "thunderstorm with hail"),
}


def describe(code: int, language: str) -> str:
    fa, en = WMO.get(int(code), ("نامشخص", "unknown"))
    return en if language == "en" else fa


async def _get_json(url: str, params: dict) -> dict:
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        return response.json()


def format_weather(place: str, data: dict, days: int, language: str) -> str:
    current = data["current"]
    lines = [
        msg(
            language,
            f"هوای {place} الان: {describe(current['weather_code'], language)}، {current['temperature_2m']:.0f}° (حس {current['apparent_temperature']:.0f}°)، رطوبت {current['relative_humidity_2m']}٪، باد {current['wind_speed_10m']:.0f} km/h",
            f"Weather in {place} now: {describe(current['weather_code'], language)}, {current['temperature_2m']:.0f}° (feels {current['apparent_temperature']:.0f}°), humidity {current['relative_humidity_2m']}%, wind {current['wind_speed_10m']:.0f} km/h",
        )
    ]
    daily = data.get("daily", {})
    for index in range(min(days, len(daily.get("time", [])))):
        lines.append(
            msg(
                language,
                f"{daily['time'][index]}: {describe(daily['weather_code'][index], language)}، {daily['temperature_2m_min'][index]:.0f}° تا {daily['temperature_2m_max'][index]:.0f}°، احتمال بارش {daily['precipitation_probability_max'][index] or 0}٪",
                f"{daily['time'][index]}: {describe(daily['weather_code'][index], language)}, {daily['temperature_2m_min'][index]:.0f}° to {daily['temperature_2m_max'][index]:.0f}°, rain chance {daily['precipitation_probability_max'][index] or 0}%",
            )
        )
    return "\n".join(lines)


async def get_weather(city: str = "", days: int = 1, language: str = "fa") -> str:
    city = (city or HOME_CITY).strip()
    if not city:
        return msg(language, "کدوم شهر؟ (یا HOME_CITY رو توی .env بذار.)", "Which city? (Or set HOME_CITY in .env.)")
    days = max(1, min(int(days), 7))
    try:
        found = (await _get_json(GEOCODE_URL, {"name": city, "count": 1, "language": "en"})).get("results") or []
        if not found:
            return msg(language, f"شهر «{city}» رو پیدا نکردم.", f"I couldn't find the city “{city}”.")
        place = found[0]
        data = await _get_json(
            FORECAST_URL,
            {
                "latitude": place["latitude"], "longitude": place["longitude"], "timezone": "auto", "forecast_days": days,
                "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            },
        )
    except Exception as error:
        return msg(language, f"به سرویس آب‌وهوا وصل نشدم: {error}", f"I couldn't reach the weather service: {error}")
    return format_weather(place.get("name", city), data, days, language)
