import os
import tempfile

import pytest

import agent
import app as app_module


@pytest.fixture()
def test_app(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setenv("DB_PATH", path)
    monkeypatch.setattr(agent, "DB_PATH", path)
    agent.init_db()
    app_module.ensure_web_tables()
    app_module.app.config.update(TESTING=True)
    yield app_module.app
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def test_dashboard(test_app):
    response = test_app.test_client().get("/")
    assert response.status_code == 200
    assert b"Dashboard" in response.data


def test_weather_api_mocked(test_app, monkeypatch):
    monkeypatch.setattr(agent, "geocode_city", lambda city: {"lat": 11.0168, "lon": 76.9558, "name": "Coimbatore"})

    def weather(lat, lon, day="today"):
        return {
            "date": "2026-01-01", "condition": "Clear sky", "temp_min": 20, "temp_max": 30,
            "rain_prob": 0, "rain_mm": 0, "uv_max": 5, "wind_max": 10,
            "current_temp": 27, "current_feels": 28, "current_humidity": 60,
            "current_wind": 8, "current_rain": 0, "current_code": 0,
        }

    monkeypatch.setattr(agent, "fetch_open_meteo", weather)
    response = test_app.test_client().get("/api/weather?city=Coimbatore")
    assert response.status_code == 200
    assert response.json["current"]["temperature"] == 27


def test_authorized_email_and_send_mock(test_app, monkeypatch):
    monkeypatch.setenv("ALLOWED_EMAILS", "allowed@example.com")
    monkeypatch.setattr(agent, "get_allowed_emails", lambda: {"allowed@example.com"})
    monkeypatch.setattr(agent, "geocode_city", lambda city: {"lat": 11.0168, "lon": 76.9558, "name": "Coimbatore"})
    monkeypatch.setattr(agent, "generate_weather_report", lambda *args, **kwargs: "weather")
    sent = []
    monkeypatch.setattr(agent, "send_email", lambda *args: sent.append(args))
    client = test_app.test_client()
    listing = client.get("/api/email")
    assert listing.status_code == 200
    assert listing.json["authorized_email"] == "allowed@example.com"
    response = client.post("/api/email/send", json={"recipient": "allowed@example.com", "day": "today"})
    assert response.status_code == 200
    assert sent


def test_email_rejects_unauthorized(test_app, monkeypatch):
    monkeypatch.setattr(agent, "get_allowed_emails", lambda: {"allowed@example.com"})
    response = test_app.test_client().post("/api/email/send", json={"recipient": "other@example.com", "day": "today"})
    assert response.status_code == 403
