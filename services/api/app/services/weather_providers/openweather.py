import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone
from collections import defaultdict
import requests

from cropnet.services.api.app.core.config import settings
from cropnet.services.api.app.schemas.weather import (
    CurrentWeatherObservation,
    WeatherForecastPoint,
    DailyForecastSummary,
    FarmWeatherForecastResponse,
    SeasonalClimateSummary
)
from cropnet.services.api.app.services.weather_providers.base import (
    WeatherDataProvider,
    WeatherProviderUnavailableError,
)

logger = logging.getLogger(__name__)


class OpenWeatherProvider(WeatherDataProvider):
    """
    Provider for real-time and short-term forecast meteorological data via OpenWeather API.
    Supports primary and fallback API keys.
    """

    BASE_URL = "https://api.openweathermap.org/data/2.5"

    def __init__(
        self,
        api_key: Optional[str] = None,
        fallback_key: Optional[str] = None,
        timeout: int = 12
    ):
        self.api_key = api_key or settings.OPENWEATHER_API_KEY
        self.fallback_key = fallback_key or settings.OPENWEATHER_API_KEY_FALLBACK
        self.timeout = timeout

    @property
    def provider_name(self) -> str:
        return "OpenWeather"

    def _execute_request(self, endpoint: str, params: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        Execute HTTP request with automatic fallback key rotation on 401 or quota exhaustion.
        """
        keys_to_try = [k for k in [self.api_key, self.fallback_key] if k]
        if not keys_to_try:
            logger.warning("No OpenWeather API keys configured.")
            return None

        last_error = None
        for key in keys_to_try:
            query_params = {**params, "appid": key, "units": "metric"}
            url = f"{self.BASE_URL}/{endpoint}"
            try:
                resp = requests.get(url, params=query_params, timeout=self.timeout)
                if resp.status_code == 200:
                    return resp.json()
                elif resp.status_code in (401, 429):
                    logger.warning("OpenWeather key failed with status %d; attempting fallback.", resp.status_code)
                    last_error = resp.text
                    continue
                else:
                    logger.error("OpenWeather returned HTTP %d: %s", resp.status_code, resp.text)
                    return None
            except Exception as e:
                logger.warning("OpenWeather request error with key %s: %s", key[:6] + "...", e)
                last_error = str(e)

        logger.error("All OpenWeather API attempts failed. Last error: %s", last_error)
        return None

    def get_current_weather(
        self,
        farm_id: str,
        latitude: float,
        longitude: float
    ) -> CurrentWeatherObservation:
        """
        Retrieve live observed weather conditions for farm centroid.
        """
        now = datetime.now(timezone.utc)
        data = self._execute_request("weather", {"lat": latitude, "lon": longitude})

        if not data:
            raise WeatherProviderUnavailableError(
                "OpenWeather",
                f"Unable to retrieve live current weather for coordinates ({latitude}, {longitude}).",
            )

        main = data.get("main", {})
        wind = data.get("wind", {})
        weather_list = data.get("weather", [{}])
        weather_first = weather_list[0] if weather_list else {}
        rain = data.get("rain", {})
        precip = float(rain.get("1h", rain.get("3h", 0.0)))

        obs_dt = datetime.fromtimestamp(data.get("dt", int(now.timestamp())), tz=timezone.utc)

        return CurrentWeatherObservation(
            farm_id=farm_id,
            source="OpenWeather",
            data_type="observed",
            observation_time=obs_dt,
            retrieval_time=now,
            temperature_c=round(float(main.get("temp", 25.0)), 1),
            feels_like_c=round(float(main.get("feels_like", 25.0)), 1),
            temperature_min_c=round(float(main.get("temp_min", 20.0)), 1),
            temperature_max_c=round(float(main.get("temp_max", 30.0)), 1),
            humidity_percent=round(float(main.get("humidity", 50.0)), 1),
            wind_speed_ms=round(float(wind.get("speed", 2.0)), 1),
            wind_direction_deg=float(wind.get("deg")) if "deg" in wind else None,
            precipitation_mm=round(precip, 2),
            weather_condition=weather_first.get("main", "Clear"),
            weather_description=weather_first.get("description", "clear sky"),
            weather_icon=weather_first.get("icon", "01d"),
            is_cached=False
        )

    def get_forecast(
        self,
        farm_id: str,
        latitude: float,
        longitude: float
    ) -> FarmWeatherForecastResponse:
        """
        Retrieve 5-day / 3-hour forecast for farm centroid.
        """
        now = datetime.now(timezone.utc)
        data = self._execute_request("forecast", {"lat": latitude, "lon": longitude})

        if not data or "list" not in data:
            raise WeatherProviderUnavailableError(
                "OpenWeather",
                f"Unable to retrieve live 5-day forecast for coordinates ({latitude}, {longitude}).",
            )

        raw_points = data.get("list", [])
        hourly_points: List[WeatherForecastPoint] = []
        daily_buckets = defaultdict(list)

        for item in raw_points:
            dt = datetime.fromtimestamp(item.get("dt", 0), tz=timezone.utc)
            main = item.get("main", {})
            wind = item.get("wind", {})
            weather_list = item.get("weather", [{}])
            w_info = weather_list[0] if weather_list else {}
            rain = item.get("rain", {})
            precip = float(rain.get("3h", 0.0))
            pop = float(item.get("pop", 0.0)) * 100.0 # Convert 0-1 to percentage

            point = WeatherForecastPoint(
                forecast_time=dt,
                temperature_c=round(float(main.get("temp", 25.0)), 1),
                temp_min_c=round(float(main.get("temp_min", 20.0)), 1),
                temp_max_c=round(float(main.get("temp_max", 30.0)), 1),
                humidity_percent=round(float(main.get("humidity", 50.0)), 1),
                wind_speed_ms=round(float(wind.get("speed", 2.0)), 1),
                precipitation_probability_pct=round(pop, 1),
                precipitation_mm=round(precip, 2),
                weather_condition=w_info.get("main", "Clear"),
                weather_description=w_info.get("description", "clear sky"),
                weather_icon=w_info.get("icon", "01d")
            )
            hourly_points.append(point)

            date_str = dt.strftime("%Y-%m-%d")
            daily_buckets[date_str].append(point)

        daily_summaries: List[DailyForecastSummary] = []
        for d_str, points in sorted(daily_buckets.items())[:5]:
            min_t = min(p.temp_min_c for p in points)
            max_t = max(p.temp_max_c for p in points)
            avg_hum = sum(p.humidity_percent for p in points) / len(points)
            tot_rain = sum(p.precipitation_mm for p in points)
            max_pop = max(p.precipitation_probability_pct for p in points)
            # Midday or predominant weather
            midpoint = points[len(points) // 2]
            day_name = points[0].forecast_time.strftime("%A")

            daily_summaries.append(DailyForecastSummary(
                date=d_str,
                day_name=day_name,
                temp_min_c=round(min_t, 1),
                temp_max_c=round(max_t, 1),
                humidity_percent=round(avg_hum, 1),
                weather_condition=midpoint.weather_condition,
                weather_description=midpoint.weather_description,
                weather_icon=midpoint.weather_icon,
                total_rain_mm=round(tot_rain, 2),
                max_pop_pct=round(max_pop, 1)
            ))

        return FarmWeatherForecastResponse(
            farm_id=farm_id,
            source="OpenWeather",
            data_type="forecast",
            retrieval_time=now,
            forecast_period="5 days (3-hour resolution)",
            daily_summaries=daily_summaries,
            hourly_points=hourly_points,
            is_cached=False
        )

    def get_climate_summary(
        self,
        farm_id: str,
        latitude: float,
        longitude: float
    ) -> SeasonalClimateSummary:
        raise NotImplementedError("OpenWeather does not provide multi-year agro-climate normals. Use NASAPowerProvider.")
