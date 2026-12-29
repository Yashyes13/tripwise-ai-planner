from datetime import date

from app import PlanRequest, starter_itinerary, validate_itinerary


def request(**overrides):
    values = {
        "destination": "Guwahati",
        "start_date": date(2027, 1, 5),
        "days": 2,
        "budget": 5000,
        "interests": ["food", "history", "markets"],
    }
    values.update(overrides)
    return PlanRequest(**values)


def valid_plan():
    return {
        "summary": "Two days in Guwahati",
        "days": [
            {"day": 1, "plan": ["Visit a museum", "Try local food"], "estimated_cost": 2400},
            {"day": 2, "plan": ["Explore a market", "Walk by the river"], "estimated_cost": 2500},
        ],
        "budget_notes": "Estimates only",
    }


def test_valid_plan_passes_day_and_budget_checks():
    result = validate_itinerary(request(), valid_plan(), weather=None)

    assert result["valid"] is True
    assert result["issues"] == []
    assert result["checks"]["estimated_total"] == 4900
    assert result["checks"]["within_budget"] is True


def test_wrong_number_of_days_is_flagged():
    plan = valid_plan()
    plan["days"] = plan["days"][:1]

    result = validate_itinerary(request(), plan, weather=None)

    assert result["valid"] is False
    assert any("Expected 2 day plans" in issue for issue in result["issues"])


def test_over_budget_plan_is_flagged():
    plan = valid_plan()
    plan["days"][0]["estimated_cost"] = 3000
    plan["days"][1]["estimated_cost"] = 2500

    result = validate_itinerary(request(), plan, weather=None)

    assert result["valid"] is False
    assert result["checks"]["within_budget"] is False
    assert any("exceeds budget" in issue for issue in result["issues"])


def test_rainy_day_outdoor_activity_is_warned():
    req = request(avoid_rain=True, rain_threshold=60)
    plan = valid_plan()
    plan["days"][0]["plan"] = ["Take an outdoor hike", "Visit a museum"]
    weather = {"dates": ["2027-01-05", "2027-01-06"], "rain_chance_percent": [85, 10]}

    result = validate_itinerary(req, plan, weather)

    assert result["valid"] is True
    assert any("Day 1" in warning and "outdoor activity" in warning for warning in result["warnings"])


def test_starter_plan_uses_interests_and_respects_budget():
    req = request(days=3, budget=7000)

    plan = starter_itinerary(req)

    assert len(plan["days"]) == 3
    assert any("regional dish" in activity for activity in plan["days"][0]["plan"])
    assert round(sum(day["estimated_cost"] for day in plan["days"]), 2) == 7000
