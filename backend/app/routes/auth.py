"""Authentication and User Profile REST endpoints."""

import json
import re
from flask import Blueprint, g, jsonify, request

from app.db import db_cursor, parse_json_fields
from app.middleware.auth import auth_required, create_access_token, hash_password, verify_password

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _load_user_profile(cur, user_id: int):
    cur.execute(
        "SELECT id, name, email, profile_photo, preferred_language, created_at FROM users WHERE id = %s",
        (user_id,),
    )
    user = cur.fetchone()
    if not user:
        return None
    cur.execute("SELECT * FROM user_preferences WHERE user_id = %s", (user_id,))
    prefs = cur.fetchone()
    if prefs:
        parse_json_fields(prefs, ["interests", "preferred_categories", "preferred_regions"])
    user["preferences"] = prefs or {
        "interests": [],
        "preferred_categories": [],
        "preferred_regions": [],
        "min_budget": 5000,
        "max_budget": 45000,
        "preferred_duration": 5,
        "preferred_travel_style": "Balanced Explorer",
    }
    return user


@auth_bp.post("/register")
def register():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    language = data.get("preferred_language") or "en"
    if language not in ("en", "hi", "ml"):
        language = "en"

    if len(name) < 2:
        return jsonify({"error": "Name must be at least 2 characters."}), 400
    if not EMAIL_RE.match(email):
        return jsonify({"error": "Please provide a valid email address."}), 400
    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters."}), 400

    with db_cursor(commit=True) as cur:
        cur.execute("SELECT id FROM users WHERE email = %s", (email,))
        if cur.fetchone():
            return jsonify({"error": "An account with this email already exists."}), 409

        pw_hash = hash_password(password)
        cur.execute(
            "INSERT INTO users (name, email, password_hash, preferred_language) VALUES (%s, %s, %s, %s)",
            (name, email, pw_hash, language),
        )
        user_id = cur.lastrowid
        cur.execute(
            "INSERT INTO user_preferences (user_id, interests, preferred_categories, preferred_regions) VALUES (%s, %s, %s, %s)",
            (user_id, json.dumps(["Nature", "Heritage"]), json.dumps(["Hill Stations", "Beaches"]), json.dumps(["South India"])),
        )
        user = _load_user_profile(cur, user_id)

    token = create_access_token(user["id"], user["email"])
    return jsonify({"token": token, "user": user}), 201


@auth_bp.post("/login")
def login():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not email or not password:
        return jsonify({"error": "Email and password are required."}), 400

    with db_cursor() as cur:
        cur.execute("SELECT id, email, password_hash FROM users WHERE email = %s", (email,))
        row = cur.fetchone()
        if not row or not verify_password(password, row["password_hash"]):
            return jsonify({"error": "Invalid email or password."}), 401
        user = _load_user_profile(cur, row["id"])

    token = create_access_token(user["id"], user["email"])
    return jsonify({"token": token, "user": user}), 200


@auth_bp.get("/me")
@auth_required
def me():
    with db_cursor() as cur:
        user = _load_user_profile(cur, g.current_user_id)
        if not user:
            return jsonify({"error": "User not found."}), 404
    return jsonify({"user": user}), 200


@auth_bp.put("/profile")
@auth_required
def update_profile():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    profile_photo = (data.get("profile_photo") or "").strip() or None
    lang = data.get("preferred_language")
    prefs = data.get("preferences") or {}

    with db_cursor(commit=True) as cur:
        if name:
            cur.execute(
                "UPDATE users SET name = %s, profile_photo = %s WHERE id = %s",
                (name, profile_photo, g.current_user_id),
            )
        if lang in ("en", "hi", "ml"):
            cur.execute("UPDATE users SET preferred_language = %s WHERE id = %s", (lang, g.current_user_id))

        if prefs:
            vals = (
                json.dumps(prefs.get("interests") or []),
                json.dumps(prefs.get("preferred_categories") or []),
                json.dumps(prefs.get("preferred_regions") or []),
                int(prefs.get("min_budget") or 5000),
                int(prefs.get("max_budget") or 45000),
                int(prefs.get("preferred_duration") or 5),
                (prefs.get("preferred_travel_style") or "Balanced Explorer")[:80],
            )
            cur.execute("SELECT user_id FROM user_preferences WHERE user_id = %s", (g.current_user_id,))
            if cur.fetchone():
                cur.execute(
                    """
                    UPDATE user_preferences
                    SET interests = %s, preferred_categories = %s, preferred_regions = %s,
                        min_budget = %s, max_budget = %s, preferred_duration = %s, preferred_travel_style = %s
                    WHERE user_id = %s
                    """,
                    vals + (g.current_user_id,),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO user_preferences
                      (user_id, interests, preferred_categories, preferred_regions, min_budget, max_budget, preferred_duration, preferred_travel_style)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (g.current_user_id,) + vals,
                )
        user = _load_user_profile(cur, g.current_user_id)

    return jsonify({"user": user, "message": "Profile updated successfully."}), 200


@auth_bp.put("/password")
@auth_required
def change_password():
    data = request.get_json(silent=True) or {}
    current_pw = data.get("current_password") or ""
    new_pw = data.get("new_password") or ""
    if len(new_pw) < 6:
        return jsonify({"error": "New password must be at least 6 characters."}), 400

    with db_cursor(commit=True) as cur:
        cur.execute("SELECT password_hash FROM users WHERE id = %s", (g.current_user_id,))
        row = cur.fetchone()
        if not row or not verify_password(current_pw, row["password_hash"]):
            return jsonify({"error": "Current password is incorrect."}), 400
        cur.execute("UPDATE users SET password_hash = %s WHERE id = %s", (hash_password(new_pw), g.current_user_id))

    return jsonify({"message": "Password changed successfully."}), 200
