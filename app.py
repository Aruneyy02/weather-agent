import os
import re
import hmac
from datetime import datetime

from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.cron import CronTrigger
from flask import Flask, jsonify, render_template, request, Response

import agent
import lifestyle


def create_app():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.getenv("WEB_SECRET_KEY", os.urandom(24))

    agent.init_db()
    ensure_web_tables()

    if not agent.scheduler.running:
        agent.init_scheduler()

    @app.context_processor
    def navigation():
        return {"app_name": "Weather Agent"}

    @app.before_request
    def protect_sensitive_routes():
        username = os.getenv("WEB_USERNAME", "").strip()
        password = os.getenv("WEB_PASSWORD", "")
        if not username or not password:
            return None
        sensitive = (
            request.path.startswith("/email")
            or request.path.startswith("/settings")
            or request.path.startswith("/api/email")
            or request.path.startswith("/api/location")
            or request.path.startswith("/api/schedules")
        )
        if not sensitive:
            return None
        auth = request.authorization
        if auth and hmac.compare_digest(auth.username or "", username) and hmac.compare_digest(auth.password or "", password):
            return None
        return Response("Authentication required.", 401, {"WWW-Authenticate": 'Basic realm="Weather Agent"'})

    def default_location():
        saved = agent.get_saved_location()
        if saved:
            return saved
        try:
            geo = agent.geocode_city("Coimbatore, Tamil Nadu, India")
            loc = {"lat": geo["lat"], "lon": geo["lon"], "city": geo["name"]}
            agent.save_location(loc["lat"], loc["lon"], loc["city"])
            return loc
        except Exception:
            loc = {"lat": 11.0168, "lon": 76.9558, "city": "Coimbatore, Tamil Nadu, India"}
            agent.save_location(loc["lat"], loc["lon"], loc["city"])
            return loc

    def weather_payload(loc):
        today = agent.fetch_open_meteo(loc["lat"], loc["lon"], "today")
        tomorrow = agent.fetch_open_meteo(loc["lat"], loc["lon"], "tomorrow")
        code = today.get("current_code")
        condition = agent.WMO_CODES.get(int(code), today["condition"]) if code is not None else today["condition"]
        return {
            "location": loc,
            "current": {
                "temperature": today.get("current_temp"),
                "feels_like": today.get("current_feels"),
                "humidity": today.get("current_humidity"),
                "wind_speed": today.get("current_wind"),
                "rainfall": today.get("current_rain"),
                "condition": condition,
            },
            "today": today,
            "tomorrow": tomorrow,
            "last_updated": agent.now_ist().strftime("%Y-%m-%d %H:%M %Z"),
        }

    def authorized_emails():
        return sorted(agent.get_allowed_emails())

    @app.get("/")
    def index():
        return render_template("dashboard.html")

    @app.get("/weather")
    def weather_page():
        return render_template("weather.html")

    @app.get("/chat")
    def chat_page():
        return render_template("chatbot.html")

    @app.get("/email")
    def email_page():
        return render_template("email.html")

    @app.get("/settings")
    def settings_page():
        return render_template("settings.html")

    @app.get("/lifestyle")
    def lifestyle_page():
        return render_template("lifestyle.html")

    @app.get("/api/lifestyle")
    def lifestyle_api():
        city = request.args.get("city", "").strip()
        try:
            loc = default_location()
            if city:
                geo = agent.geocode_city(city)
                loc = {"lat": geo["lat"], "lon": geo["lon"], "city": geo["name"]}
            today = agent.fetch_open_meteo(loc["lat"], loc["lon"], "today")
            tomorrow = agent.fetch_open_meteo(loc["lat"], loc["lon"], "tomorrow")
            weather = lifestyle_weather(today)
            advice = build_lifestyle_advice(weather)
            try:
                ai_precautions = agent.groq_weather_chat(
                    "Convert only the supplied actual data into simple weather precautions.",
                    {"weather": today, "deterministic_precautions": advice["precautions"]},
                )
            except Exception:
                ai_precautions = None
            payload = weather_payload(loc)
            payload["lifestyle"] = advice
            payload["ai_precautions"] = ai_precautions
            payload["tomorrow"] = tomorrow
            return jsonify(payload)
        except Exception as exc:
            return jsonify({"error": f"Lifestyle weather unavailable: {exc}"}), 502

    @app.post("/api/lifestyle/email")
    def lifestyle_email_api():
        try:
            recipient = first_authorized_email()
            if not recipient:
                return jsonify({"error": "No authorized recipient is configured in SQLite."}), 400
            app.config["LIFESTYLE_EMAIL_SENDER"]()
            return jsonify({"success": True, "message": f"Daily lifestyle report sent successfully to {recipient}."})
        except Exception as exc:
            try:
                record_email(first_authorized_email() or "", "today", "Your Daily Weather, Clothing & Outdoor Activity Report", "failed", str(exc))
            except Exception:
                pass
            return jsonify({"error": f"Email send failed: {exc}"}), 502

    @app.get("/api/weather")
    def weather_api():
        city = request.args.get("city", "").strip()
        try:
            loc = default_location()
            if city:
                geo = agent.geocode_city(city)
                loc = {"lat": geo["lat"], "lon": geo["lon"], "city": geo["name"]}
            return jsonify(weather_payload(loc))
        except Exception as exc:
            return jsonify({"error": f"Weather data unavailable: {exc}"}), 502

    @app.post("/api/location")
    def location_api():
        city = (request.get_json(silent=True) or {}).get("city", "").strip()
        if not city or len(city) > 100 or not re.fullmatch(r"[A-Za-z0-9 ,.'-]+", city):
            return jsonify({"error": "Enter a valid city name."}), 400
        try:
            geo = agent.geocode_city(city)
            agent.save_location(geo["lat"], geo["lon"], geo["name"])
            return jsonify({"location": {"lat": geo["lat"], "lon": geo["lon"], "city": geo["name"]}})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 502

    def city_from_question(question):
        match = re.search(r"\b(?:in|for)\s+([A-Za-z][A-Za-z .'-]{1,80}?)(?:\?|$)", question, re.I)
        if match:
            city = match.group(1).strip()
            city = re.sub(r"\s+(today|tomorrow)\s*$", "", city, flags=re.I)
            if city.lower() not in ("today", "tomorrow"):
                return city
        return None

    @app.post("/api/chat")
    def chat_api():
        data = request.get_json(silent=True) or {}
        question = str(data.get("message", "")).strip()
        if not question:
            return jsonify({"error": "Please enter a question."}), 400
        if len(question) > 500:
            return jsonify({"error": "Question is too long."}), 400
        try:
            city = city_from_question(question)
            loc = default_location()
            if city:
                geo = agent.geocode_city(city)
                loc = {"lat": geo["lat"], "lon": geo["lon"], "city": geo["name"]}
            weather = weather_payload(loc)
            answer = agent.groq_weather_chat(question, weather)
            return jsonify({"answer": answer, "location": loc})
        except Exception as exc:
            return jsonify({"error": f"Chat unavailable: {exc}"}), 502

    @app.get("/api/email")
    def email_api():
        emails = authorized_emails()
        with agent.get_conn() as conn:
            history = conn.execute(
                "SELECT recipient, day_target, subject, status, sent_at, error FROM email_history ORDER BY id DESC LIMIT 20"
            ).fetchall()
        return jsonify({
            "authorized_email": emails[0] if emails else None,
            "authorized_emails": emails,
            "history": [dict(row) for row in history],
        })

    @app.post("/api/email/send")
    def send_email_api():
        data = request.get_json(silent=True) or {}
        day = data.get("day", "today")
        recipient = str(data.get("recipient", "")).strip().lower()
        if day not in ("today", "tomorrow"):
            return jsonify({"error": "Day must be today or tomorrow."}), 400
        emails = authorized_emails()
        if not emails:
            return jsonify({"error": "No authorized recipients are configured."}), 400
        if recipient not in emails:
            return jsonify({"error": "Recipient is not authorized."}), 403
        try:
            loc = default_location()
            report = agent.generate_weather_report(loc["lat"], loc["lon"], loc["city"], day=day)
            subject = f"Weather Report ({day.title()}) - {loc['city']}"
            agent.send_email(recipient, subject, report)
            record_email(recipient, day, subject, "sent")
            return jsonify({"success": True, "message": f"Email sent successfully to {recipient}."})
        except Exception as exc:
            record_email(recipient, day, f"Weather Report ({day.title()})", "failed", str(exc))
            return jsonify({"error": f"Email send failed: {exc}"}), 502

    def record_email(recipient, day, subject, status, error=None):
        with agent.get_conn() as conn:
            conn.execute(
                "INSERT INTO email_history(recipient, day_target, subject, status, sent_at, error) VALUES (?, ?, ?, ?, ?, ?)",
                (recipient, day, subject, status, agent.now_ist().isoformat(), error),
            )

    @app.get("/api/schedules")
    def schedules_api():
        with agent.get_conn() as conn:
            rows = conn.execute("SELECT * FROM schedules ORDER BY id").fetchall()
        result = []
        for row in rows:
            schedule = dict(row)
            job = agent.scheduler.get_job(f"sched_{row['id']}")
            schedule["next_run"] = job.next_run_time.isoformat() if job and job.next_run_time else None
            result.append(schedule)
        return jsonify({"schedules": result, "running": agent.scheduler.running})

    @app.post("/api/schedules/<int:schedule_id>/toggle")
    def toggle_schedule(schedule_id):
        with agent.get_conn() as conn:
            row = conn.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
            if not row:
                return jsonify({"error": "Schedule not found."}), 404
            active = 0 if row["active"] else 1
            conn.execute("UPDATE schedules SET active=? WHERE id=?", (active, schedule_id))
            updated = conn.execute("SELECT * FROM schedules WHERE id=?", (schedule_id,)).fetchone()
        job = agent.scheduler.get_job(f"sched_{schedule_id}")
        if job:
            job.remove()
        if active:
            agent.register_schedule_in_apscheduler(updated)
        return jsonify({"success": True, "active": bool(active)})

    def send_lifestyle_email():
        loc = default_location()
        today = agent.fetch_open_meteo(loc["lat"], loc["lon"], "today")
        tomorrow = agent.fetch_open_meteo(loc["lat"], loc["lon"], "tomorrow")
        weather = lifestyle_weather(today)
        advice = build_lifestyle_advice(weather)
        recipient = first_authorized_email()
        if not recipient:
            raise RuntimeError("No authorized recipient is configured in SQLite.")
        html = render_template(
            "lifestyle_email.html",
            location=loc,
            weather=today,
            tomorrow=tomorrow,
            precautions=advice["precautions"],
            clothing=advice["clothing"],
            walking=advice["walking"],
            cycling=advice["cycling"],
            outdoor=advice["outdoor"],
        )
        text = "Daily lifestyle weather report. HTML email content unavailable in text view."
        agent.send_email(recipient, "Your Daily Weather, Clothing & Outdoor Activity Report", text, html)
        record_email(recipient, "today", "Your Daily Weather, Clothing & Outdoor Activity Report", "sent")

    app.config["LIFESTYLE_EMAIL_SENDER"] = send_lifestyle_email
    if not agent.scheduler.get_job("daily_lifestyle_0900"):
        agent.scheduler.add_job(
            send_scheduled_lifestyle_email,
            CronTrigger(hour=9, minute=0, timezone=agent.IST),
            id="daily_lifestyle_0900",
            replace_existing=True,
        )

    return app


def send_scheduled_lifestyle_email():
    global app
    with app.app_context():
        app.config["LIFESTYLE_EMAIL_SENDER"]()


def lifestyle_weather(today):
    return {
        "current_temp": today.get("current_temp"),
        "current_feels": today.get("current_feels"),
        "temp_min": today.get("temp_min"),
        "temp_max": today.get("temp_max"),
        "feels_max": today.get("feels_max"),
        "current_humidity": today.get("current_humidity"),
        "current_wind": today.get("current_wind"),
        "wind_max": today.get("wind_max"),
        "rain_prob": today.get("rain_prob"),
        "rain_mm": today.get("rain_mm"),
        "uv_max": today.get("uv_max"),
        "current_code": today.get("current_code"),
        "hourly": today.get("hourly") or [],
        "visibility": None,
    }


def build_lifestyle_advice(weather):
    return {
        "precautions": lifestyle.precautions(weather),
        "clothing": lifestyle.clothing(weather),
        "walking": lifestyle.walking(weather),
        "cycling": lifestyle.cycling(weather),
        "outdoor": lifestyle.best_outdoor_times(weather),
    }


def first_authorized_email():
    with agent.get_conn() as conn:
        row = conn.execute("SELECT email FROM authorized_emails WHERE active=1 ORDER BY id LIMIT 1").fetchone()
    if row:
        return row["email"]
    return None


def ensure_web_tables():
    with agent.get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS authorized_emails (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS email_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recipient TEXT NOT NULL,
                day_target TEXT NOT NULL,
                subject TEXT,
                status TEXT NOT NULL,
                sent_at TEXT NOT NULL,
                error TEXT
            )
            """
        )
        for email_address in sorted(agent.get_allowed_emails()):
            conn.execute(
                "INSERT OR IGNORE INTO authorized_emails(email, active, created_at) VALUES (?, 1, ?)",
                (email_address.lower(), agent.now_ist().isoformat()),
            )


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
