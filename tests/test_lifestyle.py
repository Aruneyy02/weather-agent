import lifestyle


WEATHER = {
    "current_temp": 27,
    "current_feels": 29,
    "temp_min": 22,
    "temp_max": 31,
    "feels_max": 33,
    "current_humidity": 70,
    "current_wind": 12,
    "wind_max": 18,
    "rain_prob": 20,
    "rain_mm": 0,
    "uv_max": 7,
    "current_code": 1,
    "hourly": [
        {"time": "2026-01-01T07:00", "temperature": 24, "rain_probability": 10, "uv_index": 2, "wind_speed": 8, "weather_code": 1},
        {"time": "2026-01-01T12:00", "temperature": 31, "rain_probability": 30, "uv_index": 9, "wind_speed": 15, "weather_code": 2},
    ],
}


def test_clothing_recommendations():
    items = lifestyle.clothing(WEATHER)
    assert any("T-shirt" in item or "shirt" in item for item in items)
    assert any("sunglasses" in item for item in items)


def test_walking_status():
    assert lifestyle.walking(WEATHER)["status"] in {"Suitable", "Caution", "Not Recommended"}


def test_cycling_status():
    assert lifestyle.cycling(WEATHER)["status"] in {"Suitable", "Caution", "Not Recommended"}


def test_hourly_best_time():
    result = lifestyle.best_outdoor_times(WEATHER)
    assert result["available"] is True
    assert result["walking"] == "07:00"


def test_no_hourly_data_is_explicit():
    result = lifestyle.best_outdoor_times({"hourly": []})
    assert result["available"] is False
    assert "cannot be made" in result["message"]


def test_thunderstorm_not_recommended():
    weather = dict(WEATHER)
    weather["current_code"] = 95
    assert lifestyle.walking(weather)["status"] == "Not Recommended"
    assert lifestyle.cycling(weather)["status"] == "Not Recommended"
