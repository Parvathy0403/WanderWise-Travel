"""Wishlist CRUD Endpoints with Duplicate Prevention."""

from flask import Blueprint, g, jsonify, request

from app.db import db_cursor, parse_json_fields
from app.middleware.auth import auth_required

wishlist_bp = Blueprint("wishlist", __name__, url_prefix="/api/wishlist")


@wishlist_bp.get("")
@auth_required
def list_wishlist():
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT w.id, w.destination_id, w.notes, w.created_at,
                   d.slug, d.name, d.state, d.region, d.category_name, d.tagline,
                   d.avg_daily_budget, d.avg_duration_days, d.best_months, d.image_url
            FROM wishlist w
            JOIN destinations d ON d.id = w.destination_id
            WHERE w.user_id = %s
            ORDER BY w.created_at DESC
            """,
            (g.current_user_id,),
        )
        items = [parse_json_fields(r, ["best_months"]) for r in cur.fetchall()]
    return jsonify({"wishlist": items}), 200


@wishlist_bp.post("")
@auth_required
def add_to_wishlist():
    data = request.get_json(silent=True) or {}
    dest_id = data.get("destination_id")
    if not dest_id:
        return jsonify({"error": "destination_id is required."}), 400

    with db_cursor(commit=True) as cur:
        cur.execute("SELECT id FROM destinations WHERE id = %s", (int(dest_id),))
        if not cur.fetchone():
            return jsonify({"error": "Destination not found."}), 404

        cur.execute("SELECT id FROM wishlist WHERE user_id = %s AND destination_id = %s", (g.current_user_id, int(dest_id)))
        existing = cur.fetchone()
        if existing:
            return jsonify({"message": "Destination is already in your wishlist.", "wishlist_id": existing["id"], "already_exists": True}), 200

        cur.execute(
            "INSERT INTO wishlist (user_id, destination_id, notes) VALUES (%s, %s, %s)",
            (g.current_user_id, int(dest_id), (data.get("notes") or "")[:255] or None),
        )
        wid = cur.lastrowid
    return jsonify({"message": "Added to wishlist.", "wishlist_id": wid, "already_exists": False}), 201


@wishlist_bp.delete("/<int:item_or_dest_id>")
@auth_required
def remove_from_wishlist(item_or_dest_id):
    by_dest = request.args.get("by_destination") == "true"
    with db_cursor(commit=True) as cur:
        if by_dest:
            cur.execute("DELETE FROM wishlist WHERE destination_id = %s AND user_id = %s", (item_or_dest_id, g.current_user_id))
        else:
            cur.execute("DELETE FROM wishlist WHERE (id = %s OR destination_id = %s) AND user_id = %s", (item_or_dest_id, item_or_dest_id, g.current_user_id))
        if cur.rowcount == 0:
            return jsonify({"error": "Wishlist entry not found."}), 404
    return jsonify({"message": "Removed from wishlist."}), 200
