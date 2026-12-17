# AI Weather Agent

A compact, beginner-friendly Python AI weather agent for Windows using **Groq API**, **Open-Meteo**, **BeautifulSoup4** (`wttr.in`), **APScheduler**, **SQLite**, **SMTP/IMAP** with TLS, and **python-dotenv**.

## 1. Setup Commands (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

## 2. Groq API Key

1. Sign in at [console.groq.com/keys](https://console.groq.com/keys) and create an API key.
2. Put it in `.env` as `GROQ_API_KEY=...`.
3. Default model is `openai/gpt-oss-20b` (currently supported on Groq's Production/Free tier). You can change `GROQ_MODEL` in `.env` if needed.

## 3. Gmail App Password

1. Enable **2-Step Verification** on your Google Account.
2. Go to **Google Account -> Security -> App passwords** and generate a 16-character password for Mail.
3. Put your Gmail address in `EMAIL_ADDRESS`, the 16-character password in `EMAIL_APP_PASSWORD`, and your authorized address(es) in `ALLOWED_EMAILS`.

## 4. `.env` Configuration

Edit `.env` (never commit `.env` to Git):
- `GROQ_API_KEY` / `GROQ_MODEL`
- `DEFAULT_CITY` or `DEFAULT_LAT` & `DEFAULT_LON` (optional; you can also set location in the menu)
- `SMTP_HOST`, `SMTP_PORT` (`587` STARTTLS), `IMAP_HOST`, `IMAP_PORT` (`993` SSL)
- `EMAIL_ADDRESS`, `EMAIL_APP_PASSWORD`, `ALLOWED_EMAILS`

## 5. How to Run & Test

```powershell
.\.venv\Scripts\Activate.ps1
python agent.py
```

Menu options:
1. `instruction` — Ask in natural language (e.g. `"What's tomorrow's weather in Pune?"`, `"Email me today's weather"`, `"Schedule daily weather at 07:30"`).
2. `weather now` — Show today's or tomorrow's weather + practical advice.
3. `set coordinates` — Save a city name or `lat,lon`.
4. `view schedules` — List active one-time and daily schedules (`Asia/Kolkata`).
5. `cancel schedule` — Cancel a schedule by ID.
6. `test connections` — Verify Open-Meteo, `wttr.in` BeautifulSoup4 scrape, Groq API, SMTP, and IMAP.
7. `start email agent` — Poll IMAP for authorized instructions and reply via SMTP (`Ctrl+C` to stop).
8. `exit` — Quit cleanly.

## 6. Limitations

- **App must be running for schedules:** APScheduler runs inside `agent.py`. Schedules are persisted in SQLite and restored on restart, but missed one-time schedules whose time already passed while stopped are marked inactive instead of firing late.
- **No external keys tested in CI:** Groq, SMTP, and IMAP require your `.env` credentials to test live.
- **Public API/scrape rate limits:** Open-Meteo and `wttr.in` are public services; avoid excessive polling.
- **Email polling delay:** The email agent checks `INBOX` every `EMAIL_POLL_SECONDS` (default `30` seconds).
