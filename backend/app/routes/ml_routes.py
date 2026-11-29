"""ML Prediction Endpoints: AI Recommendations, SeasonSmart, Budget Predictor, Metrics."""

import json
from flask import Blueprint, g, jsonify, request

from app.db import db_cursor
from app.middleware.auth import optional_auth
from app.services.ml_service import MLRegistry

ml_bp = Blueprint("ml", __name__, url_prefix="/api")


@ml_bp.post("/recommendations")
@optional_auth
def get_recommendations():
    data = request.get_json(silent=True) or {}
    ml = MLRegistry.get()
    recs = ml.recommender.recommend(
        interests=data.get("interests") or [],
        preferred_region=data.get("preferred_region") or "Any",
        preferred_state=data.get("preferred_state") or "Any",
        min_budget=int(data.get("min_budget") or 5000),
        max_budget=int(data.get("max_budget") or 60000),
        duration_days=int(data.get("duration_days") or 4),
        travellers=int(data.get("travellers") or 2),
        travel_experience=data.get("travel_experience") or "Any",
        travel_month=int(data.get("travel_month") or 11),
        limit=int(data.get("limit") or 6),
    )
    return jsonify({"recommendations": recs, "count": len(recs)}), 200


@ml_bp.post("/seasonsmart/predict")
@optional_auth
def predict_seasonsmart():
    data = request.get_json(silent=True) or {}
    dest_id = data.get("destination_id")
    month = data.get("travel_month") or data.get("month")
    year = data.get("travel_year")
    if not dest_id or not month:
        return jsonify({"error": "destination_id and travel_month are required."}), 400

    ml = MLRegistry.get()
    try:
        result = ml.seasonsmart.predict(int(dest_id), int(month), int(year) if year else None)
    except (KeyError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 404

    # Persist prediction history cleanly
    try:
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                INSERT INTO seasonal_predictions
                  (user_id, destination_id, travel_month, travel_year, predicted_suitability, confidence_score, avg_temp_c, avg_rainfall_mm, humidity_pct)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    g.current_user_id,
                    result["destination_id"],
                    result["month"],
                    result["travel_year"],
                    result["predicted_suitability"],
                    result["confidence_score"],
                    result["avg_temp_c"],
                    result["avg_rainfall_mm"],
                    result["humidity_pct"],
                ),
            )
    except Exception:
        pass

    return jsonify(result), 200


@ml_bp.post("/seasonsmart/compare")
def compare_seasonsmart():
    data = request.get_json(silent=True) or {}
    dest_ids = data.get("destination_ids") or []
    month = int(data.get("travel_month") or 11)
    if not dest_ids:
        return jsonify({"error": "Provide destination_ids to compare."}), 400

    ml = MLRegistry.get()
    comparisons = []
    for did in dest_ids[:4]:
        try:
            comparisons.append(ml.seasonsmart.predict(int(did), month))
        except Exception:
            continue
    return jsonify({"month": month, "comparisons": comparisons}), 200


@ml_bp.post("/budget/predict")
@optional_auth
def predict_budget():
    data = request.get_json(silent=True) or {}
    dest_id = data.get("destination_id")
    if not dest_id:
        return jsonify({"error": "destination_id is required."}), 400

    ml = MLRegistry.get()
    try:
        result = ml.budget.predict(
            destination_id=int(dest_id),
            travellers=int(data.get("travellers") or 2),
            duration_days=int(data.get("duration_days") or 4),
            transport_type=data.get("transport_type") or "Train",
            accommodation_tier=data.get("accommodation_tier") or "Standard",
            food_preference=data.get("food_preference") or "Standard",
            travel_month=int(data.get("travel_month") or 11),
        )
    except (KeyError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 404

    try:
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                INSERT INTO budget_predictions
                  (user_id, destination_id, travellers, duration_days, transport_type, accommodation_tier, food_preference,
                   travel_month, estimated_total, cost_per_traveller, daily_cost, breakdown_json)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    g.current_user_id,
                    result["destination_id"],
                    result["travellers"],
                    result["duration_days"],
                    result["transport_type"],
                    result["accommodation_tier"],
                    result["food_preference"],
                    result["travel_month"],
                    result["estimated_total"],
                    result["cost_per_traveller"],
                    result["daily_cost"],
                    json.dumps(result["breakdown"]),
                ),
            )
    except Exception:
        pass

    return jsonify(result), 200


@ml_bp.get("/ml/metrics")
def get_ml_metrics():
    ml = MLRegistry.get()
    return jsonify({"metrics": ml.metrics_report}), 200
