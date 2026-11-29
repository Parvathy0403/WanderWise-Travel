"""Live Weather, Historical Climate, and Tourist Crowd Estimation Endpoints."""

from flask import Blueprint, jsonify, request
import pymysql

from app.db import db_cursor
from app.services.catalog_fallback import get_fallback_destination_details
from app.services.ml_service import MLRegistry
from app.services.weather_service import get_live_weather

wc_bp = Blueprint("weather_crowd", __name__, url_prefix="/api")


@wc_bp.get("/weather/live/<int:destination_id>")
def live_weather(destination_id):
    try:
        with db_cursor() as cur:
            cur.execute("SELECT id, name, state, latitude, longitude FROM destinations WHERE id = %s", (destination_id,))
            dest = cur.fetchone()
    except pymysql.err.MySQLError:
        fb = get_fallback_destination_details(destination_id)
        dest = fb["destination"] if fb else None
    if not dest:
        return jsonify({"error": "Destination not found."}), 404

    weather = get_live_weather(float(dest["latitude"]), float(dest["longitude"]))
    return jsonify({"destination": dest["name"], "state": dest["state"], "live_weather": weather}), 200


@wc_bp.get("/weather/historical/<int:destination_id>")
def historical_weather(destination_id):
    with db_cursor() as cur:
        cur.execute("SELECT * FROM historical_weather WHERE destination_id = %s ORDER BY month", (destination_id,))
        rows = cur.fetchall()
    for r in rows:
        r["avg_temp_c"] = float(r["avg_temp_c"])
        r["min_temp_c"] = float(r["min_temp_c"])
        r["max_temp_c"] = float(r["max_temp_c"])
        r["avg_rainfall_mm"] = float(r["avg_rainfall_mm"])
    return jsonify({"destination_id": destination_id, "historical_weather": rows}), 200


@wc_bp.get("/crowd/<int:destination_id>")
def crowd_estimate(destination_id):
    month = request.args.get("month", default=11, type=int)
    ml = MLRegistry.get()
    try:
        res = ml.crowd.estimate(destination_id, month)
    except (KeyError, IndexError):
        return jsonify({"error": "Destination not found."}), 404
    return jsonify(res), 200
