"""Trip Expense Tracker Endpoints with Category Breakdown and Predicted vs Actual Analytics."""

from flask import Blueprint, g, jsonify, request

from app.db import db_cursor
from app.middleware.auth import auth_required

expenses_bp = Blueprint("expenses", __name__, url_prefix="/api/expenses")
VALID_CATS = {"Transportation", "Accommodation", "Food", "Activities", "Shopping", "Other"}


@expenses_bp.get("")
@auth_required
def list_expenses():
    trip_id = request.args.get("trip_id", type=int)
    with db_cursor() as cur:
        if trip_id:
            cur.execute(
                """
                SELECT e.*, t.title AS trip_title, t.estimated_budget
                FROM expenses e
                JOIN trips t ON t.id = e.trip_id
                WHERE e.user_id = %s AND e.trip_id = %s
                ORDER BY e.expense_date DESC, e.id DESC
                """,
                (g.current_user_id, trip_id),
            )
        else:
            cur.execute(
                """
                SELECT e.*, t.title AS trip_title, t.estimated_budget
                FROM expenses e
                JOIN trips t ON t.id = e.trip_id
                WHERE e.user_id = %s
                ORDER BY e.expense_date DESC, e.id DESC
                """,
                (g.current_user_id,),
            )
        rows = cur.fetchall()
        for r in rows:
            r["amount"] = float(r["amount"])

        # Summary analytics
        by_category = {c: 0.0 for c in VALID_CATS}
        by_date = {}
        for r in rows:
            by_category[r["category"]] = round(by_category.get(r["category"], 0.0) + r["amount"], 2)
            dt = str(r["expense_date"])
            by_date[dt] = round(by_date.get(dt, 0.0) + r["amount"], 2)

        total_spent = round(sum(r["amount"] for r in rows), 2)
        est_budget = 0.0
        if trip_id:
            cur.execute("SELECT estimated_budget FROM trips WHERE id = %s AND user_id = %s", (trip_id, g.current_user_id))
            tr = cur.fetchone()
            est_budget = float(tr["estimated_budget"]) if tr else 0.0
        else:
            cur.execute("SELECT COALESCE(SUM(estimated_budget), 0) AS total FROM trips WHERE user_id = %s", (g.current_user_id,))
            tr = cur.fetchone()
            est_budget = float(tr["total"]) if tr else 0.0

    return jsonify({
        "expenses": rows,
        "summary": {
            "total_spent": total_spent,
            "estimated_budget": est_budget,
            "remaining_balance": round(est_budget - total_spent, 2),
            "by_category": [{"category": k, "amount": v} for k, v in by_category.items() if v > 0],
            "daily_spending": [{"date": k, "amount": v} for k, v in sorted(by_date.items())],
        },
    }), 200


@expenses_bp.post("")
@auth_required
def add_expense():
    data = request.get_json(silent=True) or {}
    trip_id = data.get("trip_id")
    category = data.get("category")
    amount = data.get("amount")
    expense_date = data.get("expense_date")
    description = (data.get("description") or "").strip()

    if not trip_id or category not in VALID_CATS or not amount or not expense_date:
        return jsonify({"error": "trip_id, valid category, amount, and expense_date are required."}), 400
    if float(amount) <= 0:
        return jsonify({"error": "Amount must be greater than zero."}), 400

    with db_cursor(commit=True) as cur:
        cur.execute("SELECT id FROM trips WHERE id = %s AND user_id = %s", (int(trip_id), g.current_user_id))
        if not cur.fetchone():
            return jsonify({"error": "Trip not found."}), 404

        cur.execute(
            """
            INSERT INTO expenses (trip_id, user_id, category, amount, expense_date, description)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (int(trip_id), g.current_user_id, category, float(amount), expense_date, description[:255] or category),
        )
        exp_id = cur.lastrowid
        cur.execute("SELECT * FROM expenses WHERE id = %s", (exp_id,))
        exp = cur.fetchone()
        exp["amount"] = float(exp["amount"])
    return jsonify({"expense": exp}), 201


@expenses_bp.put("/<int:expense_id>")
@auth_required
def update_expense(expense_id):
    data = request.get_json(silent=True) or {}
    category = data.get("category")
    if category and category not in VALID_CATS:
        return jsonify({"error": "Invalid expense category."}), 400

    with db_cursor(commit=True) as cur:
        cur.execute("SELECT id FROM expenses WHERE id = %s AND user_id = %s", (expense_id, g.current_user_id))
        if not cur.fetchone():
            return jsonify({"error": "Expense not found."}), 404

        cur.execute(
            """
            UPDATE expenses
            SET category = COALESCE(%s, category),
                amount = COALESCE(%s, amount),
                expense_date = COALESCE(%s, expense_date),
                description = COALESCE(%s, description)
            WHERE id = %s AND user_id = %s
            """,
            (
                category,
                float(data["amount"]) if data.get("amount") is not None else None,
                data.get("expense_date"),
                data.get("description"),
                expense_id,
                g.current_user_id,
            ),
        )
        cur.execute("SELECT * FROM expenses WHERE id = %s", (expense_id,))
        exp = cur.fetchone()
        exp["amount"] = float(exp["amount"])
    return jsonify({"expense": exp}), 200


@expenses_bp.delete("/<int:expense_id>")
@auth_required
def delete_expense(expense_id):
    with db_cursor(commit=True) as cur:
        cur.execute("DELETE FROM expenses WHERE id = %s AND user_id = %s", (expense_id, g.current_user_id))
        if cur.rowcount == 0:
            return jsonify({"error": "Expense not found."}), 404
    return jsonify({"message": "Expense deleted."}), 200
