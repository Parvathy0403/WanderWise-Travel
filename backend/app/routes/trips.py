"""My Trips full CRUD Endpoints."""

from flask import Blueprint, g, jsonify, request

from app.db import db_cursor
from app.middleware.auth import auth_required

trips_bp = Blueprint("trips", __name__, url_prefix="/api/trips")
VALID_STATUSES = {"Planned", "Upcoming", "Ongoing", "Completed"}


@trips_bp.get("")
@auth_required
def list_trips():
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT t.*, d.name AS destination_name, d.state, d.region, d.category_name, d.image_url,
                   d.latitude, d.longitude,
                   COALESCE(SUM(e.amount), 0) AS actual_spent,
                   (SELECT i.id FROM itineraries i WHERE i.trip_id = t.id ORDER BY i.updated_at DESC LIMIT 1) AS itinerary_id
            FROM trips t
            JOIN destinations d ON d.id = t.destination_id
            LEFT JOIN expenses e ON e.trip_id = t.id
            WHERE t.user_id = %s
            GROUP BY t.id
            ORDER BY t.created_at DESC
            """,
            (g.current_user_id,),
        )
        trips = cur.fetchall()
        for t in trips:
            t["latitude"] = float(t["latitude"])
            t["longitude"] = float(t["longitude"])
            t["actual_spent"] = float(t["actual_spent"])
    return jsonify({"trips": trips}), 200


@trips_bp.post("")
@auth_required
def create_trip():
    data = request.get_json(silent=True) or {}
    dest_id = data.get("destination_id")
    if not dest_id:
        return jsonify({"error": "destination_id is required."}), 400

    status = data.get("status") or "Planned"
    if status not in VALID_STATUSES:
        status = "Planned"

    with db_cursor(commit=True) as cur:
        cur.execute("SELECT id, name, avg_daily_budget, avg_duration_days FROM destinations WHERE id = %s", (int(dest_id),))
        dest = cur.fetchone()
        if not dest:
            return jsonify({"error": "Destination not found."}), 404

        duration = max(1, int(data.get("duration_days") or dest["avg_duration_days"]))
        travellers = max(1, int(data.get("travellers") or 2))
        est_budget = int(data.get("estimated_budget") or dest["avg_daily_budget"] * duration * travellers)
        title = (data.get("title") or f"{dest['name']} Journey").strip()[:180]

        cur.execute(
            """
            INSERT INTO trips (user_id, destination_id, title, start_date, end_date, duration_days, travellers, status, estimated_budget, notes)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                g.current_user_id,
                dest["id"],
                title,
                data.get("start_date") or None,
                data.get("end_date") or None,
                duration,
                travellers,
                status,
                est_budget,
                data.get("notes") or "",
            ),
        )
        trip_id = cur.lastrowid

        if data.get("itinerary_id"):
            cur.execute(
                "UPDATE itineraries SET trip_id = %s WHERE id = %s AND user_id = %s",
                (trip_id, int(data["itinerary_id"]), g.current_user_id),
            )

        cur.execute(
            """
            SELECT t.*, d.name AS destination_name, d.state, d.image_url, d.latitude, d.longitude
            FROM trips t JOIN destinations d ON d.id = t.destination_id
            WHERE t.id = %s
            """,
            (trip_id,),
        )
        trip = cur.fetchone()
        trip["latitude"] = float(trip["latitude"])
        trip["longitude"] = float(trip["longitude"])

    return jsonify({"trip": trip}), 201


@trips_bp.get("/<int:trip_id>")
@auth_required
def get_trip(trip_id):
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT t.*, d.name AS destination_name, d.state, d.region, d.image_url, d.latitude, d.longitude
            FROM trips t JOIN destinations d ON d.id = t.destination_id
            WHERE t.id = %s AND t.user_id = %s
            """,
            (trip_id, g.current_user_id),
        )
        trip = cur.fetchone()
        if not trip:
            return jsonify({"error": "Trip not found."}), 404
        trip["latitude"] = float(trip["latitude"])
        trip["longitude"] = float(trip["longitude"])

        cur.execute("SELECT * FROM expenses WHERE trip_id = %s AND user_id = %s ORDER BY expense_date DESC", (trip_id, g.current_user_id))
        expenses = cur.fetchall()
        for e in expenses:
            e["amount"] = float(e["amount"])

        cur.execute("SELECT * FROM itineraries WHERE trip_id = %s AND user_id = %s ORDER BY updated_at DESC LIMIT 1", (trip_id, g.current_user_id))
        itinerary = cur.fetchone()

    return jsonify({"trip": trip, "expenses": expenses, "itinerary": itinerary}), 200


@trips_bp.put("/<int:trip_id>")
@auth_required
def update_trip(trip_id):
    data = request.get_json(silent=True) or {}
    status = data.get("status")
    if status and status not in VALID_STATUSES:
        return jsonify({"error": "Invalid trip status."}), 400

    with db_cursor(commit=True) as cur:
        cur.execute("SELECT id FROM trips WHERE id = %s AND user_id = %s", (trip_id, g.current_user_id))
        if not cur.fetchone():
            return jsonify({"error": "Trip not found."}), 404

        cur.execute(
            """
            UPDATE trips
            SET title = COALESCE(%s, title),
                start_date = COALESCE(%s, start_date),
                end_date = COALESCE(%s, end_date),
                duration_days = COALESCE(%s, duration_days),
                travellers = COALESCE(%s, travellers),
                status = COALESCE(%s, status),
                estimated_budget = COALESCE(%s, estimated_budget),
                notes = COALESCE(%s, notes)
            WHERE id = %s AND user_id = %s
            """,
            (
                data.get("title"),
                data.get("start_date"),
                data.get("end_date"),
                data.get("duration_days"),
                data.get("travellers"),
                status,
                data.get("estimated_budget"),
                data.get("notes"),
                trip_id,
                g.current_user_id,
            ),
        )
        cur.execute(
            "SELECT t.*, d.name AS destination_name, d.state, d.image_url FROM trips t JOIN destinations d ON d.id = t.destination_id WHERE t.id = %s",
            (trip_id,),
        )
        trip = cur.fetchone()
    return jsonify({"trip": trip}), 200


@trips_bp.delete("/<int:trip_id>")
@auth_required
def delete_trip(trip_id):
    with db_cursor(commit=True) as cur:
        cur.execute("DELETE FROM trips WHERE id = %s AND user_id = %s", (trip_id, g.current_user_id))
        if cur.rowcount == 0:
            return jsonify({"error": "Trip not found."}), 404
    return jsonify({"message": "Trip deleted."}), 200
