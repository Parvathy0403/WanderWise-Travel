"""AI Travel Assistant Chatbot & Personalized User Dashboard Endpoints."""

from datetime import datetime
from flask import Blueprint, g, jsonify, request
import pymysql

from app.db import db_cursor, parse_json_fields
from app.middleware.auth import auth_required
from app.services.catalog_fallback import get_fallback_destinations
from app.services.chatbot_service import answer_travel_query
from app.services.ml_service import MLRegistry

assistant_bp = Blueprint("assistant", __name__, url_prefix="/api")


@assistant_bp.post("/assistant/chat")
def chat_assistant():
    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()
    dest_id = data.get("destination_id")
    if not message:
        return jsonify({"error": "Please enter a travel question."}), 400

    try:
        with db_cursor() as cur:
            cur.execute("SELECT * FROM destinations")
            dests = [parse_json_fields(r, ["activities", "best_months", "peak_months", "avoid_months"]) for r in cur.fetchall()]
    except pymysql.err.MySQLError:
        dests = get_fallback_destinations()

    reply = answer_travel_query(message, dests, dest_id)
    return jsonify(reply), 200


@assistant_bp.get("/dashboard")
@auth_required
def user_dashboard():
    with db_cursor() as cur:
        cur.execute("SELECT id, name, email, preferred_language FROM users WHERE id = %s", (g.current_user_id,))
        user = cur.fetchone()
        cur.execute("SELECT * FROM user_preferences WHERE user_id = %s", (g.current_user_id,))
        prefs = cur.fetchone()
        if prefs:
            parse_json_fields(prefs, ["interests", "preferred_categories", "preferred_regions"])

        cur.execute(
            """
            SELECT t.*, d.name AS destination_name, d.state, d.image_url
            FROM trips t JOIN destinations d ON d.id = t.destination_id
            WHERE t.user_id = %s
            ORDER BY COALESCE(t.start_date, '2099-12-31') ASC, t.created_at DESC
            """,
            (g.current_user_id,),
        )
        trips = cur.fetchall()

        cur.execute("SELECT COUNT(*) AS cnt FROM wishlist WHERE user_id = %s", (g.current_user_id,))
        wishlist_count = cur.fetchone()["cnt"]

        cur.execute(
            """
            SELECT e.*, t.title AS trip_title
            FROM expenses e JOIN trips t ON t.id = e.trip_id
            WHERE e.user_id = %s
            ORDER BY e.expense_date DESC, e.id DESC LIMIT 6
            """,
            (g.current_user_id,),
        )
        recent_expenses = cur.fetchall()
        for e in recent_expenses:
            e["amount"] = float(e["amount"])

        cur.execute("SELECT COALESCE(SUM(amount), 0) AS total FROM expenses WHERE user_id = %s", (g.current_user_id,))
        total_actual_spent = float(cur.fetchone()["total"])

    ml = MLRegistry.get()
    interests = (prefs or {}).get("interests") or ["Nature", "Heritage"]
    regions = (prefs or {}).get("preferred_regions") or []
    recs = ml.recommender.recommend(
        interests=interests,
        preferred_region=regions[0] if regions else "Any",
        min_budget=int((prefs or {}).get("min_budget") or 5000),
        max_budget=int((prefs or {}).get("max_budget") or 45000),
        duration_days=int((prefs or {}).get("preferred_duration") or 5),
        travel_month=datetime.now().month,
        limit=3,
    )

    upcoming_trips = [t for t in trips if t["status"] in ("Planned", "Upcoming", "Ongoing")]
    est_total_budget = sum(int(t["estimated_budget"] or 0) for t in trips)

    return jsonify({
        "user": user,
        "stats": {
            "total_trips": len(trips),
            "upcoming_count": len(upcoming_trips),
            "wishlist_count": wishlist_count,
            "estimated_total_budget": est_total_budget,
            "total_actual_spent": total_actual_spent,
        },
        "upcoming_trips": upcoming_trips[:4],
        "recent_expenses": recent_expenses,
        "recommended_for_you": recs,
    }), 200
