"""Live Open-Meteo weather plugin providing ambient temperature + rain/summer costumes."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

import httpx

from app.core.plugin_base import BasePlugin, PluginContext, Scenario

logger = logging.getLogger(__name__)

WMO_CODES: dict[int, tuple[str, bool, bool, bool]] = {
    0: ("Clear", False, False, False),
    1: ("Mostly Clear", False, False, False),
    2: ("Partly Cloudy", False, False, False),
    3: ("Overcast", False, False, False),
    45: ("Fog", False, False, False),
    48: ("Rime Fog", False, False, False),
    51: ("Light Drizzle", True, False, False),
    53: ("Drizzle", True, False, False),
    55: ("Dense Drizzle", True, False, False),
    61: ("Light Rain", True, False, False),
    63: ("Rain", True, False, False),
    65: ("Heavy Rain", True, True, False),
    71: ("Light Snow", False, False, True),
    73: ("Snow", False, False, True),
    75: ("Heavy Snow", False, False, True),
    80: ("Rain Showers", True, False, False),
    81: ("Moderate Showers", True, False, False),
    82: ("Heavy Showers", True, True, False),
    95: ("Thunderstorm", True, True, False),
}


class Plugin(BasePlugin):
    async def fetch_context(
        self, now: datetime, settings: dict[str, Any]
    ) -> PluginContext | None:
        city = str(settings.get("city", "Stockholm"))
        lat = float(settings.get("latitude", 59.3293))
        lon = float(settings.get("longitude", 18.0686))
        hot_c = float(settings.get("hot_threshold_c", 24))
        melt_c = float(settings.get("melting_threshold_c", 28))

        url = "https://api.open-meteo.com/v1/forecast"
        params = {
            "latitude": lat,
            "longitude": lon,
            "current": "temperature_2m,apparent_temperature,precipitation,rain,weather_code,wind_speed_10m",
            "timezone": "auto",
        }

        try:
            async with httpx.AsyncClient(timeout=7.0) as client:
                resp = await client.get(url, params=params)
                resp.raise_for_status()
                cur = resp.json().get("current", {})
        except Exception as exc:
            logger.warning("weather_outfits Open-Meteo fetch failed: %s", exc)
            return None

        temp_c = cur.get("temperature_2m")
        feels_c = cur.get("apparent_temperature")
        precip = float(cur.get("precipitation") or 0.0)
        rain = float(cur.get("rain") or 0.0)
        wind = float(cur.get("wind_speed_10m") or 0.0)
        wcode = int(cur.get("weather_code") or 0)

        condition, code_rain, code_heavy, code_snow = WMO_CODES.get(
            wcode, ("Cloudy", False, False, False)
        )
        is_raining = code_rain or rain >= 0.2 or (precip >= 0.3 and not code_snow)
        is_heavy = code_heavy or rain >= 4.0 or precip >= 5.0

        ambient = {
            "city": city,
            "temperature_c": round(float(temp_c), 1) if temp_c is not None else None,
            "apparent_temperature_c": round(float(feels_c), 1) if feels_c is not None else None,
            "weather_condition": condition,
            "wind_speed_kmh": round(wind, 1),
            "precipitation_mm": round(precip, 1),
        }

        if is_heavy:
            return PluginContext(
                badge="STORM",
                summary=f"Heavy rain in {city} ({ambient['temperature_c']}C, {precip:.1f}mm).",
                details="Torrential rain outside. Perfect excuse to stay glued to the keyboard.",
                preferred_emotion="rain_drenched",
                fallback_captions=[
                    f"Heavy rain in {city}. Officially cancelling all errands.",
                    "Drenched outside, warm mechanical keyboard inside. Easy call.",
                ],
                triggers_costume=True,
                ambient_data=ambient,
            )

        if is_raining:
            return PluginContext(
                badge="RAIN",
                summary=f"Rainy weather in {city} ({ambient['temperature_c']}C, {condition}).",
                details="Umbrella weather — cozy indoor coding session.",
                preferred_emotion="rain_umbrella",
                fallback_captions=[
                    f"Rainy skies over {city}. Perfect excuse for another mug.",
                    "Umbrella ready, but honestly staying inside wins today.",
                ],
                triggers_costume=True,
                ambient_data=ambient,
            )

        if temp_c is not None and float(temp_c) >= melt_c:
            return PluginContext(
                badge="HEATWAVE",
                summary=f"Scorching hot day in {city} ({ambient['temperature_c']}C)!",
                details="Heatwave alert! Fanning the Raspberry Pi heatsink.",
                preferred_emotion="summer_melting",
                fallback_captions=[
                    f"{round(float(temp_c))}C in {city}. Melting faster than my Pi heatsink.",
                    "Too hot to code. Switching to iced coffee and hand-fan mode.",
                ],
                triggers_costume=True,
                ambient_data=ambient,
            )

        if temp_c is not None and float(temp_c) >= hot_c:
            return PluginContext(
                badge="SUNNY",
                summary=f"Warm sunny day in {city} ({ambient['temperature_c']}C).",
                details="Sunglasses and iced drink weather.",
                preferred_emotion="summer_chill",
                fallback_captions=[
                    f"Sunny {round(float(temp_c))}C in {city}! Iced coffee weather.",
                    "Sunglasses on, laptop brightness maxed, productivity low.",
                ],
                triggers_costume=True,
                ambient_data=ambient,
            )

        # Normal/cool/dry weather: share ambient temperature without overriding hoodie costume
        return PluginContext(
            badge="WEATHER",
            summary=f"{city} is {ambient['temperature_c']}C ({condition}).",
            triggers_costume=False,
            ambient_data=ambient,
        )

    def get_preview_scenarios(self) -> list[Scenario]:
        return [
            Scenario(
                id="heavy_rain",
                label="Simulate Heavy Rain",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="STORM",
                    summary="Heavy rainstorm hammering Stockholm (7C, 11.4mm).",
                    details="Sideways Nordic rain — soaked cyber-sloth refuses to go outside.",
                    preferred_emotion="rain_drenched",
                    fallback_captions=[
                        "Heavy rain in Stockholm. Officially cancelling all errands.",
                        "Nordic storm outside. Deploying umbrella... to the sofa.",
                    ],
                    ambient_data={
                        "city": "Stockholm",
                        "temperature_c": 7.0,
                        "weather_condition": "Heavy Rain",
                    },
                ),
            ),
            Scenario(
                id="hot_day",
                label="Simulate Hot Day",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="HOT",
                    summary="Scorching summer heatwave in Stockholm (31C).",
                    details="Too hot to think; fanning the desk and craving iced espresso.",
                    preferred_emotion="summer_melting",
                    fallback_captions=[
                        "31C in Stockholm! Fanning my Raspberry Pi heatsink.",
                        "Iced coffee weather! Sunglasses on, productivity low.",
                    ],
                    ambient_data={
                        "city": "Stockholm",
                        "temperature_c": 31.0,
                        "weather_condition": "Clear & Scorching",
                    },
                ),
            ),
        ]
