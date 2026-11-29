"""WanderWise AI Travel Assistant backed by destination database, ML models, and optional LLM API."""

import re
import requests

from config.settings import Config
from app.services.ml_service import MLRegistry

MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "september": 9, "oct": 10, "october": 10,
    "nov": 11, "november": 11, "dec": 12, "december": 12,
}


def _find_mentioned_destinations(msg: str, destinations: list[dict]) -> list[dict]:
    low = msg.lower()
    matches = []
    for d in destinations:
        if d["slug"].replace("-", " ") in low or d["name"].lower().split("(")[0].strip().lower() in low or d["state"].lower() in low:
            matches.append(d)
    return matches


def _find_mentioned_month(msg: str) -> int | None:
    tokens = re.findall(r"[a-z]+", msg.lower())
    for t in tokens:
        if t in MONTH_MAP:
            return MONTH_MAP[t]
    return None


def _call_llm_if_configured(user_message: str, grounded_context: str) -> str | None:
    if Config.GEMINI_API_KEY:
        try:
            prompt = (
                "You are WanderWise Travel Assistant, a helpful, concise Indian travel advisor. "
                "Answer ONLY using the grounded destination/ML facts below and general Indian travel knowledge. "
                "Never claim live hotel prices, live crowd counts, or guaranteed weather forecasts.\n\n"
                f"Grounded Data:\n{grounded_context}\n\nUser question: {user_message}"
            )
            resp = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={Config.GEMINI_API_KEY}",
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=10,
            )
            resp.raise_for_status()
            return resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
        except Exception:
            return None
    if Config.OPENAI_API_KEY:
        try:
            resp = requests.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {Config.OPENAI_API_KEY}"},
                json={
                    "model": "gpt-4o-mini",
                    "messages": [
                        {"role": "system", "content": "You are WanderWise Travel Assistant for Indian travel. Be concise and stick strictly to grounded data."},
                        {"role": "user", "content": f"Context:\n{grounded_context}\n\nQuestion: {user_message}"},
                    ],
                },
                timeout=10,
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"].strip()
        except Exception:
            return None
    return None


def answer_travel_query(user_message: str, destinations: list[dict], context_dest_id: int | None = None) -> dict:
    ml = MLRegistry.get()
    msg = (user_message or "").strip()
    low = msg.lower()

    mentioned = _find_mentioned_destinations(msg, destinations)
    if not mentioned and context_dest_id:
        mentioned = [d for d in destinations if d["id"] == int(context_dest_id)]

    month = _find_mentioned_month(msg) or 11

    # Build grounded context snippets from DB & ML models
    grounded_facts = []
    suggested_links = []

    if len(mentioned) >= 2 or "compare" in low:
        pair = mentioned[:2] if len(mentioned) >= 2 else destinations[:2]
        lines = []
        for d in pair:
            ss = ml.seasonsmart.predict(d["id"], month)
            bg = ml.budget.predict(d["id"], travellers=2, duration_days=d["avg_duration_days"], travel_month=month)
            lines.append(
                f"• **{d['name']} ({d['state']})**: {d['category_name']} | Est. {d['avg_duration_days']}-day trip for 2: ₹{bg['estimated_total']:,} | "
                f"Month {ss['month_name']} SeasonSmart: **{ss['predicted_suitability']}** ({ss['avg_temp_c']}°C, {ss['avg_rainfall_mm']} mm rain)."
            )
            suggested_links.append({"label": f"Explore {d['name']}", "path": f"/destinations/{d['id']}"})
        grounded_facts.extend(lines)
        fallback = "Here is a grounded comparison from WanderWise's database and ML models:\n\n" + "\n".join(lines) + "\n\nYou can run a full 3-destination comparison on the Compare page."

    elif any(k in low for k in ("budget", "cost", "expense", "price", "cheap", "how much")):
        target = mentioned[0] if mentioned else destinations[0]
        bg = ml.budget.predict(target["id"], travellers=2, duration_days=target["avg_duration_days"], travel_month=month)
        fallback = (
            f"For **{target['name']} ({target['state']})**, our Random Forest Budget Predictor estimates a **{target['avg_duration_days']}-day Standard trip for 2 travellers** at approximately **₹{bg['estimated_total']:,}** "
            f"(~₹{bg['cost_per_traveller']:,} per person, ~₹{bg['daily_cost']:,}/day).\n\n"
            f"• Budget tier: ₹{bg['tier_comparison']['Budget']['estimated_total']:,}\n"
            f"• Standard tier: ₹{bg['tier_comparison']['Standard']['estimated_total']:,}\n"
            f"• Luxury tier: ₹{bg['tier_comparison']['Luxury']['estimated_total']:,}\n\n"
            "*Note: These are modelled benchmark estimates, not live booking quotes.*"
        )
        grounded_facts.append(fallback)
        suggested_links.append({"label": "Open Budget Planner", "path": "/budget"})

    elif any(k in low for k in ("season", "weather", "when", "month", "rain", "monsoon", "best time", "crowd")):
        target = mentioned[0] if mentioned else destinations[0]
        ss = ml.seasonsmart.predict(target["id"], month)
        cr = ml.crowd.estimate(target["id"], month)
        alt = ", ".join(m["month_name"] for m in ss["alternative_months"][:3]) or "check calendar"
        fallback = (
            f"**SeasonSmart ({target['name']} in {ss['month_name']})**: **{ss['predicted_suitability']}** "
            f"(Avg {ss['avg_temp_c']}°C, Rainfall ~{ss['avg_rainfall_mm']} mm, Humidity {ss['humidity_pct']}%).\n"
            f"{ss['explanation']}\n\n"
            f"• **Estimated Crowd**: {cr['crowd_level']} (historical seasonal estimate, not live count)\n"
            f"• **Top Alternative Months**: {alt}"
        )
        grounded_facts.append(fallback)
        suggested_links.append({"label": "Open SeasonSmart", "path": "/seasonsmart"})

    elif mentioned:
        d = mentioned[0]
        ss = ml.seasonsmart.predict(d["id"], month)
        fallback = (
            f"**{d['name']} ({d['state']}, {d['region']})** — *{d['tagline']}*\n\n"
            f"{d['description']}\n\n"
            f"• **Highlights**: {d['highlights']}\n"
            f"• **Typical Daily Budget**: ~₹{d['avg_daily_budget']:,}/day • **Ideal Stay**: {d['avg_duration_days']} days\n"
            f"• **Nearest Access**: {d['nearest_airport']} | {d['nearest_railway']}\n"
            f"• **{ss['month_name']} Suitability**: {ss['predicted_suitability']} ({ss['avg_temp_c']}°C)"
        )
        grounded_facts.append(fallback)
        suggested_links.append({"label": f"View {d['name']}", "path": f"/destinations/{d['id']}"})

    else:
        # Use TF-IDF Recommender directly on the user's message!
        recs = ml.recommender.recommend(interests=[msg], travel_month=month, limit=3)
        lines = []
        for r in recs:
            d = r["destination"]
            lines.append(
                f"• **{d['name']} ({d['state']})** — {r['match_score']}% match • ~₹{r['estimated_budget']:,} for {r['recommended_duration']} days • {r['seasonal_suitability']} in month {month}"
            )
            suggested_links.append({"label": d["name"], "path": f"/destinations/{d['id']}"})
        fallback = (
            "Based on your query, WanderWise's AI Recommender highlights these Indian destinations:\n\n"
            + "\n".join(lines)
            + "\n\nAsk me about any specific destination, best visiting month, budget estimate, or itinerary!"
        )
        grounded_facts.extend(lines)

    llm_reply = _call_llm_if_configured(msg, "\n".join(grounded_facts))
    return {
        "reply": llm_reply or fallback,
        "mode": "ai-api" if llm_reply else "wanderwise-grounded-assistant",
        "suggested_links": suggested_links[:3],
    }
