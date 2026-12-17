"""Deterministic lifestyle advice based only on supplied Open-Meteo values."""

from datetime import datetime

THUNDER_CODES = {95, 96, 99}


def number(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def is_dangerous(weather):
    code = number(weather.get("current_code"))
    if code in THUNDER_CODES:
        return True
    temp = number(weather.get("current_temp"), number(weather.get("temp_max")))
    return temp is not None and temp >= 42


def clothing(weather):
    temp = number(weather.get("current_temp"), number(weather.get("temp_max")))
    feels = number(weather.get("current_feels"), number(weather.get("feels_max")))
    rain = number(weather.get("rain_prob"), 0)
    wind = number(weather.get("current_wind"), number(weather.get("wind_max"), 0))
    uv = number(weather.get("uv_max"), 0)
    effective = max(v for v in (temp, feels) if v is not None) if temp is not None or feels is not None else None
    if effective is None:
        return ["Weather temperature unavailable.", "Reliable clothing advice cannot be determined."]
    if effective >= 32:
        shirt = "Light, loose cotton T-shirt or breathable shirt"
    elif effective >= 24:
        shirt = "Comfortable T-shirt or light shirt"
    elif effective >= 17:
        shirt = "Long-sleeved shirt or light sweater"
    else:
        shirt = "Warm shirt or sweater"
    items = [shirt]
    items.append("Light shorts or breathable pants" if effective >= 28 else "Full pants or trousers")
    items.append("Comfortable walking shoes" if rain < 60 else "Closed, non-slip shoes")
    if effective < 17:
        items.append("Add a jacket or sweater")
    if rain >= 50:
        items.append("Carry an umbrella or raincoat")
    if uv is not None and uv >= 6:
        items.append("Use sunglasses, a cap or hat, and sunscreen")
    if wind >= 35:
        items.append("Avoid loose clothing that may be difficult in strong wind")
    return items


def walking(weather):
    temp = number(weather.get("current_temp"), number(weather.get("temp_max")))
    feels = number(weather.get("current_feels"), number(weather.get("feels_max")))
    rain = number(weather.get("rain_prob"), 0)
    uv = number(weather.get("uv_max"), 0)
    wind = number(weather.get("current_wind"), number(weather.get("wind_max"), 0))
    code = number(weather.get("current_code"))
    effective = max(v for v in (temp, feels) if v is not None) if temp is not None or feels is not None else None
    if code in THUNDER_CODES:
        return {"status": "Not Recommended", "time": "No safe time identified", "duration": "0 minutes", "safety": "Thunderstorms indicated. Stay indoors and seek safe shelter."}
    if effective is not None and effective >= 38:
        return {"status": "Not Recommended", "time": "No safe time identified", "duration": "0 minutes", "safety": "Extreme heat indicated. Avoid walking and stay hydrated indoors."}
    if rain >= 70 or wind >= 45 or (effective is not None and effective >= 42):
        return {"status": "Not Recommended", "time": "No safe time identified", "duration": "0 minutes", "safety": "Heavy rain or strong wind indicated. Avoid outdoor walking."}
    if rain >= 40 or uv >= 8 or wind >= 30 or (effective is not None and effective >= 35):
        time = "Early morning or late evening" if effective is not None and effective >= 32 else "Morning or cooler evening"
        return {"status": "Caution", "time": time, "duration": "20-30 minutes", "safety": "Check conditions, carry water, use sun protection, and stop if uncomfortable."}
    return {"status": "Suitable", "time": "Morning or late evening", "duration": "30-45 minutes", "safety": "Carry water and follow normal traffic and heat precautions."}


def cycling(weather):
    temp = number(weather.get("current_temp"), number(weather.get("temp_max")))
    rain = number(weather.get("rain_prob"), 0)
    wind = number(weather.get("current_wind"), number(weather.get("wind_max"), 0))
    code = number(weather.get("current_code"))
    rainfall = number(weather.get("current_rain"), number(weather.get("rain_mm"), 0))
    visibility = number(weather.get("visibility"))
    if code in THUNDER_CODES:
        return {"status": "Not Recommended", "time": "No safe time identified", "duration": "0 minutes", "safety": "Thunderstorms indicated. Do not cycle."}
    if rain >= 70 or rainfall is not None and rainfall >= 10 or wind >= 45 or visibility is not None and visibility < 1000:
        return {"status": "Not Recommended", "time": "No safe time identified", "duration": "0 minutes", "safety": "Heavy rain, poor visibility, or dangerous wind indicated."}
    if rain >= 40 or wind >= 30 or temp is not None and temp >= 35:
        return {"status": "Caution", "time": "Early morning or cooler evening", "duration": "15-30 minutes", "safety": "Use a helmet, lights, and allow extra braking distance on wet roads."}
    return {"status": "Suitable", "time": "Morning or late evening", "duration": "30-45 minutes", "safety": "Wear a helmet and follow normal cycling safety rules."}


def best_outdoor_times(weather):
    hourly = weather.get("hourly") or []
    if not hourly:
        return {"available": False, "message": "Reliable hourly time recommendation cannot be made because hourly forecast data is unavailable."}
    candidates = []
    for row in hourly:
        hour = str(row.get("time", "")).split("T")[-1][:5]
        try:
            hour_num = int(hour[:2])
        except (ValueError, IndexError):
            continue
        if not 6 <= hour_num <= 20:
            continue
        temp = number(row.get("temperature"))
        rain = number(row.get("rain_probability"), 100)
        uv = number(row.get("uv_index"), 10)
        wind = number(row.get("wind_speed"), 100)
        code = number(row.get("weather_code"), 0)
        if code in THUNDER_CODES:
            continue
        score = (temp if temp is not None else 30) + rain * 0.15 + uv * 0.8 + wind * 0.05
        candidates.append((score, hour))
    if not candidates:
        return {"available": False, "message": "Reliable hourly time recommendation cannot be made from the available hourly forecast."}
    candidates.sort()
    best = candidates[0][1]
    avoid = [hour for _, hour in candidates if _ > candidates[min(2, len(candidates)-1)][0] + 8][:3]
    return {"available": True, "walking": best, "cycling": best, "avoid": avoid or ["Hours with rain, thunderstorms, strong wind, or extreme heat"]}


def precautions(weather):
    items = []
    temp = number(weather.get("current_temp"), number(weather.get("temp_max")))
    rain = number(weather.get("rain_prob"), 0)
    uv = number(weather.get("uv_max"), 0)
    wind = number(weather.get("current_wind"), number(weather.get("wind_max"), 0))
    code = number(weather.get("current_code"))
    if temp is not None and temp >= 32:
        items.append("Hot weather: stay hydrated and avoid prolonged direct sunlight.")
    if rain is not None and rain >= 50:
        items.append("Rain expected: carry an umbrella or raincoat.")
    if uv is not None and uv >= 6:
        items.append("High UV: use sunscreen, sunglasses, and a cap.")
    if wind is not None and wind >= 30:
        items.append("Strong wind: be careful while cycling or walking.")
    if code in THUNDER_CODES:
        items.append("Thunderstorm indicated: avoid outdoor activities and seek safe shelter.")
    return items or ["No specific severe-weather precaution is supported by the available values."]
