import uuid
import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone, timedelta
from sqlalchemy.orm import Session
from shapely.geometry import shape

from cropnet.services.api.app.models.weather import (
    FarmWeatherSnapshotModel,
    FarmClimateSummaryModel
)
from cropnet.services.api.app.schemas.weather import (
    CurrentWeatherObservation,
    FarmWeatherForecastResponse,
    SeasonalClimateSummary,
    HistoricalWeatherRecord
)
from cropnet.services.api.app.services.weather_providers.base import WeatherProviderUnavailableError
from cropnet.services.api.app.services.weather_providers.openweather import OpenWeatherProvider
from cropnet.services.api.app.services.weather_providers.nasa_power import NASAPowerProvider

logger = logging.getLogger(__name__)

# In-memory caches for fast local dev & test isolation
_CURRENT_WEATHER_CACHE: Dict[str, Dict[str, Any]] = {}
_FORECAST_CACHE: Dict[str, Dict[str, Any]] = {}
_CLIMATE_CACHE: Dict[str, Dict[str, Any]] = {}


def _is_synthetic_source(source: Optional[str]) -> bool:
    s = (source or "").lower()
    return "(simulated)" in s or "(calibrated" in s or "mock" in s


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


class WeatherService:
    """
    Orchestration service for farm-specific weather, forecasts, and climate summaries.
    Enforces honest cache freshness disclosure, rejects synthetic fixtures, and raises
    WeatherProviderUnavailableError when neither live nor cached genuine data is available.
    """

    CURRENT_WEATHER_TTL_MINUTES = 20
    FORECAST_TTL_HOURS = 3
    CLIMATE_TTL_DAYS = 30

    def __init__(self):
        self.openweather_provider = OpenWeatherProvider()
        self.nasa_power_provider = NASAPowerProvider()

    def _extract_farm_coordinates(self, farm: Dict[str, Any]) -> tuple[float, float]:
        """
        Extract representative centroid latitude and longitude from farm dictionary.
        Raises ValueError if coordinates are unavailable (never fabricates Baramati coords).
        """
        lat = farm.get("centroid_latitude")
        if lat is None:
            lat = farm.get("latitude")
        lon = farm.get("centroid_longitude")
        if lon is None:
            lon = farm.get("longitude")

        if lat is not None and lon is not None:
            return float(lat), float(lon)

        geom = farm.get("geometry") or farm.get("geometry_geojson")
        if geom and "coordinates" in geom:
            try:
                poly = shape(geom)
                centroid = poly.centroid
                return round(centroid.y, 6), round(centroid.x, 6)
            except Exception as e:
                logger.warning("Failed to derive centroid from polygon geometry: %s", e)

        raise ValueError("Farm coordinates or geometry are unavailable; cannot query weather provider.")

    def _load_db_current(self, farm_id: str, db: Optional[Session], now: datetime) -> Optional[CurrentWeatherObservation]:
        if db is None:
            return None
        try:
            rows = (
                db.query(FarmWeatherSnapshotModel)
                .filter(
                    FarmWeatherSnapshotModel.farm_id == farm_id,
                    FarmWeatherSnapshotModel.snapshot_type == "current"
                )
                .order_by(FarmWeatherSnapshotModel.observation_time.desc())
                .limit(5)
                .all()
            )
            for row in rows:
                if _is_synthetic_source(row.source):
                    continue
                if row.temperature is None or row.humidity is None:
                    continue
                obs_dt = _ensure_utc(row.observation_time)
                age_sec = max(0, int((now - obs_dt).total_seconds()))
                freshness = "cached_fresh" if age_sec < (self.CURRENT_WEATHER_TTL_MINUTES * 60) else "cached_stale"
                return CurrentWeatherObservation(
                    farm_id=farm_id,
                    source=row.source,
                    data_type="observed",
                    observation_time=obs_dt,
                    retrieval_time=_ensure_utc(row.created_at) if row.created_at else obs_dt,
                    temperature_c=float(row.temperature),
                    feels_like_c=float(row.feels_like if row.feels_like is not None else row.temperature),
                    temperature_min_c=float(row.temperature_min if row.temperature_min is not None else row.temperature),
                    temperature_max_c=float(row.temperature_max if row.temperature_max is not None else row.temperature),
                    humidity_percent=float(row.humidity),
                    wind_speed_ms=float(row.wind_speed or 0.0),
                    wind_direction_deg=row.wind_direction,
                    precipitation_mm=float(row.precipitation_mm or 0.0),
                    weather_condition=row.weather_condition or "Unknown",
                    weather_description=row.weather_description or "cached observation",
                    weather_icon=row.weather_icon or "03d",
                    is_cached=True,
                    cache_age_seconds=age_sec,
                    data_freshness=freshness,
                )
        except Exception as e:
            logger.debug("DB current weather lookup error: %s", e)
        return None

    # ==========================================
    # 1. CURRENT WEATHER
    # ==========================================
    def get_current_weather(
        self,
        farm: Dict[str, Any],
        db: Optional[Session] = None,
        force_refresh: bool = False
    ) -> CurrentWeatherObservation:
        """
        Retrieve observed weather. Uses cached snapshot only while fresh (< 20 min) or as
        explicitly labeled stale cache when live provider is unavailable.
        """
        farm_id = str(farm["id"])
        now = datetime.now(timezone.utc)

        if not force_refresh and farm_id in _CURRENT_WEATHER_CACHE:
            entry = _CURRENT_WEATHER_CACHE[farm_id]
            cached_obs: CurrentWeatherObservation = entry["data"]
            if not _is_synthetic_source(cached_obs.source):
                obs_utc = _ensure_utc(cached_obs.observation_time)
                age_sec = max(0, int((now - obs_utc).total_seconds()))
                if age_sec < (self.CURRENT_WEATHER_TTL_MINUTES * 60):
                    return cached_obs.model_copy(
                        update={"is_cached": True, "cache_age_seconds": age_sec, "data_freshness": "cached_fresh"}
                    )

        if not force_refresh:
            db_obs = self._load_db_current(farm_id, db, now)
            if db_obs and db_obs.data_freshness == "cached_fresh":
                _CURRENT_WEATHER_CACHE[farm_id] = {"data": db_obs, "cached_at": db_obs.observation_time}
                return db_obs

        lat, lon = self._extract_farm_coordinates(farm)
        try:
            observation = self.openweather_provider.get_current_weather(farm_id, lat, lon)
        except WeatherProviderUnavailableError:
            db_stale = self._load_db_current(farm_id, db, now)
            if db_stale:
                return db_stale
            if farm_id in _CURRENT_WEATHER_CACHE:
                old_obs: CurrentWeatherObservation = _CURRENT_WEATHER_CACHE[farm_id]["data"]
                if not _is_synthetic_source(old_obs.source):
                    age_sec = max(0, int((now - _ensure_utc(old_obs.observation_time)).total_seconds()))
                    return old_obs.model_copy(
                        update={"is_cached": True, "cache_age_seconds": age_sec, "data_freshness": "cached_stale"}
                    )
            raise

        observation = observation.model_copy(update={"data_freshness": "live", "is_cached": False})
        _CURRENT_WEATHER_CACHE[farm_id] = {"data": observation, "cached_at": now}

        if db is not None:
            try:
                db_model = FarmWeatherSnapshotModel(
                    id=str(uuid.uuid4()),
                    farm_id=farm_id,
                    snapshot_type="current",
                    source=observation.source,
                    observation_time=observation.observation_time,
                    temperature=observation.temperature_c,
                    feels_like=observation.feels_like_c,
                    temperature_min=observation.temperature_min_c,
                    temperature_max=observation.temperature_max_c,
                    humidity=observation.humidity_percent,
                    wind_speed=observation.wind_speed_ms,
                    wind_direction=observation.wind_direction_deg,
                    precipitation_mm=observation.precipitation_mm,
                    weather_condition=observation.weather_condition,
                    weather_description=observation.weather_description,
                    weather_icon=observation.weather_icon,
                    created_at=datetime.utcnow()
                )
                db.add(db_model)
                db.commit()
            except Exception as e:
                logger.warning("Failed to persist weather snapshot to DB: %s", e)
                db.rollback()

        return observation

    def _load_db_forecast(self, farm_id: str, db: Optional[Session], now: datetime) -> Optional[FarmWeatherForecastResponse]:
        if db is None:
            return None
        try:
            rows = (
                db.query(FarmWeatherSnapshotModel)
                .filter(
                    FarmWeatherSnapshotModel.farm_id == farm_id,
                    FarmWeatherSnapshotModel.snapshot_type == "forecast"
                )
                .order_by(FarmWeatherSnapshotModel.observation_time.desc())
                .limit(5)
                .all()
            )
            for row in rows:
                if _is_synthetic_source(row.source) or not row.payload_json:
                    continue
                fc = FarmWeatherForecastResponse.model_validate(row.payload_json)
                if _is_synthetic_source(fc.source):
                    continue
                ret_utc = _ensure_utc(fc.retrieval_time)
                age_sec = max(0, int((now - ret_utc).total_seconds()))
                freshness = "cached_fresh" if age_sec < (self.FORECAST_TTL_HOURS * 3600) else "cached_stale"
                return fc.model_copy(
                    update={"is_cached": True, "cache_age_seconds": age_sec, "data_freshness": freshness}
                )
        except Exception as e:
            logger.debug("DB forecast lookup error: %s", e)
        return None

    # ==========================================
    # 2. SHORT-TERM FORECAST
    # ==========================================
    def get_forecast(
        self,
        farm: Dict[str, Any],
        db: Optional[Session] = None,
        force_refresh: bool = False
    ) -> FarmWeatherForecastResponse:
        """
        Retrieve 5-day / 3-hour forecast. Uses cached forecast while fresh (< 3 hours) or
        explicitly labeled stale cache when upstream fails.
        """
        farm_id = str(farm["id"])
        now = datetime.now(timezone.utc)

        if not force_refresh and farm_id in _FORECAST_CACHE:
            entry = _FORECAST_CACHE[farm_id]
            cached_fc: FarmWeatherForecastResponse = entry["data"]
            if not _is_synthetic_source(cached_fc.source):
                age_sec = max(0, int((now - _ensure_utc(cached_fc.retrieval_time)).total_seconds()))
                if age_sec < (self.FORECAST_TTL_HOURS * 3600):
                    return cached_fc.model_copy(
                        update={"is_cached": True, "cache_age_seconds": age_sec, "data_freshness": "cached_fresh"}
                    )

        if not force_refresh:
            db_fc = self._load_db_forecast(farm_id, db, now)
            if db_fc and db_fc.data_freshness == "cached_fresh":
                _FORECAST_CACHE[farm_id] = {"data": db_fc, "cached_at": db_fc.retrieval_time}
                return db_fc

        lat, lon = self._extract_farm_coordinates(farm)
        try:
            forecast_resp = self.openweather_provider.get_forecast(farm_id, lat, lon)
        except WeatherProviderUnavailableError:
            db_stale = self._load_db_forecast(farm_id, db, now)
            if db_stale:
                return db_stale
            if farm_id in _FORECAST_CACHE:
                old_fc: FarmWeatherForecastResponse = _FORECAST_CACHE[farm_id]["data"]
                if not _is_synthetic_source(old_fc.source):
                    age_sec = max(0, int((now - _ensure_utc(old_fc.retrieval_time)).total_seconds()))
                    return old_fc.model_copy(
                        update={"is_cached": True, "cache_age_seconds": age_sec, "data_freshness": "cached_stale"}
                    )
            raise

        forecast_resp = forecast_resp.model_copy(update={"data_freshness": "live", "is_cached": False})
        _FORECAST_CACHE[farm_id] = {"data": forecast_resp, "cached_at": now}

        if db is not None:
            try:
                first_summary = forecast_resp.daily_summaries[0] if forecast_resp.daily_summaries else None
                db_model = FarmWeatherSnapshotModel(
                    id=str(uuid.uuid4()),
                    farm_id=farm_id,
                    snapshot_type="forecast",
                    source=forecast_resp.source,
                    observation_time=forecast_resp.retrieval_time,
                    temperature=first_summary.temp_max_c if first_summary else None,
                    temperature_min=first_summary.temp_min_c if first_summary else None,
                    temperature_max=first_summary.temp_max_c if first_summary else None,
                    humidity=first_summary.humidity_percent if first_summary else None,
                    precipitation_mm=first_summary.total_rain_mm if first_summary else None,
                    weather_condition=first_summary.weather_condition if first_summary else None,
                    weather_description=first_summary.weather_description if first_summary else None,
                    weather_icon=first_summary.weather_icon if first_summary else None,
                    payload_json=forecast_resp.model_dump(mode="json"),
                    created_at=datetime.utcnow()
                )
                db.add(db_model)
                db.commit()
            except Exception as e:
                logger.debug("Failed to persist forecast to DB: %s", e)
                db.rollback()

        return forecast_resp

    def _load_db_climate(self, farm_id: str, db: Optional[Session], now: datetime) -> Optional[SeasonalClimateSummary]:
        if db is None:
            return None
        try:
            rows = (
                db.query(FarmClimateSummaryModel)
                .filter(FarmClimateSummaryModel.farm_id == farm_id)
                .order_by(FarmClimateSummaryModel.created_at.desc())
                .limit(5)
                .all()
            )
            for db_climate in rows:
                if _is_synthetic_source(db_climate.source) or not db_climate.payload_json:
                    continue
                summary = SeasonalClimateSummary.model_validate(db_climate.payload_json)
                if _is_synthetic_source(summary.source):
                    continue
                created_utc = _ensure_utc(db_climate.created_at) if db_climate.created_at else _ensure_utc(summary.retrieval_time)
                age_sec = max(0, int((now - created_utc).total_seconds()))
                freshness = "cached_fresh" if (now - created_utc).days < self.CLIMATE_TTL_DAYS else "cached_stale"
                return summary.model_copy(
                    update={"is_cached": True, "cache_age_seconds": age_sec, "data_freshness": freshness}
                )
        except Exception as e:
            logger.debug("DB climate lookup error: %s", e)
        return None

    # ==========================================
    # 3. SEASONAL CLIMATE SUMMARY (NASA POWER)
    # ==========================================
    def get_climate_summary(
        self,
        farm: Dict[str, Any],
        db: Optional[Session] = None,
        force_refresh: bool = False
    ) -> SeasonalClimateSummary:
        """
        Retrieve 30-year agro-climate summary from NASA POWER with explicit 30-day TTL
        and stale cache retention if upstream is temporarily offline.
        """
        farm_id = str(farm["id"])
        now = datetime.now(timezone.utc)

        if not force_refresh and farm_id in _CLIMATE_CACHE:
            entry = _CLIMATE_CACHE[farm_id]
            cached_cl: SeasonalClimateSummary = entry["data"]
            if not _is_synthetic_source(cached_cl.source):
                ret_utc = _ensure_utc(cached_cl.retrieval_time)
                if (now - ret_utc).days < self.CLIMATE_TTL_DAYS:
                    age_sec = max(0, int((now - ret_utc).total_seconds()))
                    return cached_cl.model_copy(
                        update={"is_cached": True, "cache_age_seconds": age_sec, "data_freshness": "cached_fresh"}
                    )

        if not force_refresh:
            db_cl = self._load_db_climate(farm_id, db, now)
            if db_cl and db_cl.data_freshness == "cached_fresh":
                _CLIMATE_CACHE[farm_id] = {"data": db_cl, "cached_at": db_cl.retrieval_time}
                return db_cl

        lat, lon = self._extract_farm_coordinates(farm)
        try:
            climate_summary = self.nasa_power_provider.get_climate_summary(farm_id, lat, lon)
        except WeatherProviderUnavailableError:
            db_stale = self._load_db_climate(farm_id, db, now)
            if db_stale:
                return db_stale
            if farm_id in _CLIMATE_CACHE:
                old_cl: SeasonalClimateSummary = _CLIMATE_CACHE[farm_id]["data"]
                if not _is_synthetic_source(old_cl.source):
                    age_sec = max(0, int((now - _ensure_utc(old_cl.retrieval_time)).total_seconds()))
                    return old_cl.model_copy(
                        update={"is_cached": True, "cache_age_seconds": age_sec, "data_freshness": "cached_stale"}
                    )
            raise

        climate_summary = climate_summary.model_copy(update={"data_freshness": "live", "is_cached": False})
        _CLIMATE_CACHE[farm_id] = {"data": climate_summary, "cached_at": now}

        if db is not None:
            try:
                db_summary = FarmClimateSummaryModel(
                    id=str(uuid.uuid4()),
                    farm_id=farm_id,
                    source=climate_summary.source,
                    period_description=climate_summary.period_description,
                    annual_rainfall_mm=climate_summary.annual_rainfall_mm,
                    monsoon_rainfall_mm=climate_summary.monsoon_rainfall_mm,
                    monsoon_share_percent=climate_summary.monsoon_share_percent,
                    mean_temperature_c=climate_summary.mean_temperature_c,
                    min_temperature_c=climate_summary.min_temperature_c,
                    max_temperature_c=climate_summary.max_temperature_c,
                    rainfall_variability_index=climate_summary.rainfall_variability_index,
                    potential_water_stress_indicator=climate_summary.potential_water_stress_indicator,
                    monthly_rainfall_json={p.month_name: p.rainfall_mm for p in climate_summary.monthly_climate},
                    monthly_temperature_json={p.month_name: {"mean": p.mean_temp_c, "min": p.min_temp_c, "max": p.max_temp_c} for p in climate_summary.monthly_climate},
                    wet_season_months_json=climate_summary.wet_season_months,
                    dry_season_months_json=climate_summary.dry_season_months,
                    agricultural_seasons_json=[s.model_dump(mode="json") for s in climate_summary.agricultural_seasons],
                    payload_json=climate_summary.model_dump(mode="json"),
                    created_at=datetime.utcnow()
                )
                db.add(db_summary)
                db.commit()
            except Exception as e:
                logger.warning("Failed to persist climate summary to DB: %s", e)
                db.rollback()

        return climate_summary

    # ==========================================
    # 4. WEATHER OBSERVATION HISTORY
    # ==========================================
    def get_weather_history(
        self,
        farm_id: str,
        db: Optional[Session] = None,
        limit: int = 50
    ) -> List[HistoricalWeatherRecord]:
        """
        Retrieve stored historical weather snapshots for a farm.
        """
        records: List[HistoricalWeatherRecord] = []
        if db is not None:
            try:
                db_rows = (
                    db.query(FarmWeatherSnapshotModel)
                    .filter(FarmWeatherSnapshotModel.farm_id == farm_id)
                    .order_by(FarmWeatherSnapshotModel.observation_time.desc())
                    .limit(limit)
                    .all()
                )
                for row in db_rows:
                    if _is_synthetic_source(row.source):
                        continue
                    records.append(HistoricalWeatherRecord(
                        id=row.id,
                        farm_id=row.farm_id,
                        snapshot_type=row.snapshot_type,
                        source=row.source,
                        observation_time=row.observation_time,
                        temperature=row.temperature,
                        humidity=row.humidity,
                        wind_speed=row.wind_speed,
                        precipitation_mm=row.precipitation_mm,
                        weather_condition=row.weather_condition,
                        created_at=row.created_at
                    ))
            except Exception as e:
                logger.debug("Failed to query weather history from DB: %s", e)

        return records
