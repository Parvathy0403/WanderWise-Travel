"""Destination Reviews, Ratings, and ML Sentiment Classification Endpoints."""

from flask import Blueprint, g, jsonify, request

from app.db import db_cursor
from app.middleware.auth import auth_required
from app.services.ml_service import MLRegistry

reviews_bp = Blueprint("reviews", __name__, url_prefix="/api/reviews")


@reviews_bp.get("/<int:destination_id>")
def get_reviews(destination_id):
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT r.*, u.name AS author_name
            FROM reviews r
            JOIN users u ON u.id = r.user_id
            WHERE r.destination_id = %s
            ORDER BY r.created_at DESC
            """,
            (destination_id,),
        )
        rows = cur.fetchall()

    sentiment_counts = {"Positive": 0, "Neutral": 0, "Negative": 0}
    total_rating = 0
    for r in rows:
        r["sentiment_score"] = float(r["sentiment_score"])
        sentiment_counts[r["sentiment_label"]] = sentiment_counts.get(r["sentiment_label"], 0) + 1
        total_rating += int(r["rating"])

    count = len(rows)
    return jsonify({
        "reviews": rows,
        "summary": {
            "total_reviews": count,
            "average_rating": round(total_rating / count, 1) if count else None,
            "sentiment_counts": sentiment_counts,
        },
    }), 200


@reviews_bp.post("")
@auth_required
def create_review():
    data = request.get_json(silent=True) or {}
    dest_id = data.get("destination_id")
    rating = data.get("rating")
    title = (data.get("title") or "").strip()
    comment = (data.get("comment") or "").strip()
    visit_month = data.get("visit_month")

    if not dest_id or not rating or not (1 <= int(rating) <= 5) or len(comment) < 5:
        return jsonify({"error": "destination_id, rating (1-5), and comment (min 5 chars) are required."}), 400

    ml = MLRegistry.get()
    sent = ml.sentiment.analyze(f"{title} {comment}", int(rating))

    with db_cursor(commit=True) as cur:
        cur.execute("SELECT id FROM destinations WHERE id = %s", (int(dest_id),))
        if not cur.fetchone():
            return jsonify({"error": "Destination not found."}), 404

        cur.execute(
            """
            INSERT INTO reviews (destination_id, user_id, rating, title, comment, sentiment_label, sentiment_score, visit_month)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                int(dest_id),
                g.current_user_id,
                int(rating),
                (title or "Traveller Review")[:160],
                comment,
                sent["label"],
                sent["score"],
                int(visit_month) if visit_month else None,
            ),
        )
        rid = cur.lastrowid
        cur.execute("SELECT r.*, u.name AS author_name FROM reviews r JOIN users u ON u.id = r.user_id WHERE r.id = %s", (rid,))
        review = cur.fetchone()
        review["sentiment_score"] = float(review["sentiment_score"])
    return jsonify({"review": review}), 201


@reviews_bp.put("/<int:review_id>")
@auth_required
def update_review(review_id):
    data = request.get_json(silent=True) or {}
    with db_cursor(commit=True) as cur:
        cur.execute("SELECT * FROM reviews WHERE id = %s AND user_id = %s", (review_id, g.current_user_id))
        existing = cur.fetchone()
        if not existing:
            return jsonify({"error": "Review not found or unauthorized."}), 404

        rating = int(data.get("rating") or existing["rating"])
        title = (data.get("title") if data.get("title") is not None else existing["title"]).strip()
        comment = (data.get("comment") if data.get("comment") is not None else existing["comment"]).strip()
        if not (1 <= rating <= 5) or len(comment) < 5:
            return jsonify({"error": "Invalid rating or comment."}), 400

        ml = MLRegistry.get()
        sent = ml.sentiment.analyze(f"{title} {comment}", rating)

        cur.execute(
            """
            UPDATE reviews
            SET rating = %s, title = %s, comment = %s, sentiment_label = %s, sentiment_score = %s
            WHERE id = %s AND user_id = %s
            """,
            (rating, title[:160], comment, sent["label"], sent["score"], review_id, g.current_user_id),
        )
        cur.execute("SELECT r.*, u.name AS author_name FROM reviews r JOIN users u ON u.id = r.user_id WHERE r.id = %s", (review_id,))
        review = cur.fetchone()
        review["sentiment_score"] = float(review["sentiment_score"])
    return jsonify({"review": review}), 200


@reviews_bp.delete("/<int:review_id>")
@auth_required
def delete_review(review_id):
    with db_cursor(commit=True) as cur:
        cur.execute("DELETE FROM reviews WHERE id = %s AND user_id = %s", (review_id, g.current_user_id))
        if cur.rowcount == 0:
            return jsonify({"error": "Review not found or unauthorized."}), 404
    return jsonify({"message": "Review deleted."}), 200
