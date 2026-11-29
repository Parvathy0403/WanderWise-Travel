"""Destination Discovery, Details, Categories, Map Markers, and Comparison APIs."""

from flask import Blueprint, jsonify, request
import pymysql

from app.db import db_cursor, parse_json_fields
from app.services.catalog_fallback import (
    get_fallback_categories,
    get_fallback_destination_details,
    get_fallback_destinations,
)
from app.services.ml_service import MLRegistry

dest_bp = Blueprint("destinations", __name__, url_prefix="/api/destinations")

JSON_DEST_FIELDS = ["activities", "best_months", "peak_months", "avoid_months", "gallery_urls"]


def _format_dest(row: dict) -> dict:
    parse_json_fields(row, JSON_DEST_FIELDS)
    row["latitude"] = float(row["latitude"])
    row["longitude"] = float(row["longitude"])
    if row.get("avg_rating") is not None:
        row["avg_rating"] = round(float(row["avg_rating"]), 1)
    return row


@dest_bp.get("/categories")
def list_categories():
    try:
        with db_cursor() as cur:
            cur.execute("SELECT id, name, slug, description, icon FROM destination_categories ORDER BY id")
            cats = cur.fetchall()
        return jsonify({"categories": cats}), 200
    except pymysql.err.MySQLError:
        return jsonify({"categories": get_fallback_categories(), "db_fallback": True}), 200


@dest_bp.get("")
def list_destinations():
    q = (request.args.get("q") or "").strip().lower()
    state = (request.args.get("state") or "").strip()
    region = (request.args.get("region") or "").strip()
    category = (request.args.get("category") or "").strip()
    max_budget = request.args.get("max_budget", type=int)
    min_budget = request.args.get("min_budget", type=int)
    month = request.args.get("month", type=int)
    activity = (request.args.get("activity") or "").strip().lower()
    sort_by = request.args.get("sort", "popularity")

    where = []
    params = []

    if q:
        where.append("(LOWER(d.name) LIKE %s OR LOWER(d.state) LIKE %s OR LOWER(d.tagline) LIKE %s OR LOWER(d.highlights) LIKE %s)")
        like = f"%{q}%"
        params.extend([like, like, like, like])
    if state and state != "All":
        where.append("d.state = %s")
        params.append(state)
    if region and region != "All":
        where.append("d.region = %s")
        params.append(region)
    if category and category != "All":
        where.append("d.category_name = %s")
        params.append(category)
    if min_budget is not None:
        where.append("d.avg_daily_budget >= %s")
        params.append(min_budget)
    if max_budget is not None:
        where.append("d.avg_daily_budget <= %s")
        params.append(max_budget)

    where_sql = ("WHERE " + " AND ".join(where)) if where else ""
    order_sql = {
        "budget_asc": "d.avg_daily_budget ASC",
        "budget_desc": "d.avg_daily_budget DESC",
        "name": "d.name ASC",
        "popularity": "d.popularity_score DESC",
    }.get(sort_by, "d.popularity_score DESC")

    sql = f"""
        SELECT d.*,
               COALESCE(AVG(r.rating), 0) AS avg_rating,
               COUNT(r.id) AS review_count
        FROM destinations d
        LEFT JOIN reviews r ON r.destination_id = d.id
        {where_sql}
        GROUP BY d.id
        ORDER BY {order_sql}
    """

    try:
        with db_cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = [_format_dest(r) for r in cur.fetchall()]
    except pymysql.err.MySQLError:
        all_rows = get_fallback_destinations()
        rows = [
            r for r in all_rows
            if (not q or q in r["name"].lower() or q in r["state"].lower() or q in r["tagline"].lower())
            and (not state or state == "All" or r["state"] == state)
            and (not region or region == "All" or r["region"] == region)
            and (not category or category == "All" or r["category_name"] == category)
            and (min_budget is None or r["avg_daily_budget"] >= min_budget)
            and (max_budget is None or r["avg_daily_budget"] <= max_budget)
        ]
        if sort_by == "budget_asc":
            rows.sort(key=lambda x: x["avg_daily_budget"])
        elif sort_by == "budget_desc":
            rows.sort(key=lambda x: x["avg_daily_budget"], reverse=True)
        elif sort_by == "name":
            rows.sort(key=lambda x: x["name"])
        else:
            rows.sort(key=lambda x: x["popularity_score"], reverse=True)

    if month:
        rows = [r for r in rows if month in (r.get("best_months") or [])]
    if activity and activity != "all":
        rows = [r for r in rows if any(activity in a.lower() for a in (r.get("activities") or []))]

    try:
        with db_cursor() as cur:
            cur.execute("SELECT DISTINCT state FROM destinations ORDER BY state")
            states = [r["state"] for r in cur.fetchall()]
            cur.execute("SELECT DISTINCT region FROM destinations ORDER BY region")
            regions = [r["region"] for r in cur.fetchall()]
    except pymysql.err.MySQLError:
        fb = get_fallback_destinations()
        states = sorted({r["state"] for r in fb})
        regions = sorted({r["region"] for r in fb})

    return jsonify({
        "destinations": rows,
        "count": len(rows),
        "filters": {"states": states, "regions": regions},
    }), 200


@dest_bp.get("/search")
def search_destinations():
    return list_destinations()


@dest_bp.get("/<dest_id_or_slug>")
def get_destination_details(dest_id_or_slug):
    try:
        with db_cursor() as cur:
            if str(dest_id_or_slug).isdigit():
                cur.execute("SELECT * FROM destinations WHERE id = %s", (int(dest_id_or_slug),))
            else:
                cur.execute("SELECT * FROM destinations WHERE slug = %s", (dest_id_or_slug,))
            dest = cur.fetchone()
            if not dest:
                return jsonify({"error": "Destination not found."}), 404

            dest = _format_dest(dest)
            dest_id = dest["id"]

            cur.execute("SELECT * FROM attractions WHERE destination_id = %s ORDER BY sequence_order", (dest_id,))
            attractions = cur.fetchall()
            for a in attractions:
                a["latitude"] = float(a["latitude"])
                a["longitude"] = float(a["longitude"])
                a["estimated_hours"] = float(a["estimated_hours"])

            cur.execute("SELECT * FROM historical_weather WHERE destination_id = %s ORDER BY month", (dest_id,))
            weather = cur.fetchall()
            for w in weather:
                w["avg_temp_c"] = float(w["avg_temp_c"])
                w["min_temp_c"] = float(w["min_temp_c"])
                w["max_temp_c"] = float(w["max_temp_c"])
                w["avg_rainfall_mm"] = float(w["avg_rainfall_mm"])

            cur.execute("SELECT * FROM crowd_estimates WHERE destination_id = %s ORDER BY month", (dest_id,))
            crowd = cur.fetchall()

            cur.execute(
                """
                SELECT r.*, u.name AS author_name
                FROM reviews r
                JOIN users u ON u.id = r.user_id
                WHERE r.destination_id = %s
                ORDER BY r.created_at DESC
                """,
                (dest_id,),
            )
            reviews = cur.fetchall()
            for rv in reviews:
                rv["sentiment_score"] = float(rv["sentiment_score"])

            cur.execute("SELECT id, slug, name, state, region, category_name, avg_daily_budget, latitude, longitude, image_url FROM destinations WHERE id != %s", (dest_id,))
            others = cur.fetchall()
            for o in others:
                o["latitude"] = float(o["latitude"])
                o["longitude"] = float(o["longitude"])
                o["distance_deg"] = ((o["latitude"] - dest["latitude"]) ** 2 + (o["longitude"] - dest["longitude"]) ** 2) ** 0.5
            others.sort(key=lambda x: x["distance_deg"])

        return jsonify({
            "destination": dest,
            "attractions": attractions,
            "historical_weather": weather,
            "crowd_estimates": crowd,
            "reviews": reviews,
            "nearby_destinations": others[:4],
        }), 200
    except pymysql.err.MySQLError:
        fb = get_fallback_destination_details(dest_id_or_slug)
        if not fb:
            return jsonify({"error": "Destination not found."}), 404
        return jsonify(fb), 200


@dest_bp.post("/compare")
def compare_destinations():
    data = request.get_json(silent=True) or {}
    ids = data.get("destination_ids") or []
    month = int(data.get("travel_month") or 11)
    travellers = int(data.get("travellers") or 2)
    if len(ids) < 2 or len(ids) > 3:
        return jsonify({"error": "Select 2 or 3 destinations to compare."}), 400

    ml = MLRegistry.get()
    items = []
    try:
        with db_cursor() as cur:
            for did in ids:
                cur.execute("SELECT * FROM destinations WHERE id = %s", (int(did),))
                d = cur.fetchone()
                if not d:
                    continue
                d = _format_dest(d)
                cur.execute("SELECT id, name, category, entry_fee FROM attractions WHERE destination_id = %s ORDER BY sequence_order", (d["id"],))
                attrs = cur.fetchall()
                cur.execute("SELECT month, avg_temp_c, avg_rainfall_mm, humidity_pct FROM historical_weather WHERE destination_id = %s ORDER BY month", (d["id"],))
                hist = cur.fetchall()
                for h in hist:
                    h["avg_temp_c"] = float(h["avg_temp_c"])
                    h["avg_rainfall_mm"] = float(h["avg_rainfall_mm"])

                items.append({
                    "destination": d,
                    "attractions": attrs,
                    "historical_weather": hist,
                    "seasonsmart": ml.seasonsmart.predict(d["id"], month),
                    "budget_estimate": ml.budget.predict(d["id"], travellers=travellers, duration_days=d["avg_duration_days"], travel_month=month),
                    "crowd_estimate": ml.crowd.estimate(d["id"], month),
                })
    except pymysql.err.MySQLError:
        for did in ids:
            fb = get_fallback_destination_details(int(did))
            if not fb:
                continue
            d = fb["destination"]
            items.append({
                "destination": d,
                "attractions": fb["attractions"],
                "historical_weather": fb["historical_weather"],
                "seasonsmart": ml.seasonsmart.predict(d["id"], month),
                "budget_estimate": ml.budget.predict(d["id"], travellers=travellers, duration_days=d["avg_duration_days"], travel_month=month),
                "crowd_estimate": ml.crowd.estimate(d["id"], month),
            })

    return jsonify({"month": month, "comparison": items}), 200
