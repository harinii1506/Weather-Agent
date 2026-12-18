# AI Weather Intelligence & Email Automation Agent

A Windows-first terminal application that gathers live weather and air-quality data from Open-Meteo, creates evidence-bound travel guidance with Groq, and sends responsive multipart email through Gmail SMTP. It is not a web application. Scheduled jobs are local: the computer and agent process must be running at send time.

## Features

- Place-name geocoding with result confirmation, or exact manually supplied coordinates with a timezone resolved from timezonefinder.
- Current, daily, and rolling next-12-hour forecasts in the location timezone; Open-Meteo Air Quality current/hourly observations.
- Deterministic activity-window screening plus validated Groq JSON interpretation.
- Structured HTML and plain-text briefing; dynamic data is HTML-escaped.
- Gmail STARTTLS, hidden App Password entry, Windows Credential Manager via keyring, SMTP acceptance reporting, and delivery history.
- Persistent one-time and daily schedules using APScheduler 3.x's SQLAlchemy SQLite job store.
- Rich CLI with manual integration checks and compact weather preview.

## Architecture

`weather_email_agent/src/cli.py` owns interactive workflows. `services/location_service.py`, `weather_service.py`, and `air_quality_service.py` independently integrate Open-Meteo. `recommendation_service.py` produces deterministic screening; `ai_service.py` validates Groq JSON with Pydantic; `report_service.py` renders the email templates; `email_service.py` delivers via Gmail. `scheduler/job_manager.py` persists stable importable jobs; job metadata, configuration, locations, errors, and delivery history are held in `data/weather_agent.sqlite3` by `database/db_manager.py`. Secrets are not in SQLite or job arguments.

## Windows installation

Open PowerShell in this project directory:

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Python 3.10 or newer is supported. If PowerShell blocks activation, use the interpreter directly: `& .\.venv\Scripts\python.exe -m pip install -r requirements.txt`.

## Groq setup

Create an API key in your Groq account. Put it in `.env` as `GROQ_API_KEY=...`; never commit `.env`. The default model is `openai/gpt-oss-120b`, configurable as `GROQ_MODEL`. The agent cannot reliably pre-enumerate model access without an API operation; menu option 9 tests the configured key/model against the account. Change the model in `.env` or Settings without editing source code.

## Gmail setup

Enable Google 2-Step Verification and create a Gmail App Password in your Google account security settings. A normal Gmail password is not supported. Choose **Configure Location and Email**; the App Password is entered using hidden terminal input and retained in Windows Credential Manager through keyring. It is never stored in SQLite, job data, report content, or logs. SMTP uses `smtp.gmail.com:587`, STARTTLS, and a bounded timeout.

## Open-Meteo services

- Geocoding: `https://geocoding-api.open-meteo.com/v1/search`
- Forecast: `https://api.open-meteo.com/v1/forecast`
- Air quality: `https://air-quality-api.open-meteo.com/v1/air-quality`

No weather API key is required. Forecast values use °C, km/h, mm, hPa, km visibility, decimal coordinates, and location-local times. Open-Meteo visibility meters are converted to kilometers in reports. Surface pressure is labeled surface pressure. AQI or pollutant fields not returned by the source are shown as unavailable, never inferred from weather.

## Start the CLI

```powershell
& .\.venv\Scripts\python.exe run.py
```

Menu 1 configures a location, sender/recipient, and credential. Menu 2 sends immediately after an explicit `SEND` confirmation. Menu 3 schedules one delivery; menu 4 schedules recurring daily delivery in the location's IANA timezone. Menus 5 and 6 list/cancel jobs; menu 7 shows delivery history. Menu 8 checks both Open-Meteo endpoints, menu 9 checks Groq, and menu 10 authenticates Gmail SMTP without sending a message. Menu 11 shows terminal weather. Menu 12 manages Groq environment configuration.

Scheduled reports are generated from fresh weather and air-quality requests at execution time. The Windows computer must be awake, connected to the internet, and running the agent at the scheduled time. APScheduler restart recovery/misfire handling is provided; a one-time job missed by more than 30 minutes is not replayed. Daily jobs coalesce missed occurrences rather than sending a backlog. The local process must stay running; there is no cloud scheduler.

## Email briefing

Every email has a location/timestamp header, current conditions, today, 12 local forecast hours, travel guidance, dynamically relevant precautions, and source attribution. Both HTML and plain-text alternatives are sent. Groq interprets supplied readings only; numeric tables are produced by the application. Candidate best-time windows are computed within the retrieved forecast horizon and labeled automated screening, not official safety advice.

## Database

SQLite tables include `app_config`, `locations`, `email_config`, `scheduled_jobs`, `delivery_history`, and `error_records`. APScheduler maintains its own `apscheduler_jobs` table in the same SQLite database. Gmail credentials and Groq keys are excluded. Existing local database files are runtime data and ignored by Git.

## Tests and checks

```powershell
& .\.venv\Scripts\python.exe -m pytest -q
& .\.venv\Scripts\python.exe -m compileall -q weather_email_agent run.py
& .\.venv\Scripts\python.exe run.py --check
```

Automated tests mock external APIs, Groq, and SMTP. They do not send email or consume Groq credits. For manual checks use menu options 8–10; these require actual network access and (for Groq/Gmail) configured credentials.

## Security and limitations

- `.env` is ignored by Git; restrict local file access and do not paste keys into logs/issues.
- Gmail App Password support depends on a working OS keyring backend; credential storage failure is surfaced rather than silently downgraded.
- Groq model availability is account-dependent and is validated by the live connection test.
- Weather and AQI coverage/forecast quality depend on Open-Meteo source data. Missing values remain unavailable.
- Activity thresholds are configurable in `recommendation_service.py`; screening is informational, not an official safety assessment. It is not a substitute for local alerts, road conditions, or professional health advice.
- Daily schedules use location timezone rules. Ambiguous daylight-saving fall-back times follow the timezone library behavior; nonexistent one-time local times are rejected.