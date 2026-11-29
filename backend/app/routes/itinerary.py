"""AI Itinerary Planner Generation & CRUD Endpoints."""

import json
from flask import Blueprint, g, jsonify, request
import pymysql

from app.db import db_cursor, parse_json_fields
from app.middleware.auth import auth_required, optional_auth
from app.services.catalog_fallback import get_fallback_destination_details
from app.services.itinerary_service import generate_daywise_itinerary

itin_bp = Blueprint("itinerary", __name__, url_prefix="/api/itinerary")


def _insert_activities(cur, itinerary_id: int, days: list[dict]):
    for day in days:
        d_num = int(day["day_number"])
        for idx, act in enumerate(day.get("activities") or []):
            cur.execute(
                """
                INSERT INTO itinerary_activities
                  (itinerary_id, day_number, time_slot, attraction_id, title, description, location_name,
                   latitude, longitude, duration_hours, estimated_cost, sort_order)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    itinerary_id,
                    d_num,
                    act.get("time_slot") or "Morning",
                    act.get("attraction_id"),
                    act["title"][:180],
                    (act.get("description") or "")[:500],
                    (act.get("location_name") or act["title"])[:160],
                    act.get("latitude"),
                    act.get("longitude"),
                    float(act.get("duration_hours") or 2.0),
                    int(act.get("estimated_cost") or 0),
                    int(act.get("sort_order") or idx + 1),
                ),
            )


def _fetch_itinerary(cur, itin_id: int):
    cur.execute(
        """
        SELECT i.*, d.name AS destination_name, d.state, d.latitude AS dest_lat, d.longitude AS dest_lng, d.image_url
        FROM itineraries i
        JOIN destinations d ON d.id = i.destination_id
        WHERE i.id = %s
        """,
        (itin_id,),
    )
    itin = cur.fetchone()
    if not itin:
        return None
    parse_json_fields(itin, ["interests"])
    cur.execute("SELECT * FROM itinerary_activities WHERE itinerary_id = %s ORDER BY day_number, sort_order, id", (itin_id,))
    acts = cur.fetchall()
    days_map = {}
    for a in acts:
        if a.get("latitude") is not None:
            a["latitude"] = float(a["latitude"])
        if a.get("longitude") is not None:
            a["longitude"] = float(a["longitude"])
        a["duration_hours"] = float(a["duration_hours"])
        dn = a["day_number"]
        days_map.setdefault(dn, []).append(a)

    itin["days"] = [
        {
            "day_number": d,
            "day_estimated_cost": sum(x["estimated_cost"] for x in days_map.get(d, [])),
            "activities": days_map.get(d, []),
        }
        for d in range(1, itin["num_days"] + 1)
    ]
    return itin


@itin_bp.post("/generate")
@optional_auth
def generate_itinerary():
    data = request.get_json(silent=True) or {}
    dest_id = data.get("destination_id")
    if not dest_id:
        return jsonify({"error": "destination_id is required."}), 400

    try:
        with db_cursor(commit=True) as cur:
            cur.execute("SELECT * FROM destinations WHERE id = %s", (int(dest_id),))
            dest = cur.fetchone()
            if not dest:
                return jsonify({"error": "Destination not found."}), 404
            parse_json_fields(dest, ["activities"])

            cur.execute("SELECT * FROM attractions WHERE destination_id = %s ORDER BY sequence_order", (int(dest_id),))
            attrs = cur.fetchall()

            plan = generate_daywise_itinerary(
                destination=dest,
                attractions=attrs,
                num_days=int(data.get("num_days") or dest["avg_duration_days"]),
                travellers=int(data.get("travellers") or 2),
                activity_level=data.get("activity_level") or "Balanced",
                daily_budget=int(data.get("daily_budget") or dest["avg_daily_budget"]),
                interests=data.get("interests") or [],
            )

            saved_id = None
            if data.get("save") and g.current_user_id:
                cur.execute(
                    """
                    INSERT INTO itineraries
                      (trip_id, user_id, destination_id, title, start_date, num_days, travellers, activity_level, daily_budget, interests, source_mode)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        data.get("trip_id"),
                        g.current_user_id,
                        dest["id"],
                        data.get("title") or f"{dest['name']} {plan['num_days']}-Day Itinerary",
                        data.get("start_date") or None,
                        plan["num_days"],
                        plan["travellers"],
                        plan["activity_level"],
                        plan["daily_budget"],
                        json.dumps(plan["interests"]),
                        plan["source_mode"],
                    ),
                )
                saved_id = cur.lastrowid
                _insert_activities(cur, saved_id, plan["days"])
    except pymysql.err.MySQLError:
        fb = get_fallback_destination_details(int(dest_id))
        if not fb:
            return jsonify({"error": "Destination not found."}), 404
        dest = fb["destination"]
        attrs = fb["attractions"]
        plan = generate_daywise_itinerary(
            destination=dest,
            attractions=attrs,
            num_days=int(data.get("num_days") or dest["avg_duration_days"]),
            travellers=int(data.get("travellers") or 2),
            activity_level=data.get("activity_level") or "Balanced",
            daily_budget=int(data.get("daily_budget") or dest["avg_daily_budget"]),
            interests=data.get("interests") or [],
        )
        saved_id = None

    plan["saved_itinerary_id"] = saved_id
    plan["available_attractions"] = [
        {"id": a["id"], "name": a["name"], "category": a["category"], "description": a["description"],
         "estimated_hours": float(a["estimated_hours"]), "entry_fee": a["entry_fee"],
         "latitude": float(a["latitude"]), "longitude": float(a["longitude"])}
        for a in attrs
    ]

    return jsonify(plan), 200


@itin_bp.post("")
@auth_required
def save_itinerary():
    data = request.get_json(silent=True) or {}
    dest_id = data.get("destination_id")
    if not dest_id:
        return jsonify({"error": "destination_id is required."}), 400

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO itineraries
              (trip_id, user_id, destination_id, title, start_date, num_days, travellers, activity_level, daily_budget, interests, source_mode)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                data.get("trip_id"),
                g.current_user_id,
                int(dest_id),
                (data.get("title") or "Custom India Itinerary")[:180],
                data.get("start_date") or None,
                int(data.get("num_days") or 3),
                int(data.get("travellers") or 2),
                data.get("activity_level") or "Balanced",
                int(data.get("daily_budget") or 3000),
                json.dumps(data.get("interests") or []),
                data.get("source_mode") or "custom-edited",
            ),
        )
        itin_id = cur.lastrowid
        _insert_activities(cur, itin_id, data.get("days") or [])
        saved = _fetch_itinerary(cur, itin_id)

    return jsonify({"itinerary": saved}), 201


@itin_bp.get("")
@auth_required
def list_user_itineraries():
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT i.*, d.name AS destination_name, d.state, d.image_url
            FROM itineraries i
            JOIN destinations d ON d.id = i.destination_id
            WHERE i.user_id = %s
            ORDER BY i.updated_at DESC
            """,
            (g.current_user_id,),
        )
        items = cur.fetchall()
    return jsonify({"itineraries": items}), 200


@itin_bp.get("/<int:itin_id>")
@auth_required
def get_itinerary(itin_id):
    with db_cursor() as cur:
        itin = _fetch_itinerary(cur, itin_id)
        if not itin or itin["user_id"] != g.current_user_id:
            return jsonify({"error": "Itinerary not found."}), 404
    return jsonify({"itinerary": itin}), 200


@itin_bp.put("/<int:itin_id>")
@auth_required
def update_itinerary(itin_id):
    data = request.get_json(silent=True) or {}
    with db_cursor(commit=True) as cur:
        cur.execute("SELECT id, user_id FROM itineraries WHERE id = %s", (itin_id,))
        row = cur.fetchone()
        if not row or row["user_id"] != g.current_user_id:
            return jsonify({"error": "Itinerary not found."}), 404

        cur.execute(
            """
            UPDATE itineraries
            SET title = COALESCE(%s, title),
                trip_id = COALESCE(%s, trip_id),
                num_days = COALESCE(%s, num_days),
                activity_level = COALESCE(%s, activity_level),
                daily_budget = COALESCE(%s, daily_budget)
            WHERE id = %s
            """,
            (
                data.get("title"),
                data.get("trip_id"),
                data.get("num_days"),
                data.get("activity_level"),
                data.get("daily_budget"),
                itin_id,
            ),
        )
        if "days" in data:
            cur.execute("DELETE FROM itinerary_activities WHERE itinerary_id = %s", (itin_id,))
            _insert_activities(cur, itin_id, data["days"])
        updated = _fetch_itinerary(cur, itin_id)
    return jsonify({"itinerary": updated}), 200


@itin_bp.delete("/<int:itin_id>")
@auth_required
def delete_itinerary(itin_id):
    with db_cursor(commit=True) as cur:
        cur.execute("DELETE FROM itineraries WHERE id = %s AND user_id = %s", (itin_id, g.current_user_id))
        if cur.rowcount == 0:
            return jsonify({"error": "Itinerary not found."}), 404
    return jsonify({"message": "Itinerary deleted."}), 200
