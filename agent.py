"""Beginner-friendly AI Weather Agent using Groq, Open-Meteo, BeautifulSoup4, APScheduler, SQLite, and Email."""

from __future__ import annotations

import email
import email.utils
from email.message import EmailMessage
import hashlib
import imaplib
import json
import os
import re
import smtplib
import socket
import sqlite3
import ssl
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from bs4 import BeautifulSoup
from dotenv import load_dotenv
import requests
from requests.adapters import HTTPAdapter
import urllib3.util.connection
from urllib3.util.retry import Retry

load_dotenv()

# Prefer IPv4 on Windows to avoid long ConnectTimeout stalls on broken IPv6 routes
urllib3.util.connection.allowed_gai_family = lambda: socket.AF_INET

HTTP = requests.Session()
HTTP.mount(
    "https://",
    HTTPAdapter(max_retries=Retry(total=2, backoff_factor=0.5, status_forcelist=[500, 502, 503, 504])),
)

IST = ZoneInfo("Asia/Kolkata")
GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b").strip() or "openai/gpt-oss-20b"
DB_PATH = os.getenv("DB_PATH", "weather_agent.db").strip() or "weather_agent.db"

WMO_CODES = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Depositing rime fog", 51: "Light drizzle", 53: "Moderate drizzle",
    55: "Dense drizzle", 61: "Slight rain", 63: "Moderate rain", 65: "Heavy rain",
    71: "Slight snow", 73: "Moderate snow", 75: "Heavy snow", 80: "Slight rain showers",
    81: "Moderate rain showers", 82: "Violent rain showers", 95: "Thunderstorm",
    96: "Thunderstorm with slight hail", 99: "Thunderstorm with heavy hail",
}


def now_ist() -> datetime:
    return datetime.now(IST)


def get_allowed_emails() -> set[str]:
    raw = os.getenv("ALLOWED_EMAILS", "")
    return {addr.strip().lower() for addr in raw.split(",") if addr.strip()}


# ---------------------------------------------------------------------------
# SQLite Persistence
# ---------------------------------------------------------------------------

@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS schedules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL CHECK(kind IN ('once', 'daily')),
                day_target TEXT NOT NULL DEFAULT 'today',
                run_at TEXT,
                daily_time TEXT,
                recipient TEXT NOT NULL,
                city TEXT,
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                active INTEGER NOT NULL DEFAULT 1,
                last_sent_date TEXT,
                last_sent_at TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS processed_emails (
                msg_id TEXT PRIMARY KEY,
                sender TEXT NOT NULL,
                subject TEXT,
                processed_at TEXT NOT NULL
            );
            """
        )
    # Seed location from .env if not already stored in DB
    if get_saved_location() is None:
        env_lat = os.getenv("DEFAULT_LAT", "").strip()
        env_lon = os.getenv("DEFAULT_LON", "").strip()
        env_city = os.getenv("DEFAULT_CITY", "").strip()
        if env_lat and env_lon:
            try:
                save_location(float(env_lat), float(env_lon), env_city or f"{env_lat},{env_lon}")
            except ValueError:
                pass
        elif env_city:
            try:
                geo = geocode_city(env_city)
                save_location(geo["lat"], geo["lon"], geo["name"])
            except Exception:
                pass


def get_setting(key: str) -> str | None:
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None


def set_setting(key: str, value: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


def get_saved_location() -> dict[str, Any] | None:
    lat = get_setting("lat")
    lon = get_setting("lon")
    city = get_setting("city")
    if lat is None or lon is None:
        return None
    return {"lat": float(lat), "lon": float(lon), "city": city or f"{lat},{lon}"}


def save_location(lat: float, lon: float, city: str) -> None:
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        raise ValueError("Latitude must be in [-90, 90] and longitude in [-180, 180].")
    set_setting("lat", str(round(lat, 4)))
    set_setting("lon", str(round(lon, 4)))
    set_setting("city", city.strip())


# ---------------------------------------------------------------------------
# Weather Data (Open-Meteo API + BeautifulSoup4 Scrape of wttr.in)
# ---------------------------------------------------------------------------

def geocode_city(city: str) -> dict[str, Any]:
    resp = HTTP.get(
        "https://geocoding-api.open-meteo.com/v1/search",
        params={"name": city, "count": 1, "language": "en", "format": "json"},
        timeout=15,
    )
    resp.raise_for_status()
    results = resp.json().get("results") or []
    if not results:
        raise ValueError(f"Could not find location '{city}'.")
    top = results[0]
    label = ", ".join(p for p in [top.get("name"), top.get("admin1"), top.get("country")] if p)
    return {"lat": float(top["latitude"]), "lon": float(top["longitude"]), "name": label}


def fetch_open_meteo(lat: float, lon: float, day: str = "today") -> dict[str, Any]:
    idx = 0 if day == "today" else 1
    resp = HTTP.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": lat,
            "longitude": lon,
            "timezone": "Asia/Kolkata",
            "forecast_days": 2,
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,apparent_temperature_max,precipitation_sum,precipitation_probability_max,uv_index_max,wind_speed_10m_max,sunrise,sunset",
            "hourly": "temperature_2m,apparent_temperature,precipitation_probability,precipitation,weather_code,uv_index,wind_speed_10m,visibility",
        },
        timeout=20,
    )
    resp.raise_for_status()
    data = resp.json()
    daily = data["daily"]
    current = data.get("current", {})
    code = int(daily["weather_code"][idx])
    hourly = data.get("hourly", {})
    target_date = daily["time"][idx]
    hourly_rows = []
    if hourly:
        for i, timestamp in enumerate(hourly.get("time", [])):
            if str(timestamp).startswith(target_date):
                hourly_rows.append({
                    "time": timestamp,
                    "temperature": hourly.get("temperature_2m", [])[i] if i < len(hourly.get("temperature_2m", [])) else None,
                    "feels_like": hourly.get("apparent_temperature", [])[i] if i < len(hourly.get("apparent_temperature", [])) else None,
                    "rain_probability": hourly.get("precipitation_probability", [])[i] if i < len(hourly.get("precipitation_probability", [])) else None,
                    "rainfall": hourly.get("precipitation", [])[i] if i < len(hourly.get("precipitation", [])) else None,
                    "weather_code": hourly.get("weather_code", [])[i] if i < len(hourly.get("weather_code", [])) else None,
                    "uv_index": hourly.get("uv_index", [])[i] if i < len(hourly.get("uv_index", [])) else None,
                    "wind_speed": hourly.get("wind_speed_10m", [])[i] if i < len(hourly.get("wind_speed_10m", [])) else None,
                    "visibility": hourly.get("visibility", [])[i] if i < len(hourly.get("visibility", [])) else None,
                })
    return {
        "date": daily["time"][idx],
        "condition": WMO_CODES.get(code, f"Weather code {code}"),
        "temp_min": daily["temperature_2m_min"][idx],
        "temp_max": daily["temperature_2m_max"][idx],
        "feels_max": daily["apparent_temperature_max"][idx],
        "rain_mm": daily["precipitation_sum"][idx],
        "rain_prob": daily["precipitation_probability_max"][idx],
        "uv_max": daily["uv_index_max"][idx],
        "wind_max": daily["wind_speed_10m_max"][idx],
        "current_temp": current.get("temperature_2m"),
        "current_feels": current.get("apparent_temperature"),
        "current_humidity": current.get("relative_humidity_2m"),
        "current_wind": current.get("wind_speed_10m"),
        "current_rain": current.get("precipitation"),
        "current_code": current.get("weather_code"),
        "sunrise": daily.get("sunrise", [None, None])[idx],
        "sunset": daily.get("sunset", [None, None])[idx],
        "hourly": hourly_rows,
    }


def scrape_wttr_in(lat: float, lon: float) -> dict[str, str] | None:
    """Scrape live current weather snapshot from wttr.in HTML using BeautifulSoup4."""
    url = f"https://wttr.in/{lat:.4f},{lon:.4f}"
    headers = {"User-Agent": "Mozilla/5.0 (compatible; WeatherAgent/1.0)"}
    resp = requests.get(url, headers=headers, timeout=12)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    container = soup.select_one("div.term-container")
    if not container:
        return None
    lines = [ln.strip() for ln in container.get_text().splitlines() if ln.strip()]
    # Extract current condition, temperature, wind, precipitation from top header lines
    joined = "\n".join(lines[:10])
    temp_m = re.search(r"([+-]?\d+(?:\(\d+\))?\s*°C)", joined)
    wind_m = re.search(r"([↑↓←→↖↗↘↙]\s*\d+\s*km/h)", joined)
    rain_m = re.search(r"(\d+(?:\.\d+)?\s*mm)", joined)
    cond = None
    for ln in lines[1:5]:
        cleaned = re.sub(r"[\\/_.\"'()\-]+", " ", ln).strip()
        if cleaned and not any(ch.isdigit() for ch in cleaned) and "Weather report" not in cleaned:
            cond = cleaned
            break
    return {
        "source": url,
        "condition": cond or "Unknown",
        "temp": temp_m.group(1) if temp_m else "N/A",
        "wind": wind_m.group(1) if wind_m else "N/A",
        "precip": rain_m.group(1) if rain_m else "N/A",
    }


def build_advice(w: dict[str, Any]) -> dict[str, str]:
    rain_prob = w["rain_prob"] or 0
    rain_mm = w["rain_mm"] or 0
    tmax = w["temp_max"]
    tmin = w["temp_min"]
    uv = w["uv_max"] or 0
    wind = w["wind_max"] or 0

    umbrella = (
        f"Yes, carry an umbrella or raincoat ({rain_prob}% chance, ~{rain_mm} mm)."
        if rain_prob >= 40 or rain_mm >= 1.0
        else f"Not needed ({rain_prob}% rain chance, {rain_mm} mm)."
    )
    if tmax >= 32:
        clothing = "Light, breathable cotton clothes."
    elif tmax >= 22:
        clothing = "Comfortable casual wear; light layer for evening."
    elif tmin >= 12:
        clothing = "Light jacket or sweater, especially morning/night."
    else:
        clothing = "Warm layers/jacket recommended."

    water = (
        "Drink plenty of water (2.5-3L+); heat is high."
        if tmax >= 32
        else "Stay normally hydrated (2L+ throughout the day)."
    )
    sun = (
        f"High UV ({uv}); wear SPF 30+ sunscreen, sunglasses, and a hat."
        if uv >= 6
        else f"Moderate/low UV ({uv}); basic sun protection if outdoors long."
    )
    commute = (
        "Allow extra travel time; wet roads or reduced visibility possible."
        if rain_prob >= 50 or wind >= 35
        else "Normal commute conditions expected."
    )
    outdoor = (
        "Better to schedule outdoor plans in dry windows or indoors."
        if rain_prob >= 60 or tmax >= 38
        else "Good conditions for outdoor walks or exercise."
    )
    laundry = (
        "Dry indoors; rain or high humidity may prevent drying."
        if rain_prob >= 40 or rain_mm >= 0.5
        else "Good day to dry laundry outside."
    )
    return {
        "Umbrella": umbrella,
        "Clothing": clothing,
        "Water": water,
        "Sun": sun,
        "Commute": commute,
        "Outdoor": outdoor,
        "Laundry": laundry,
    }


def generate_weather_report(lat: float, lon: float, city: str, day: str = "today") -> str:
    om = fetch_open_meteo(lat, lon, day=day)
    scraped = None
    scrape_note = "unavailable"
    try:
        scraped = scrape_wttr_in(lat, lon)
        if scraped:
            scrape_note = f"wttr.in ({scraped['temp']}, {scraped['condition']}, wind {scraped['wind']})"
    except Exception as exc:
        scrape_note = f"wttr.in scrape failed ({exc})"

    advice = build_advice(om)
    ts = now_ist().strftime("%Y-%m-%d %H:%M %Z")
    lines = [
        f"Weather Report for {city} ({lat:.4f}, {lon:.4f}) - {day.upper()} ({om['date']})",
        f"Generated: {ts}",
        f"Condition: {om['condition']} | Temp: {om['temp_min']}°C to {om['temp_max']}°C (feels like {om['feels_max']}°C)",
        f"Rain: {om['rain_prob']}% chance, {om['rain_mm']} mm | Max UV: {om['uv_max']} | Max Wind: {om['wind_max']} km/h",
    ]
    if day == "today" and om.get("current_temp") is not None:
        lines.append(
            f"Current (Open-Meteo): {om['current_temp']}°C, Humidity {om['current_humidity']}%, Wind {om['current_wind']} km/h"
        )
    lines.append(f"Live Scrape (BeautifulSoup4): {scrape_note}")
    lines.append("")
    lines.append("Practical Advice:")
    for k, v in advice.items():
        lines.append(f"- {k}: {v}")
    lines.append("")
    lines.append("Sources: Open-Meteo Forecast API & wttr.in (scraped via BeautifulSoup4)")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Groq Natural Language Orchestrator
# ---------------------------------------------------------------------------

def groq_parse_instruction(user_text: str, saved_loc: dict[str, Any] | None) -> dict[str, Any]:
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is not set in .env.")

    loc_desc = (
        f"{saved_loc['city']} ({saved_loc['lat']}, {saved_loc['lon']})"
        if saved_loc
        else "NOT SET"
    )
    now_str = now_ist().strftime("%Y-%m-%d %H:%M (%A)")
    system_prompt = (
        "You are a weather assistant intent parser. Convert the user's message into a single JSON object.\n"
        f"Current Asia/Kolkata time: {now_str}\n"
        f"Saved user location: {loc_desc}\n\n"
        "Allowed actions:\n"
        '- "get_weather": user asks for today or tomorrow weather in terminal.\n'
        '- "email_weather": user wants weather emailed immediately.\n'
        '- "schedule_once": user wants a one-time scheduled weather email at a specific date/time.\n'
        '- "schedule_daily": user wants a recurring daily scheduled weather email at HH:MM.\n'
        '- "list_schedules": user wants to see active schedules.\n'
        '- "cancel_schedule": user wants to cancel a schedule by id.\n'
        '- "set_location": user wants to set or change their city/coordinates.\n'
        '- "clarify": request is ambiguous, missing required time/location, or not weather-related.\n\n'
        "Return ONLY valid JSON with keys:\n"
        '{"action": str, "day": "today"|"tomorrow", "city": str|null, "lat": float|null, '
        '"lon": float|null, "run_at": "YYYY-MM-DD HH:MM"|null, "daily_time": "HH:MM"|null, '
        '"schedule_id": int|null, "recipient_email": str|null, "question": str|null}\n'
        "Rules: If location is NOT SET and user didn't provide a city/coords for a weather/schedule action, "
        'set action="clarify" and ask for their city or coordinates in "question". '
        "Never invent times or coordinates."
    )

    resp = requests.post(
        GROQ_API_URL,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "model": DEFAULT_GROQ_MODEL,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_text},
            ],
        },
        timeout=20,
    )
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]
    return json.loads(content)


def groq_weather_chat(question: str, weather_context: dict[str, Any]) -> str:
    """Answer a weather question using supplied real weather data; never invent values."""
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is not set.")

    system_prompt = (
        "You are a helpful weather assistant. Answer ONLY using the supplied JSON weather data. "
        "If the data does not contain a requested value, say it is unavailable. "
        "Do not invent values or claim live/current details beyond the data."
    )
    resp = requests.post(
        GROQ_API_URL,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "model": DEFAULT_GROQ_MODEL,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"Question: {question}\nActual weather data JSON:\n{json.dumps(weather_context, ensure_ascii=False)}"},
            ],
        },
        timeout=20,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"].strip()


def validate_intent(intent: dict[str, Any]) -> tuple[bool, str]:
    valid_actions = {
        "get_weather", "email_weather", "schedule_once", "schedule_daily",
        "list_schedules", "cancel_schedule", "set_location", "clarify",
    }
    action = intent.get("action")
    if action not in valid_actions:
        return False, "Could not understand that action. Please rephrase."
    if action == "clarify":
        return False, intent.get("question") or "Could you clarify your request?"

    day = intent.get("day") or "today"
    if day not in ("today", "tomorrow"):
        return False, "I can only report weather for 'today' or 'tomorrow'."
    intent["day"] = day

    if action == "schedule_once":
        run_at = intent.get("run_at")
        if not run_at:
            return False, "Please specify the date and time (YYYY-MM-DD HH:MM) in Asia/Kolkata."
        try:
            dt = datetime.strptime(run_at, "%Y-%m-%d %H:%M").replace(tzinfo=IST)
        except ValueError:
            return False, f"Invalid date/time '{run_at}'. Use YYYY-MM-DD HH:MM."
        if dt <= now_ist():
            return False, f"Scheduled time {run_at} IST is in the past. Please choose a future time."

    if action == "schedule_daily":
        dt_str = intent.get("daily_time")
        if not dt_str or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", dt_str):
            return False, "Please specify a valid daily time in 24-hour HH:MM format (e.g. 07:30)."

    if action == "cancel_schedule" and not isinstance(intent.get("schedule_id"), int):
        return False, "Please specify the numeric schedule ID to cancel."

    return True, ""


# ---------------------------------------------------------------------------
# Email (SMTP + IMAP with TLS, Auth Allowlist, Dedup, Loop Prevention)
# ---------------------------------------------------------------------------

def send_email(to_addr: str, subject: str, body: str, html_body: str | None = None) -> None:
    smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip()
    smtp_port = int(os.getenv("SMTP_PORT", "587").strip())
    sender = os.getenv("EMAIL_ADDRESS", "").strip()
    password = os.getenv("EMAIL_APP_PASSWORD", "").strip()
    if not sender or not password:
        raise RuntimeError("EMAIL_ADDRESS or EMAIL_APP_PASSWORD is missing in .env.")

    allowed = get_allowed_emails()
    if allowed and to_addr.strip().lower() not in allowed:
        raise PermissionError(f"Recipient '{to_addr}' is not in ALLOWED_EMAILS.")

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg["X-Weather-Agent"] = "auto-reply"
    msg["Auto-Submitted"] = "auto-replied"
    msg.set_content(body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    ctx = ssl.create_default_context()
    if smtp_port == 465:
        with smtplib.SMTP_SSL(smtp_host, smtp_port, context=ctx, timeout=20) as server:
            server.login(sender, password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as server:
            server.starttls(context=ctx)
            server.login(sender, password)
            server.send_message(msg)


def extract_email_body(msg: email.message.Message) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition", "")):
                payload = part.get_payload(decode=True)
                if payload:
                    return payload.decode(part.get_content_charset() or "utf-8", errors="replace").strip()
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            return payload.decode(msg.get_content_charset() or "utf-8", errors="replace").strip()
    return ""


def poll_imap_once() -> int:
    """Check unseen emails via IMAP-SSL, execute authorized instructions, prevent duplicates/loops."""
    imap_host = os.getenv("IMAP_HOST", "imap.gmail.com").strip()
    imap_port = int(os.getenv("IMAP_PORT", "993").strip())
    addr = os.getenv("EMAIL_ADDRESS", "").strip()
    password = os.getenv("EMAIL_APP_PASSWORD", "").strip()
    allowed = get_allowed_emails()
    if not addr or not password:
        raise RuntimeError("EMAIL_ADDRESS or EMAIL_APP_PASSWORD is missing in .env.")
    if not allowed:
        raise RuntimeError("ALLOWED_EMAILS is empty. Refusing to process emails without an allowlist.")

    processed_count = 0
    ctx = ssl.create_default_context()
    with imaplib.IMAP4_SSL(imap_host, imap_port, ssl_context=ctx) as mail:
        mail.login(addr, password)
        mail.select("INBOX")
        status, data = mail.search(None, "UNSEEN")
        if status != "OK" or not data[0]:
            return 0

        for num in data[0].split():
            st, msg_data = mail.fetch(num, "(RFC822)")
            if st != "OK" or not msg_data or not msg_data[0]:
                continue
            raw_bytes = msg_data[0][1]
            msg = email.message_from_bytes(raw_bytes)
            _, sender_email = email.utils.parseaddr(msg.get("From", ""))
            sender_email = sender_email.strip().lower()
            subject = msg.get("Subject", "(no subject)")

            # Loop prevention: ignore auto-replies from ourselves or other bots
            if msg.get("X-Weather-Agent") or msg.get("Auto-Submitted", "").lower() == "auto-replied":
                mail.store(num, "+FLAGS", "\\Seen")
                continue

            # Authorization check
            if sender_email not in allowed:
                mail.store(num, "+FLAGS", "\\Seen")
                continue

            # Deduplication via SQLite
            raw_id = msg.get("Message-ID") or hashlib.sha256(raw_bytes).hexdigest()
            with get_conn() as conn:
                exists = conn.execute("SELECT 1 FROM processed_emails WHERE msg_id = ?", (raw_id,)).fetchone()
                if exists:
                    mail.store(num, "+FLAGS", "\\Seen")
                    continue
                conn.execute(
                    "INSERT INTO processed_emails(msg_id, sender, subject, processed_at) VALUES(?, ?, ?, ?)",
                    (raw_id, sender_email, subject, now_ist().isoformat()),
                )

            mail.store(num, "+FLAGS", "\\Seen")
            body = extract_email_body(msg)
            instruction = f"{subject}\n{body}".strip()
            reply_text = handle_instruction(instruction, source="email", requester_email=sender_email)
            send_email(sender_email, f"Re: {subject}", reply_text)
            processed_count += 1
    return processed_count


# ---------------------------------------------------------------------------
# APScheduler + SQLite Schedule Restoration (Never Sent Twice)
# ---------------------------------------------------------------------------

scheduler = BackgroundScheduler(timezone=IST)


def execute_scheduled_job(schedule_id: int) -> None:
    today_str = now_ist().strftime("%Y-%m-%d")
    now_iso = now_ist().isoformat()

    with get_conn() as conn:
        row = conn.execute("SELECT * FROM schedules WHERE id = ? AND active = 1", (schedule_id,)).fetchone()
        if not row:
            return
        if row["kind"] == "once" and row["last_sent_at"] is not None:
            return
        if row["kind"] == "daily" and row["last_sent_date"] == today_str:
            return

        # Claim before sending so a schedule is never sent twice
        if row["kind"] == "once":
            conn.execute(
                "UPDATE schedules SET active = 0, last_sent_date = ?, last_sent_at = ? WHERE id = ?",
                (today_str, now_iso, schedule_id),
            )
        else:
            conn.execute(
                "UPDATE schedules SET last_sent_date = ?, last_sent_at = ? WHERE id = ?",
                (today_str, now_iso, schedule_id),
            )

    city = row["city"] or f"{row['lat']},{row['lon']}"
    report = generate_weather_report(row["lat"], row["lon"], city, day=row["day_target"])
    send_email(row["recipient"], f"Scheduled Weather ({row['day_target'].title()}) - {city}", report)


def register_schedule_in_apscheduler(row: sqlite3.Row) -> None:
    job_id = f"sched_{row['id']}"
    if row["kind"] == "once" and row["run_at"]:
        run_dt = datetime.strptime(row["run_at"], "%Y-%m-%d %H:%M").replace(tzinfo=IST)
        if run_dt <= now_ist():
            with get_conn() as conn:
                conn.execute("UPDATE schedules SET active = 0 WHERE id = ?", (row["id"],))
            return
        scheduler.add_job(
            execute_scheduled_job,
            trigger=DateTrigger(run_date=run_dt, timezone=IST),
            args=[row["id"]],
            id=job_id,
            replace_existing=True,
        )
    elif row["kind"] == "daily" and row["daily_time"]:
        hour, minute = map(int, row["daily_time"].split(":"))
        scheduler.add_job(
            execute_scheduled_job,
            trigger=CronTrigger(hour=hour, minute=minute, timezone=IST),
            args=[row["id"]],
            id=job_id,
            replace_existing=True,
        )


def init_scheduler() -> None:
    if not scheduler.running:
        scheduler.start()
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM schedules WHERE active = 1").fetchall()
    for row in rows:
        register_schedule_in_apscheduler(row)


def create_schedule(
    kind: str, day_target: str, recipient: str, lat: float, lon: float, city: str,
    run_at: str | None = None, daily_time: str | None = None,
) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO schedules(kind, day_target, run_at, daily_time, recipient, city, lat, lon, active, created_at)
            VALUES(?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (kind, day_target, run_at, daily_time, recipient, city, lat, lon, now_ist().isoformat()),
        )
        sched_id = cur.lastrowid
        row = conn.execute("SELECT * FROM schedules WHERE id = ?", (sched_id,)).fetchone()
    register_schedule_in_apscheduler(row)
    return int(sched_id)


def list_schedules_text() -> str:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM schedules WHERE active = 1 ORDER BY id").fetchall()
    if not rows:
        return "No active schedules."
    lines = ["Active Schedules (Asia/Kolkata):"]
    for r in rows:
        when = r["run_at"] if r["kind"] == "once" else f"Daily at {r['daily_time']}"
        lines.append(f"- ID {r['id']} [{r['kind']}] {when} | {r['day_target']} | {r['city']} -> {r['recipient']}")
    return "\n".join(lines)


def cancel_schedule_by_id(schedule_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("UPDATE schedules SET active = 0 WHERE id = ? AND active = 1", (schedule_id,))
        changed = cur.rowcount > 0
    job = scheduler.get_job(f"sched_{schedule_id}")
    if job:
        job.remove()
    return changed


# ---------------------------------------------------------------------------
# Custom Orchestrator
# ---------------------------------------------------------------------------

def resolve_location_for_intent(intent: dict[str, Any]) -> dict[str, Any] | None:
    if intent.get("lat") is not None and intent.get("lon") is not None:
        lat, lon = float(intent["lat"]), float(intent["lon"])
        city = intent.get("city") or f"{lat:.4f},{lon:.4f}"
        return {"lat": lat, "lon": lon, "city": city}
    if intent.get("city"):
        geo = geocode_city(intent["city"])
        return {"lat": geo["lat"], "lon": geo["lon"], "city": geo["name"]}
    return get_saved_location()


def handle_instruction(user_text: str, source: str = "terminal", requester_email: str | None = None) -> str:
    saved_loc = get_saved_location()
    intent = groq_parse_instruction(user_text, saved_loc)
    ok, err = validate_intent(intent)
    if not ok:
        return err

    action = intent["action"]
    if action == "list_schedules":
        return list_schedules_text()

    if action == "cancel_schedule":
        sid = int(intent["schedule_id"])
        return f"Schedule {sid} cancelled." if cancel_schedule_by_id(sid) else f"Active schedule {sid} not found."

    loc = resolve_location_for_intent(intent)
    if loc is None:
        return "No location is set. Please provide a city name or set your coordinates first."

    if action == "set_location":
        save_location(loc["lat"], loc["lon"], loc["city"])
        return f"Location saved: {loc['city']} ({loc['lat']:.4f}, {loc['lon']:.4f})."

    day = intent["day"]
    if action == "get_weather":
        report = generate_weather_report(loc["lat"], loc["lon"], loc["city"], day=day)
        if source == "email" and requester_email:
            return report
        return report

    allowed = sorted(get_allowed_emails())
    default_recipient = requester_email or (allowed[0] if allowed else os.getenv("EMAIL_ADDRESS", "").strip())
    recipient = (intent.get("recipient_email") or default_recipient).strip().lower()
    if not recipient:
        return "No recipient email configured. Set EMAIL_ADDRESS and ALLOWED_EMAILS in .env."

    if action == "email_weather":
        report = generate_weather_report(loc["lat"], loc["lon"], loc["city"], day=day)
        send_email(recipient, f"Weather Report ({day.title()}) - {loc['city']}", report)
        return f"Weather report for {loc['city']} ({day}) sent to {recipient}."

    if action == "schedule_once":
        sid = create_schedule("once", day, recipient, loc["lat"], loc["lon"], loc["city"], run_at=intent["run_at"])
        return f"One-time schedule #{sid} created for {intent['run_at']} IST -> {recipient}."

    if action == "schedule_daily":
        sid = create_schedule("daily", day, recipient, loc["lat"], loc["lon"], loc["city"], daily_time=intent["daily_time"])
        return f"Daily schedule #{sid} created for {intent['daily_time']} IST -> {recipient}."

    return "Unhandled action."


# ---------------------------------------------------------------------------
# Terminal Menu & Connection Tests
# ---------------------------------------------------------------------------

def test_connections() -> None:
    print("\n--- Testing Connections ---")
    # 1. Open-Meteo
    try:
        om = fetch_open_meteo(28.6139, 77.2090, "today")
        print(f"[OK] Open-Meteo: Delhi {om['temp_min']}..{om['temp_max']}°C, {om['condition']}")
    except Exception as exc:
        print(f"[FAIL] Open-Meteo: {exc}")

    # 2. wttr.in BeautifulSoup4 scrape
    try:
        sc = scrape_wttr_in(28.6139, 77.2090)
        print(f"[OK] wttr.in scrape: {sc}")
    except Exception as exc:
        print(f"[FAIL] wttr.in scrape: {exc}")

    # 3. Groq API
    try:
        parsed = groq_parse_instruction("What is the weather today in Delhi?", {"city": "Delhi", "lat": 28.6139, "lon": 77.209})
        print(f"[OK] Groq API ({DEFAULT_GROQ_MODEL}): {parsed.get('action')}")
    except Exception as exc:
        print(f"[FAIL] Groq API: {exc}")

    # 4. SMTP
    smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip()
    smtp_port = int(os.getenv("SMTP_PORT", "587").strip())
    addr = os.getenv("EMAIL_ADDRESS", "").strip()
    pwd = os.getenv("EMAIL_APP_PASSWORD", "").strip()
    if addr and pwd:
        try:
            ctx = ssl.create_default_context()
            with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as s:
                s.starttls(context=ctx)
                s.login(addr, pwd)
            print("[OK] SMTP TLS login succeeded.")
        except Exception as exc:
            print(f"[FAIL] SMTP: {exc}")
    else:
        print("[SKIP] SMTP: EMAIL_ADDRESS or EMAIL_APP_PASSWORD not set in .env.")

    # 5. IMAP
    imap_host = os.getenv("IMAP_HOST", "imap.gmail.com").strip()
    imap_port = int(os.getenv("IMAP_PORT", "993").strip())
    if addr and pwd:
        try:
            ctx = ssl.create_default_context()
            with imaplib.IMAP4_SSL(imap_host, imap_port, ssl_context=ctx) as m:
                m.login(addr, pwd)
            print("[OK] IMAP SSL login succeeded.")
        except Exception as exc:
            print(f"[FAIL] IMAP: {exc}")
    else:
        print("[SKIP] IMAP: EMAIL_ADDRESS or EMAIL_APP_PASSWORD not set in .env.")


def prompt_set_location() -> None:
    choice = input("Enter city name OR 'lat,lon' (e.g. 28.6139,77.2090): ").strip()
    if not choice:
        print("Cancelled.")
        return
    if "," in choice:
        parts = [p.strip() for p in choice.split(",", 1)]
        try:
            lat, lon = float(parts[0]), float(parts[1])
            save_location(lat, lon, f"{lat:.4f},{lon:.4f}")
            print(f"Saved coordinates: {lat:.4f}, {lon:.4f}")
            return
        except ValueError:
            pass
    try:
        geo = geocode_city(choice)
        save_location(geo["lat"], geo["lon"], geo["name"])
        print(f"Saved location: {geo['name']} ({geo['lat']:.4f}, {geo['lon']:.4f})")
    except Exception as exc:
        print(f"Error: {exc}")


def run_email_agent_loop() -> None:
    poll_sec = int(os.getenv("EMAIL_POLL_SECONDS", "30").strip() or "30")
    print(f"Email agent started (polling every {poll_sec}s). Press Ctrl+C to stop.")
    try:
        while True:
            try:
                count = poll_imap_once()
                if count:
                    print(f"[{now_ist().strftime('%H:%M:%S')}] Processed {count} email(s).")
            except Exception as exc:
                print(f"[{now_ist().strftime('%H:%M:%S')}] Email poll error: {exc}")
            time.sleep(poll_sec)
    except KeyboardInterrupt:
        print("\nEmail agent stopped.")


def main() -> None:
    init_db()
    init_scheduler()
    menu = (
        "\n=== AI Weather Agent ===\n"
        "1. instruction\n"
        "2. weather now\n"
        "3. set coordinates\n"
        "4. view schedules\n"
        "5. cancel schedule\n"
        "6. test connections\n"
        "7. start email agent\n"
        "8. exit\n"
    )
    try:
        while True:
            print(menu, end="")
            choice = input("Select (1-8): ").strip().lower()
            if choice in ("1", "instruction"):
                text = input("Instruction: ").strip()
                if text:
                    try:
                        print("\n" + handle_instruction(text))
                    except Exception as exc:
                        print(f"Error: {exc}")
            elif choice in ("2", "weather now"):
                loc = get_saved_location()
                if not loc:
                    print("No location is set yet.")
                    prompt_set_location()
                    loc = get_saved_location()
                if loc:
                    day = input("Day (today/tomorrow) [today]: ").strip().lower() or "today"
                    if day not in ("today", "tomorrow"):
                        print("Please enter 'today' or 'tomorrow'.")
                    else:
                        try:
                            print("\n" + generate_weather_report(loc["lat"], loc["lon"], loc["city"], day=day))
                        except Exception as exc:
                            print(f"Error fetching weather: {exc}")
            elif choice in ("3", "set coordinates"):
                prompt_set_location()
            elif choice in ("4", "view schedules"):
                print("\n" + list_schedules_text())
            elif choice in ("5", "cancel schedule"):
                sid_str = input("Schedule ID to cancel: ").strip()
                if sid_str.isdigit():
                    ok = cancel_schedule_by_id(int(sid_str))
                    print("Cancelled." if ok else "Active schedule not found.")
                else:
                    print("Invalid ID.")
            elif choice in ("6", "test connections"):
                test_connections()
            elif choice in ("7", "start email agent"):
                run_email_agent_loop()
            elif choice in ("8", "exit"):
                break
            else:
                print("Invalid choice.")
    finally:
        if scheduler.running:
            scheduler.shutdown(wait=False)


if __name__ == "__main__":
    main()
