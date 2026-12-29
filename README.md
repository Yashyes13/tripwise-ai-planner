# Tripwise: AI itinerary planner and validator

Tripwise creates a travel itinerary from a destination, dates, budget, and interests. It then runs deterministic Python checks over the model output before saving it. When Gemini is unavailable, the API returns a labeled starter itinerary and records the provider issue so the workflow stays usable.

## What this project demonstrates

- Python backend with FastAPI and Pydantic request validation.
- Gemini `generateContent` REST API integration using a server-side API key.
- Open-Meteo geocoding and weather forecast integration.
- SQLite persistence with parameterized SQL and an automatic database schema upgrade.
- Deterministic checks for exact trip length, sequential day numbers, nonempty activity lists, valid estimated costs, and total budget.
- Optional rain-aware planning and a backend check that compares outdoor activities with forecast dates.
- Graceful fallback when Gemini is overloaded, times out, or returns an unusable response.
- Interactive API reference at `/docs`.

## Requirements

- Python 3.10 or newer.
- A Gemini API key is optional. Without one, the app uses the starter itinerary generator.
- Gemini usage is subject to the current limits and billing terms shown in Google AI Studio.

## Run on Windows PowerShell

```powershell
cd "C:\path\to\tripwise"
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
uvicorn app:app --reload
```

Open `.env` in VS Code and add your key on the `GEMINI_API_KEY` line. This local file is ignored by Git. Keep it private and never commit it. Restart the server after changing `.env`.

To choose a different model available to your Google AI Studio project, edit the `GEMINI_MODEL` line in `.env`:

```text
GEMINI_MODEL=gemini-3.5-flash-lite
```

Never commit or share the API key. `.env` is ignored by Git, and this app reads the environment variable directly.

Open `http://127.0.0.1:8000` for the UI and `http://127.0.0.1:8000/docs` for interactive API docs.

## Run the backend tests

Install the project dependencies (including pytest), then run the suite:

```powershell
pip install -r requirements.txt
python -m pytest -q
```

The tests cover itinerary day counts, estimated budget totals, rain warnings, and interest-aware starter plans. They do not call Gemini or Open-Meteo, so they run without API keys and do not use API quota.

## REST API

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Reports server status and whether Gemini is configured. |
| `POST` | `/api/plan` | Generates a plan, validates it, and saves it. |
| `GET` | `/api/trips` | Lists saved trips and validation summaries. |
| `GET` | `/api/trips/{id}` | Reads a saved trip, itinerary, and validation report. |
| `DELETE` | `/api/trips/{id}` | Deletes a saved trip. |

Example `POST /api/plan` body:

```json
{
  "destination": "Hyderabad",
  "start_date": "2027-01-18",
  "days": 3,
  "budget": 12000,
  "interests": ["food", "history", "markets"],
  "avoid_rain": true,
  "rain_threshold": 60
}
```

The response includes the itinerary, weather context, provider name, any provider notice, and a validation object. Validation is rule-based Python code; it does not rely on the model to judge its own work.

## Architecture

Browser → FastAPI request validation → Open-Meteo context → Gemini or starter planner → deterministic itinerary validator → SQLite persistence → JSON response.

## Limitations and next steps

- Open-Meteo only provides forecast data for its forecast window; dates outside that window are not treated as verified.
- Budget checks validate the model's own estimated totals, not real-time prices.
- The app does not book travel and has no user authentication yet.
- A production version should add automated tests, structured logs with secrets redacted, authentication, and an explicit review/edit flow before users rely on itineraries.

Only describe project work you personally understand and can explain.
