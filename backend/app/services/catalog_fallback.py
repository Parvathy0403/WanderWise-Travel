"""Read-only catalog fallback used ONLY if MySQL credentials in backend/.env are not configured yet."""

import csv
import os
import sys

from config.settings import Config

if Config.ML_DIR not in sys.path:
    sys.path.insert(0, Config.ML_DIR)

from datasets.destinations_catalog import CATEGORIES, DESTINATIONS


def get_fallback_categories():
    return list(CATEGORIES)


def get_fallback_destinations():
    out = []
    for d in DESTINATIONS:
        copy = dict(d)
        copy.pop("attractions", None)
        copy.pop("terrain", None)
        copy["avg_rating"] = 0.0
        copy["review_count"] = 0
        out.append(copy)
    return out


def get_fallback_destination_details(id_or_slug):
    target = None
    for d in DESTINATIONS:
        if (str(id_or_slug).isdigit() and d["id"] == int(id_or_slug)) or d["slug"] == str(id_or_slug):
            target = d
            break
    if not target:
        return None

    dest = dict(target)
    raw_attrs = dest.pop("attractions", [])
    dest.pop("terrain", None)
    attractions = [
        {
            "id": target["id"] * 100 + i + 1,
            "destination_id": target["id"],
            "name": a[0],
            "category": a[1],
            "description": a[2],
            "estimated_hours": float(a[3]),
            "entry_fee": int(a[4]),
            "latitude": float(a[5]),
            "longitude": float(a[6]),
            "best_time_of_day": a[7],
            "sequence_order": a[8],
        }
        for i, a in enumerate(raw_attrs)
    ]

    hist_weather = []
    w_path = os.path.join(Config.ML_DIR, "datasets", "historical_weather_summary.csv")
    if os.path.exists(w_path):
        with open(w_path, "r", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if int(r["destination_id"]) == target["id"]:
                    hist_weather.append({
                        "destination_id": target["id"],
                        "month": int(r["month"]),
                        "avg_temp_c": float(r["avg_temp_c"]),
                        "min_temp_c": float(r["min_temp_c"]),
                        "max_temp_c": float(r["max_temp_c"]),
                        "avg_rainfall_mm": float(r["avg_rainfall_mm"]),
                        "humidity_pct": int(r["humidity_pct"]),
                        "sunny_days": int(r["sunny_days"]),
                        "suitability_label": r["suitability_label"],
                        "seasonal_notes": r["seasonal_notes"],
                    })

    others = []
    for o in DESTINATIONS:
        if o["id"] == target["id"]:
            continue
        dist = ((o["latitude"] - target["latitude"]) ** 2 + (o["longitude"] - target["longitude"]) ** 2) ** 0.5
        others.append({
            "id": o["id"], "slug": o["slug"], "name": o["name"], "state": o["state"],
            "region": o["region"], "category_name": o["category_name"],
            "avg_daily_budget": o["avg_daily_budget"], "latitude": o["latitude"],
            "longitude": o["longitude"], "image_url": o["image_url"], "distance_deg": dist,
        })
    others.sort(key=lambda x: x["distance_deg"])

    return {
        "destination": dest,
        "attractions": attractions,
        "historical_weather": hist_weather,
        "crowd_estimates": [],
        "reviews": [],
        "nearby_destinations": others[:4],
    }
