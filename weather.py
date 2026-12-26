"""Private local weather preferences and a small, account-specific conditions cache.

The first choice is the nearest reporting NWS station. If it is too far away,
incomplete or stale, use a clearly identified Open-Meteo model estimate.
"""

import asyncio
import calendar
import json
import math
import os
import re
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import aiohttp

import accounts
from deployment import setting

DEFAULT_ZIP = setting("weather_zip", "")
# A preconfigured centroid avoids repeating the ZIP lookup.
HOME = setting("weather_centroid", [])
CACHE_SECONDS = 600
MAX_AGE = 90 * 60
OFFLINE_LIMIT = 6 * 3600
_lock = asyncio.Lock()
_cache = {}
_BAD_RESPONSE = (
    aiohttp.ClientError,
    TimeoutError,
    OSError,
    ValueError,
    TypeError,
    AttributeError,
    KeyError,
    IndexError,
    OverflowError,
)


def _valid(code):
    return isinstance(code, str) and re.fullmatch(r"[0-9]{5}", code) is not None


def _settings():
    return accounts.current().root / "data" / "weather.json"


def saved_zip():
    if accounts.current().demo:
        return ""
    try:
        code = json.loads(_settings().read_text(encoding="utf-8"))["zip"]
        if _valid(code):
            return code
    except (ValueError, TypeError, KeyError, OSError):
        pass
    return DEFAULT_ZIP if accounts.current().legacy else ""


def _write(code):
    # Persist the ZIP only, independently of session state and voice receipts.
    with tempfile.NamedTemporaryFile("w", dir=_settings().parent, delete=False) as temp:
        json.dump({"zip": code}, temp)
    try:
        os.replace(temp.name, _settings())
    finally:
        Path(temp.name).unlink(missing_ok=True)


def _day(now, lat, lon):
    # Approximate the local horizon at request time, including cached responses.
    # https://gml.noaa.gov/grad/solcalc/solareqns.PDF
    t = now.astimezone(UTC)
    g = (
        math.tau
        * (t.timetuple().tm_yday - 1 + (t.hour - 12) / 24)
        / (365 + calendar.isleap(t.year))
    )
    c, s = math.cos, math.sin
    eq = 229.18 * (
        0.000075
        + 0.001868 * c(g)
        - 0.032077 * s(g)
        - 0.014615 * c(2 * g)
        - 0.040849 * s(2 * g)
    )
    decl = (
        0.006918
        - 0.399912 * c(g)
        + 0.070257 * s(g)
        - 0.006758 * c(2 * g)
        + 0.000907 * s(2 * g)
        - 0.002697 * c(3 * g)
        + 0.00148 * s(3 * g)
    )
    angle = math.radians((t.hour * 60 + t.minute + eq) / 4 + lon - 180)
    phi = math.radians(lat)
    return s(phi) * s(decl) + c(phi) * c(decl) * c(angle) > c(math.radians(90.833))


def _sky(description):
    for key, words in (
        ("storm", "thunder|tornado|hail|squall|hurricane|storm"),
        ("snow", "snow|sleet|flurr|ice pellet|blizzard|wintry"),
        ("rain", "rain|drizzle|shower"),
        ("fog", "fog|haze|mist|smoke|dust"),
        ("partly", "partly|mostly clear|mostly sunny|scattered|few cloud"),
        ("cloudy", "cloud|overcast"),
        ("clear", "clear|fair|sunny"),
    ):
        if re.search(words, description, re.IGNORECASE):
            return key
    return "unknown"


async def _json(session, url, **params):
    async with session.get(url, params=params, allow_redirects=False) as response:
        response.raise_for_status()
        return await response.json(content_type=None)


async def _location(session, code):
    if accounts.current().legacy and len(HOME) == 4 and HOME[0] == code:
        return HOME[1:]
    try:
        data = await _json(session, setting("zip_lookup_url", "https://api.zippopotam.us/us/") + code)
        if data["post code"] == code and data["country abbreviation"] == "US":
            place = data["places"][0]
            name = f"{place['place name']}, {place['state abbreviation']}"
            return name, float(place["latitude"]), float(place["longitude"])
    except _BAD_RESPONSE:
        pass
    result = await _json(
        session,
        setting("geocoding_url", "https://geocoding-api.open-meteo.com/v1/search"),
        name=code,
        countryCode="US",
        count=10,
    )
    for place in result.get("results", []):
        if code in place.get("postcodes", []) and place.get("country_code") == "US":
            name = f"{place['name']}, {place['admin1']}"
            return name, float(place["latitude"]), float(place["longitude"])
    return None


def _number(value):
    if isinstance(value, (int, float)) and math.isfinite(value):
        return value
    return None


def _reading(ts, zone, temp, condition, speed, direction, source, url, station=None):
    ZoneInfo(zone)
    if not -300 <= time.time() - ts <= MAX_AGE:
        raise ValueError("Reading outside current window")
    if _number(temp) is None or not -155 <= temp <= 155 or not condition:
        raise ValueError("Missing weather")
    return {
        "timestamp": ts,
        "timezone": zone,
        "temp_f": round(temp, 1),
        "condition": condition,
        "sky": _sky(condition),
        "wind_mph": round(speed, 1) if _number(speed) is not None else None,
        "wind_deg": _number(direction),
        "source": source,
        "source_url": url,
        "station": station,
    }


async def _observed(session, lat, lon):
    base = setting("observations_url", "https://api.weather.gov")
    point = (await _json(session, f"{base}/points/{lat:.4f},{lon:.4f}"))["properties"]
    grid = point["gridId"]
    if not re.fullmatch(r"[A-Z0-9]{3,4}", grid):
        raise ValueError("Grid")
    x, y = int(point["gridX"]), int(point["gridY"])
    sites = await _json(session, f"{base}/gridpoints/{grid}/{x},{y}/stations")
    site = sites["features"][0]
    station = site["properties"]["stationIdentifier"]
    if not re.fullmatch(r"[A-Z0-9]{3,8}", station):
        raise ValueError("Station")
    east, north = site["geometry"]["coordinates"][:2]
    miles = 69 * math.hypot((lon - east) * math.cos(math.radians(lat)), lat - north)
    if miles > 35:
        raise ValueError("Nearest station outside local area")
    url = f"{base}/stations/{station}/observations/latest"
    data = (await _json(session, url))["properties"]
    stamp = datetime.fromisoformat(data["timestamp"])
    if stamp.tzinfo is None:
        raise ValueError("Missing time zone")
    temp = data["temperature"]
    if temp["unitCode"] != "wmoUnit:degC" or temp.get("qualityControl") == "X":
        raise ValueError("Missing temperature")
    wind = data.get("windSpeed") or {}
    factor = {
        "wmoUnit:km_h-1": 0.621371,
        "wmoUnit:m_s-1": 2.236936,
        "wmoUnit:kn": 1.150779,
        "wmoUnit:mi_h-1": 1,
    }.get(wind.get("unitCode"))
    speed = _number(wind.get("value"))
    speed = speed * factor if factor and speed is not None else None
    direction = (data.get("windDirection") or {}).get("value")
    return _reading(
        stamp.timestamp(),
        point["timeZone"],
        temp["value"] * 1.8 + 32,
        data["textDescription"].strip(),
        speed,
        direction,
        "NWS",
        url,
        station,
    )


def _wmo(code):
    if code in (0, 1, 2, 3):
        return ("Clear", "Mostly clear", "Partly cloudy", "Overcast")[code]
    if code in (45, 48):
        return "Fog"
    if code in (51, 53, 55, 56, 57):
        return "Drizzle"
    if code in (61, 63, 65, 66, 67, 80, 81, 82):
        return "Rain"
    if code in (71, 73, 75, 77, 85, 86):
        return "Snow"
    if code in (95, 96, 99):
        return "Thunderstorms"
    raise ValueError("Unrecognized weather code")


async def _modeled(session, lat, lon):
    data = await _json(
        session,
        setting("conditions_url", "https://api.open-meteo.com/v1/forecast"),
        latitude=lat,
        longitude=lon,
        current="temperature_2m,weather_code,wind_speed_10m,wind_direction_10m",
        temperature_unit="fahrenheit",
        wind_speed_unit="mph",
        timezone="auto",
        timeformat="unixtime",
    )
    current = data["current"]
    return _reading(
        current["time"],
        data["timezone"],
        current["temperature_2m"],
        _wmo(current["weather_code"]),
        current.get("wind_speed_10m"),
        current.get("wind_direction_10m"),
        "Open-Meteo estimate",
        "https://open-meteo.com/",
    )


async def _fetch(code):
    timeout = aiohttp.ClientTimeout(total=3.5)
    async with aiohttp.ClientSession(
        timeout=timeout, headers={"User-Agent": "AvatarWeatherWindow/1.0"}
    ) as session:
        geo = await _location(session, code)
        if geo is None:
            return None
        place, lat, lon = geo
        try:
            async with asyncio.timeout(4.0):
                data = await _observed(session, lat, lon)
        except _BAD_RESPONSE:
            data = await _modeled(session, lat, lon)
        return dict(data, zip=code, place=place, lat=lat, lon=lon)


def _error(code, reason):
    return {
        "ok": False,
        "zip": code,
        "place": "",
        "condition": "Unavailable",
        "sky": "unknown",
        "is_day": None,
        "local_time": None,
        "timezone": None,
        "observed_at": None,
        "temp_f": None,
        "wind_mph": None,
        "wind_deg": None,
        "age_minutes": None,
        "stale": True,
        "source": None,
        "source_url": None,
        "station": None,
        "error": reason,
    }


async def get_weather(zipcode=None, save=False):
    """Return the configured US location, or preview and optionally save a new ZIP."""
    account = accounts.current()
    if account.demo:
        # Entirely synthetic. Never resolve a location or touch weather history.
        return dict(_error("", None), ok=True, simulated=True, stale=False,
                    place="Demo", sky="clear", condition="Sunny", is_day=True,
                    source="Simulated")
    code = saved_zip() if zipcode is None else zipcode
    if not _valid(code):
        return _error(saved_zip(), "Enter a five-digit US ZIP code.")
    async with _lock:
        key = (account.key, code)
        until, data = _cache.get(key, (0, None))
        failed = False
        if (
            not data
            or time.monotonic() >= until
            or time.time() - data["timestamp"] > MAX_AGE
        ):
            try:
                async with asyncio.timeout(10):
                    fresh = await _fetch(code)
                if fresh is None:
                    return _error(code, "That US ZIP code was not found.")
                data = fresh
                if len(_cache) >= 16:
                    _cache.pop(next(iter(_cache)))
                _cache[key] = (time.monotonic() + CACHE_SECONDS, data)
            except _BAD_RESPONSE:
                failed = True
                if not data or time.time() - data["timestamp"] > OFFLINE_LIMIT:
                    return _error(
                        code, "Weather unavailable. Try again in a few minutes."
                    )
        if save:
            try:
                _write(code)
            except OSError:
                return _error(code, "Could not save the weather location.")
        result = data.copy()
        zone = ZoneInfo(data["timezone"])
        now = datetime.now(zone)
        observed = datetime.fromtimestamp(result.pop("timestamp"), zone)
        age = max(0, int((now.timestamp() - observed.timestamp()) / 60))
        daylight = _day(now, result.pop("lat"), result.pop("lon"))
        return dict(
            result,
            ok=True,
            is_day=daylight,
            local_time=now.isoformat(timespec="seconds"),
            observed_at=observed.isoformat(),
            age_minutes=age,
            stale=failed,
            error="Showing the last saved reading." if failed else None,
        )
