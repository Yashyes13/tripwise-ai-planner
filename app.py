"""Tripwise: travel planning, deterministic itinerary validation, and persistence."""

import json
import os
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from dotenv import load_dotenv

ROOT = Path(__file__).parent
load_dotenv(ROOT / ".env")
DB_PATH = Path(os.getenv("TRIPWISE_DB", ROOT / "tripwise.db"))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Tripwise", description="AI trip planning with deterministic itinerary checks", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


def connect_db() -> sqlite3.Connection:
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    return db


def init_db() -> None:
    with connect_db() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS trips (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            destination TEXT NOT NULL,
            start_date TEXT NOT NULL,
            days INTEGER NOT NULL,
            budget REAL NOT NULL,
            interests TEXT NOT NULL,
            itinerary TEXT NOT NULL,
            validation TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        # Upgrade databases made by earlier Tripwise versions.
        columns = {row["name"] for row in db.execute("PRAGMA table_info(trips)")}
        if "validation" not in columns:
            db.execute("ALTER TABLE trips ADD COLUMN validation TEXT NOT NULL DEFAULT '{}'")


class PlanRequest(BaseModel):
    destination: str = Field(min_length=2, max_length=100)
    start_date: date
    days: int = Field(ge=1, le=14)
    budget: float = Field(gt=0, le=1_000_000)
    interests: list[str] = Field(default_factory=list, max_length=8)
    avoid_rain: bool = False
    rain_threshold: int = Field(default=60, ge=0, le=100)


class DayPlanUpdate(BaseModel):
    day: int = Field(ge=1, le=14)
    plan: list[str] = Field(min_length=1, max_length=12)
    estimated_cost: float = Field(ge=0)


class ItineraryUpdate(BaseModel):
    summary: str = Field(min_length=2, max_length=1000)
    days: list[DayPlanUpdate] = Field(min_length=1, max_length=14)
    budget_notes: str = Field(default="", max_length=2000)


def get_weather(destination: str) -> dict[str, Any] | None:
    """Fetch best-effort forecast context from Open-Meteo; no API key required."""
    try:
        query = urllib.parse.urlencode({"name": destination, "count": 1, "language": "en", "format": "json"})
        with urllib.request.urlopen(f"https://geocoding-api.open-meteo.com/v1/search?{query}", timeout=8) as response:
            places = json.loads(response.read()).get("results", [])
        if not places:
            return None
        place = places[0]
        query = urllib.parse.urlencode({
            "latitude": place["latitude"], "longitude": place["longitude"],
            "daily": "temperature_2m_max,precipitation_probability_max",
            "timezone": "auto", "forecast_days": 16,
        })
        with urllib.request.urlopen(f"https://api.open-meteo.com/v1/forecast?{query}", timeout=8) as response:
            data = json.loads(response.read())
        daily = data.get("daily", {})
        return {
            "place": ", ".join(x for x in [place.get("name"), place.get("country")] if x),
            "dates": daily.get("time", [])[:16],
            "high_c": daily.get("temperature_2m_max", [])[:16],
            "rain_chance_percent": daily.get("precipitation_probability_max", [])[:16],
        }
    except (OSError, ValueError, KeyError, TypeError):
        return None


def starter_itinerary(req: PlanRequest) -> dict[str, Any]:
    interest_ideas = {
        "food": ["Find a popular local breakfast spot and try a regional dish.", "Explore a neighborhood known for local food and choose lunch there.", "Sample a local specialty or dessert in the evening."],
        "history": ["Visit a historic landmark or heritage district; check opening hours first.", "Explore a museum or cultural site connected to the area.", "Take a self-guided walk through an older part of the city."],
        "markets": ["Browse a local market and compare regional products.", "Explore a market area and try a nearby street-food option.", "Look for locally made crafts or souvenirs; agree on prices before buying."],
        "market": ["Browse a local market and compare regional products.", "Explore a market area and try a nearby street-food option.", "Look for locally made crafts or souvenirs; agree on prices before buying."],
        "nature": ["Spend the morning at a garden, lakefront, or other public green space.", "Choose a scenic outdoor area and check transport and weather first.", "Take a relaxed walk in a public park before dinner."],
        "parks": ["Spend the morning at a garden, lakefront, or other public green space.", "Choose a scenic outdoor area and check transport and weather first.", "Take a relaxed walk in a public park before dinner."],
        "trekking": ["Look for a nearby beginner-friendly trail and confirm access and conditions.", "Plan an outdoor activity only after checking weather, permits, and transport.", "Keep the evening light after an active day; choose a nearby meal."],
        "hiking": ["Look for a nearby beginner-friendly trail and confirm access and conditions.", "Plan an outdoor activity only after checking weather, permits, and transport.", "Keep the evening light after an active day; choose a nearby meal."],
        "art": ["Visit a gallery or cultural venue and check its schedule.", "Explore a public art area or local creative district.", "Find a performance or exhibition that matches your interests."],
        "culture": ["Visit a cultural landmark and learn about its local context.", "Explore a neighborhood known for its arts or traditions.", "Look for a local performance or cultural event."],
    }
    ideas = []
    for interest in req.interests:
        ideas.extend(interest_ideas.get(interest.strip().lower(), []))
    if not ideas:
        ideas = [
            "Explore a well-known public landmark and check opening hours.",
            "Choose a neighborhood activity based on local recommendations.",
            "Try a local restaurant and check transit options back to your stay.",
        ]
    # Deduplicate overlapping interests while preserving their supplied order.
    ideas = list(dict.fromkeys(ideas))
    if len(ideas) < 3:
        ideas.extend([
            "Take a relaxed walk through a central neighborhood.",
            "Leave time for a flexible activity or a rest break.",
            "Check local transit and current opening hours before heading out.",
        ])
        ideas = list(dict.fromkeys(ideas))

    daily_cost = round(req.budget / req.days, 2)
    days = []
    for number in range(1, req.days + 1):
        start = (number - 1) % len(ideas)
        activities = [ideas[(start + offset) % len(ideas)] for offset in range(3)]
        day_cost = round(req.budget - daily_cost * (req.days - 1), 2) if number == req.days else daily_cost
        days.append({
            "day": number,
            "plan": [f"Morning: {activities[0]}", f"Afternoon: {activities[1]}", f"Evening: {activities[2]}"],
            "estimated_cost": day_cost,
        })
    return {
        "summary": f"A {req.days}-day starter plan for {req.destination}, focused on {', '.join(req.interests) or 'local highlights'}.",
        "days": days,
        "budget_notes": f"Planning estimate: {req.budget:.2f} total, about {daily_cost:.2f} per day. These are placeholders; verify local prices.",
    }


def generate_itinerary(req: PlanRequest, weather: dict[str, Any] | None) -> tuple[dict[str, Any], str, str | None]:
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        return starter_itinerary(req), "starter-template", None

    prompt = (
        f"Create a realistic {req.days}-day itinerary for {req.destination}, starting {req.start_date}, "
        f"with total budget {req.budget}. Interests: {', '.join(req.interests) or 'local highlights, food, culture'}. "
        f"Weather forecast: {json.dumps(weather)}. Avoid outdoor activities on forecast days with rain chance "
        f"above {req.rain_threshold}% when avoid_rain is {req.avoid_rain}. Return valid JSON only with keys: "
        f"summary (string), days (array of exactly {req.days} objects with day (integer), plan (array of strings), "
        "estimated_cost (number)), and budget_notes (string). Estimated costs must sum to no more than "
        f"{req.budget}. Do not claim live prices or availability."
    )
    body = json.dumps({
        "system_instruction": {"parts": [{"text": "You are a careful travel planner. Follow user constraints. Return valid JSON only."}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }).encode()
    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    request = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=body,
        headers={"x-goog-api-key": key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            result = json.loads(response.read())
        text = result["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(text), "gemini", None
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        return starter_itinerary(req), "starter-template", f"Gemini HTTP {exc.code}: {detail[:500]}"
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        return starter_itinerary(req), "starter-template", f"Gemini unavailable or returned an unreadable response: {exc}"


def validate_itinerary(req: PlanRequest, itinerary: dict[str, Any], weather: dict[str, Any] | None) -> dict[str, Any]:
    """Check model output with ordinary Python rules before returning it."""
    issues: list[str] = []
    warnings: list[str] = []
    days = itinerary.get("days")
    if not isinstance(days, list):
        days = []
        issues.append("Itinerary is missing a valid days list.")
    day_numbers = [item.get("day") for item in days if isinstance(item, dict)]
    expected = list(range(1, req.days + 1))
    if day_numbers != expected:
        issues.append(f"Expected day numbers {expected}; received {day_numbers}.")
    if len(days) != req.days:
        issues.append(f"Expected {req.days} day plans; received {len(days)}.")

    costs = []
    for item in days:
        if not isinstance(item, dict):
            issues.append("A day entry is not a JSON object.")
            continue
        plan = item.get("plan")
        if not isinstance(plan, list) or not plan or not all(isinstance(activity, str) and activity.strip() for activity in plan):
            issues.append(f"Day {item.get('day', '?')} has no usable activity list.")
        cost = item.get("estimated_cost")
        if not isinstance(cost, (int, float)) or isinstance(cost, bool) or cost < 0:
            issues.append(f"Day {item.get('day', '?')} has an invalid estimated cost.")
        else:
            costs.append(float(cost))

    total = round(sum(costs), 2)
    if total > req.budget:
        issues.append(f"Estimated total {total:.2f} exceeds budget {req.budget:.2f}.")

    weather_checks = []
    if req.avoid_rain:
        if not weather or not weather.get("rain_chance_percent"):
            warnings.append("Rain avoidance could not be checked because forecast data was unavailable.")
        else:
            forecast_by_date = dict(zip(weather.get("dates", []), weather["rain_chance_percent"]))
            for number in range(1, req.days + 1):
                target_date = str(req.start_date + timedelta(days=number - 1))
                chance = forecast_by_date.get(target_date)
                if isinstance(chance, (int, float)) and chance > req.rain_threshold:
                    weather_checks.append({"day": number, "date": target_date, "rain_chance_percent": chance, "threshold": req.rain_threshold})
            for item in days:
                if not isinstance(item, dict) or not isinstance(item.get("day"), int):
                    continue
                number = item["day"]
                forecast = next((entry for entry in weather_checks if entry["day"] == number), None)
                if forecast:
                    activities = " ".join(item.get("plan", [])) if isinstance(item.get("plan"), list) else ""
                    if any(word in activities.lower() for word in ("hike", "trek", "outdoor", "beach", "park", "walk", "cycling")):
                        warnings.append(f"Day {number} has {forecast['rain_chance_percent']}% rain chance but includes an outdoor activity; consider an indoor alternative.")

    return {
        "valid": not issues,
        "issues": issues,
        "warnings": warnings,
        "checks": {
            "expected_days": req.days,
            "received_days": len(days),
            "budget": req.budget,
            "estimated_total": total,
            "within_budget": total <= req.budget,
            "rain_avoidance_requested": req.avoid_rain,
            "rainy_days_checked": weather_checks,
        },
    }


def trip_from_row(row: sqlite3.Row) -> dict[str, Any]:
    trip = dict(row)
    trip["interests"] = json.loads(trip["interests"])
    trip["itinerary"] = json.loads(trip["itinerary"])
    trip["validation"] = json.loads(trip.get("validation") or "{}")
    return trip


@app.get("/")
def home():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/health")
def health():
    return {"status": "ok", "llm_configured": bool(os.getenv("GEMINI_API_KEY")), "provider": "gemini" if os.getenv("GEMINI_API_KEY") else "starter-template", "model": os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")}


@app.post("/api/plan")
def create_plan(req: PlanRequest):
    weather = get_weather(req.destination)
    itinerary, provider, provider_notice = generate_itinerary(req, weather)
    validation = validate_itinerary(req, itinerary, weather)
    with connect_db() as db:
        cur = db.execute(
            "INSERT INTO trips(destination,start_date,days,budget,interests,itinerary,validation) VALUES(?,?,?,?,?,?,?)",
            (req.destination, str(req.start_date), req.days, req.budget, json.dumps(req.interests), json.dumps(itinerary), json.dumps(validation)),
        )
        trip_id = cur.lastrowid
    return {"id": trip_id, "itinerary": itinerary, "weather": weather, "provider": provider, "provider_notice": provider_notice, "validation": validation}


@app.get("/api/trips")
def list_trips():
    with connect_db() as db:
        rows = db.execute("SELECT id,destination,start_date,days,budget,interests,validation,created_at FROM trips ORDER BY id DESC").fetchall()
    return [{**dict(row), "interests": json.loads(row["interests"]), "validation": json.loads(row["validation"] or "{}")} for row in rows]


@app.get("/api/trips/{trip_id}")
def get_trip(trip_id: int):
    with connect_db() as db:
        row = db.execute("SELECT * FROM trips WHERE id=?", (trip_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Trip not found")
    return trip_from_row(row)


@app.put("/api/trips/{trip_id}/itinerary")
def update_trip_itinerary(trip_id: int, update: ItineraryUpdate):
    with connect_db() as db:
        row = db.execute("SELECT * FROM trips WHERE id=?", (trip_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Trip not found")
        req = PlanRequest(
            destination=row["destination"], start_date=date.fromisoformat(row["start_date"]),
            days=row["days"], budget=row["budget"], interests=json.loads(row["interests"]),
        )
        itinerary = update.model_dump()
        validation = validate_itinerary(req, itinerary, weather=None)
        db.execute("UPDATE trips SET itinerary=?,validation=? WHERE id=?", (json.dumps(itinerary), json.dumps(validation), trip_id))
    return {"id": trip_id, "itinerary": itinerary, "validation": validation}


@app.delete("/api/trips/{trip_id}", status_code=204)
def delete_trip(trip_id: int):
    with connect_db() as db:
        cur = db.execute("DELETE FROM trips WHERE id=?", (trip_id,))
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="Trip not found")
