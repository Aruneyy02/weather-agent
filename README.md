<<<<<<< HEAD
# AI Weather Agent Web Application

A Flask web dashboard for the existing terminal AI Weather Agent. It uses the same `agent.py` functions and SQLite database for Open-Meteo weather, Groq AI, SMTP/IMAP email, BeautifulSoup4 scraping, and APScheduler.

## Features

- Responsive dashboard, weather search, forecasts, and current conditions
- Groq weather chatbot grounded in actual Open-Meteo data
- Authorized-recipient email reports and send history
- SQLite schedule viewing and enable/disable controls
- Existing terminal application remains available through `python agent.py`
- Daily Lifestyle Advisor for clothing, walking, cycling, outdoor times, precautions, and HTML email reports

## Technology

Python, Flask, Bootstrap 5, JavaScript, Groq, Open-Meteo, BeautifulSoup4, APScheduler, SQLite, SMTP, and IMAP.

## Install (Windows PowerShell)

```powershell
cd "D:\internship project\whether agent"
python -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and set at least `GROQ_API_KEY`, `EMAIL_ADDRESS`, `EMAIL_APP_PASSWORD`, and `ALLOWED_EMAILS` if those features are needed.

## Run

```powershell
python app.py
```

Open http://127.0.0.1:5000

The **Daily Lifestyle Advisor** is available at http://127.0.0.1:5000/lifestyle. It calculates deterministic clothing and outdoor advice from actual Open-Meteo values. Groq is optional for wording; if unavailable, the app still uses the supported deterministic precautions. A daily 09:00 Asia/Kolkata email job is registered once and uses the first active address in the `authorized_emails` SQLite table (seeded from `ALLOWED_EMAILS`).

## Environment variables

- `GROQ_API_KEY`: Groq API key
- `GROQ_MODEL`: optional Groq model
- `DEFAULT_CITY`, `DEFAULT_LAT`, `DEFAULT_LON`: optional initial location
- `SMTP_HOST`, `SMTP_PORT`: outgoing mail settings
- `IMAP_HOST`, `IMAP_PORT`: incoming mail settings
- `EMAIL_ADDRESS`, `EMAIL_APP_PASSWORD`: sender account credentials
- `ALLOWED_EMAILS`: comma-separated authorized recipients
- `DB_PATH`: existing SQLite database path
- `WEB_SECRET_KEY`: optional Flask session secret
- `WEB_USERNAME`, `WEB_PASSWORD`: optional Basic authentication for email/settings routes

Never commit `.env`. For Gmail, use an account App Password, not the normal account password.

## Email configuration

Add sender and recipient addresses to `.env`, for example:

```text
EMAIL_ADDRESS=sender@example.com
EMAIL_APP_PASSWORD=your_app_password
ALLOWED_EMAILS=recipient@example.com
```

The web application sends only to addresses in `ALLOWED_EMAILS`. An email is reported successful only after SMTP's send operation completes.

## Tests

```powershell
python -m pytest -q
```

External calls are mocked in tests; automated tests do not send real email.

## Troubleshooting

- **Weather API unavailable:** check internet/DNS/firewall access to Open-Meteo.
- **Groq unavailable:** verify `GROQ_API_KEY` and model.
- **Email failed:** verify SMTP host/port, app password, TLS, and firewall.
- **City not found:** try a broader city name or include state/country.
- **Scheduler:** run only `python app.py` once. It restores existing schedules and avoids duplicate initialization within the process.
- **Existing terminal:** `python agent.py` remains usable and shares the same database.

The existing `wttr.in` BeautifulSoup scrape remains in `agent.py`. The application primarily uses Open-Meteo and displays a clear weather API error if unavailable; it does not fabricate values.
=======
# weather-agent
>>>>>>> cef2c382c1a7468007d1ee927ae7503f74010f4f
