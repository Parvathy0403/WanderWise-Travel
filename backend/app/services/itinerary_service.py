"""Geographical-sequence day-wise itinerary generator with optional LLM enrichment."""

import math
import requests

from config.settings import Config


def _haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _order_attractions_geographically(attractions: list[dict], dest_lat: float, dest_lon: float) -> list[dict]:
    if not attractions:
        return []
    remaining = [dict(a) for a in attractions]
    ordered = []
    cur_lat, cur_lon = float(dest_lat), float(dest_lon)
    while remaining:
        remaining.sort(key=lambda a: _haversine_km(cur_lat, cur_lon, float(a["latitude"]), float(a["longitude"])))
        nxt = remaining.pop(0)
        ordered.append(nxt)
        cur_lat, cur_lon = float(nxt["latitude"]), float(nxt["longitude"])
    return ordered


def _polish_with_gemini(destination_name: str, days: list[dict], interests: list[str]) -> list[dict] | None:
    if not Config.GEMINI_API_KEY:
        return None
    try:
        summary_lines = []
        for d in days:
            acts = ", ".join(f"{a['time_slot']}: {a['title']}" for a in d["activities"])
            summary_lines.append(f"Day {d['day_number']}: {acts}")
        prompt = (
            f"Enhance these short travel activity descriptions for {destination_name}, India "
            f"(traveller interests: {', '.join(interests) or 'general sightseeing'}). "
            f"Keep the exact same attractions and schedule; return one crisp 1-sentence tip per activity "
            f"separated by '||' in order.\n" + "\n".join(summary_lines)
        )
        resp = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={Config.GEMINI_API_KEY}",
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=10,
        )
        resp.raise_for_status()
        text = resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
        tips = [t.strip() for t in text.split("||") if t.strip()]
        idx = 0
        for d in days:
            for a in d["activities"]:
                if idx < len(tips):
                    a["description"] = tips[idx][:480]
                    idx += 1
        return days
    except Exception:
        return None


def generate_daywise_itinerary(
    destination: dict,
    attractions: list[dict],
    num_days: int = 4,
    travellers: int = 2,
    activity_level: str = "Balanced",
    daily_budget: int = 3000,
    interests: list[str] | None = None,
) -> dict:
    interests = interests or []
    num_days = max(1, min(10, int(num_days)))
    travellers = max(1, int(travellers))
    daily_budget = max(800, int(daily_budget))

    ordered_attrs = _order_attractions_geographically(attractions, destination["latitude"], destination["longitude"])
    slots_per_day = {"Relaxed": ["Morning", "Evening"], "Balanced": ["Morning", "Afternoon", "Evening"], "Active": ["Morning", "Afternoon", "Evening"]}.get(activity_level, ["Morning", "Afternoon", "Evening"])

    # Cultural / culinary / scenic local filler templates anchored to the destination's real coordinates
    local_activities = destination.get("activities") or ["Local Heritage Walk", "Regional Cuisine Tasting", "Sunset Panorama"]
    fillers = [
        ("Local Market & Craft Stroll", f"Explore artisan lanes and pick up regional souvenirs in {destination['name']}.", destination["name"], 2.0, round(daily_budget * 0.15)),
        ("Regional Culinary Tasting", f"Savour authentic {destination['state']} flavours at a recommended local eatery.", destination["name"], 1.5, round(daily_budget * 0.22)),
        ("Golden Hour Scenic Relaxation", f"Unwind at a calm local viewpoint and soak in the evening atmosphere of {destination['name']}.", destination["name"], 2.0, round(daily_budget * 0.10)),
        (f"{local_activities[0]} Experience", f"Enjoy a curated {local_activities[0].lower()} session tailored to your pace.", destination["name"], 2.5, round(daily_budget * 0.28)),
    ]

    attr_idx = 0
    filler_idx = 0
    days = []

    for day_num in range(1, num_days + 1):
        day_acts = []
        for s_idx, slot in enumerate(slots_per_day):
            if day_num == 1 and s_idx == 0 and num_days >= 2:
                day_acts.append({
                    "day_number": day_num,
                    "time_slot": slot,
                    "attraction_id": None,
                    "title": f"Arrival & Check-in at {destination['name']}",
                    "description": f"Arrive via {destination['nearest_railway']}, settle into your stay, and orient yourself along town avenues.",
                    "location_name": destination["name"],
                    "latitude": float(destination["latitude"]),
                    "longitude": float(destination["longitude"]),
                    "duration_hours": 2.0,
                    "estimated_cost": round(daily_budget * 0.25),
                    "sort_order": s_idx + 1,
                })
                continue

            if attr_idx < len(ordered_attrs):
                a = ordered_attrs[attr_idx]
                attr_idx += 1
                entry = int(a.get("entry_fee") or 0) * travellers
                local_transit = round(daily_budget * 0.14)
                day_acts.append({
                    "day_number": day_num,
                    "time_slot": slot,
                    "attraction_id": a["id"],
                    "title": a["name"],
                    "description": a["description"],
                    "location_name": a["name"],
                    "latitude": float(a["latitude"]),
                    "longitude": float(a["longitude"]),
                    "duration_hours": float(a.get("estimated_hours") or 2.5),
                    "estimated_cost": entry + local_transit,
                    "sort_order": s_idx + 1,
                })
            else:
                f_title, f_desc, f_loc, f_hrs, f_cost = fillers[filler_idx % len(fillers)]
                filler_idx += 1
                day_acts.append({
                    "day_number": day_num,
                    "time_slot": slot,
                    "attraction_id": None,
                    "title": f_title,
                    "description": f_desc,
                    "location_name": f_loc,
                    "latitude": float(destination["latitude"]),
                    "longitude": float(destination["longitude"]),
                    "duration_hours": f_hrs,
                    "estimated_cost": f_cost,
                    "sort_order": s_idx + 1,
                })

        days.append({
            "day_number": day_num,
            "day_estimated_cost": sum(x["estimated_cost"] for x in day_acts),
            "activities": day_acts,
        })

    source_mode = "geographical-rule-based"
    polished = _polish_with_gemini(destination["name"], days, interests)
    if polished:
        days = polished
        source_mode = "gemini-enhanced"

    return {
        "destination_id": destination["id"],
        "destination_name": destination["name"],
        "state": destination["state"],
        "num_days": num_days,
        "travellers": travellers,
        "activity_level": activity_level,
        "daily_budget": daily_budget,
        "interests": interests,
        "source_mode": source_mode,
        "days": days,
        "total_estimated_activity_cost": sum(d["day_estimated_cost"] for d in days),
    }
