"""Privacy-Preserving Travel Companion Discovery Endpoints."""

import json
from flask import Blueprint, g, jsonify, request

from app.db import db_cursor, parse_json_fields
from app.middleware.auth import auth_required, optional_auth

companions_bp = Blueprint("companions", __name__, url_prefix="/api/companions")


@companions_bp.get("")
@optional_auth
def list_posts():
    dest_id = request.args.get("destination_id", type=int)
    month = request.args.get("month", type=int)

    where = ["p.status = 'Open'"]
    params = []
    if dest_id:
        where.append("p.destination_id = %s")
        params.append(dest_id)
    if month:
        where.append("p.planned_month = %s")
        params.append(month)

    sql = f"""
        SELECT p.id, p.user_id, p.destination_id, p.planned_month, p.preferred_activities,
               p.approx_budget, p.available_slots, p.description, p.privacy_level, p.status, p.created_at,
               u.name AS traveller_name,
               d.name AS destination_name, d.state, d.image_url,
               (SELECT COUNT(*) FROM companion_interests ci WHERE ci.post_id = p.id) AS interest_count
        FROM travel_companion_posts p
        JOIN users u ON u.id = p.user_id
        JOIN destinations d ON d.id = p.destination_id
        WHERE {' AND '.join(where)}
        ORDER BY p.created_at DESC
    """
    with db_cursor() as cur:
        cur.execute(sql, tuple(params))
        posts = cur.fetchall()
        for p in posts:
            parse_json_fields(p, ["preferred_activities"])
            # Mask full surname for privacy unless owner
            parts = (p["traveller_name"] or "Traveller").split()
            if g.current_user_id != p["user_id"] and len(parts) > 1:
                p["traveller_name"] = f"{parts[0]} {parts[-1][0]}."
            p["is_owner"] = (g.current_user_id == p["user_id"])
            p["user_expressed_interest"] = False
            p["interests"] = []
            if g.current_user_id:
                cur.execute("SELECT id, status FROM companion_interests WHERE post_id = %s AND interested_user_id = %s", (p["id"], g.current_user_id))
                mine = cur.fetchone()
                if mine:
                    p["user_expressed_interest"] = True
                    p["my_interest_status"] = mine["status"]
            if g.current_user_id == p["user_id"]:
                cur.execute(
                    """
                    SELECT ci.id, ci.message, ci.status, ci.created_at, u.name AS sender_name
                    FROM companion_interests ci
                    JOIN users u ON u.id = ci.interested_user_id
                    WHERE ci.post_id = %s
                    ORDER BY ci.created_at DESC
                    """,
                    (p["id"],),
                )
                p["interests"] = cur.fetchall()

    return jsonify({"posts": posts}), 200


@companions_bp.post("")
@auth_required
def create_post():
    data = request.get_json(silent=True) or {}
    dest_id = data.get("destination_id")
    month = data.get("planned_month")
    approx_budget = data.get("approx_budget")
    slots = data.get("available_slots") or 2
    description = (data.get("description") or "").strip()
    privacy = data.get("privacy_level") or "MembersOnly"
    if privacy not in ("MembersOnly", "MatchesOnly"):
        privacy = "MembersOnly"

    if not dest_id or not month or not approx_budget or len(description) < 10:
        return jsonify({"error": "destination_id, planned_month, approx_budget, and description (min 10 chars) are required."}), 400

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO travel_companion_posts
              (user_id, destination_id, planned_month, preferred_activities, approx_budget, available_slots, description, privacy_level)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                g.current_user_id,
                int(dest_id),
                int(month),
                json.dumps(data.get("preferred_activities") or []),
                int(approx_budget),
                max(1, min(6, int(slots))),
                description[:600],
                privacy,
            ),
        )
        pid = cur.lastrowid
    return jsonify({"post_id": pid, "message": "Companion post published safely without exposing private contact details."}), 201


@companions_bp.post("/<int:post_id>/interest")
@auth_required
def express_interest(post_id):
    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()
    if len(message) < 5:
        return jsonify({"error": "Please include a brief introduction message."}), 400

    with db_cursor(commit=True) as cur:
        cur.execute("SELECT user_id, status FROM travel_companion_posts WHERE id = %s", (post_id,))
        post = cur.fetchone()
        if not post or post["status"] != "Open":
            return jsonify({"error": "Companion post not found or closed."}), 404
        if post["user_id"] == g.current_user_id:
            return jsonify({"error": "You cannot express interest in your own post."}), 400

        cur.execute("SELECT id FROM companion_interests WHERE post_id = %s AND interested_user_id = %s", (post_id, g.current_user_id))
        existing_ci = cur.fetchone()
        if existing_ci:
            cur.execute("UPDATE companion_interests SET message = %s WHERE id = %s", (message[:400], existing_ci["id"]))
        else:
            cur.execute(
                "INSERT INTO companion_interests (post_id, interested_user_id, message) VALUES (%s, %s, %s)",
                (post_id, g.current_user_id, message[:400]),
            )
    return jsonify({"message": "Interest sent! Your email remains private."}), 201


@companions_bp.put("/interest/<int:interest_id>")
@auth_required
def respond_to_interest(interest_id):
    data = request.get_json(silent=True) or {}
    status = data.get("status")
    if status not in ("Accepted", "Declined"):
        return jsonify({"error": "Status must be Accepted or Declined."}), 400

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            SELECT ci.id FROM companion_interests ci
            JOIN travel_companion_posts p ON p.id = ci.post_id
            WHERE ci.id = %s AND p.user_id = %s
            """,
            (interest_id, g.current_user_id),
        )
        if not cur.fetchone():
            return jsonify({"error": "Not authorized to update this interest."}), 403
        cur.execute("UPDATE companion_interests SET status = %s WHERE id = %s", (status, interest_id))
    return jsonify({"message": f"Request marked as {status}."}), 200


@companions_bp.delete("/<int:post_id>")
@auth_required
def delete_post(post_id):
    with db_cursor(commit=True) as cur:
        cur.execute("DELETE FROM travel_companion_posts WHERE id = %s AND user_id = %s", (post_id, g.current_user_id))
        if cur.rowcount == 0:
            return jsonify({"error": "Post not found."}), 404
    return jsonify({"message": "Companion post removed."}), 200
