"""WanderWise Flask Application Factory."""

import os
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
import pymysql

from config.settings import Config
from app.routes.assistant import assistant_bp
from app.routes.auth import auth_bp
from app.routes.companions import companions_bp
from app.routes.destinations import dest_bp
from app.routes.expenses import expenses_bp
from app.routes.itinerary import itin_bp
from app.routes.ml_routes import ml_bp
from app.routes.reviews import reviews_bp
from app.routes.trips import trips_bp
from app.routes.weather_crowd import wc_bp
from app.routes.wishlist import wishlist_bp
from app.services.ml_service import MLRegistry

FRONTEND_DIST_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "dist")
)


def create_app():
    has_dist = os.path.isdir(FRONTEND_DIST_DIR)
    app = Flask(
        __name__,
        static_folder=FRONTEND_DIST_DIR if has_dist else None,
        static_url_path="" if has_dist else None,
    )
    app.config.from_object(Config)
    CORS(app, resources={r"/api/*": {"origins": Config.CORS_ORIGINS}}, supports_credentials=True)

    # Preload trained Joblib ML models at startup
    MLRegistry.get()

    for bp in (
        auth_bp,
        dest_bp,
        ml_bp,
        wc_bp,
        itin_bp,
        trips_bp,
        expenses_bp,
        wishlist_bp,
        reviews_bp,
        companions_bp,
        assistant_bp,
    ):
        app.register_blueprint(bp)

    @app.get("/api/health")
    def health():
        return jsonify({"status": "ok", "service": "WanderWise API"}), 200

    if has_dist:
        @app.get("/")
        def serve_index():
            return send_from_directory(FRONTEND_DIST_DIR, "index.html")

        @app.get("/<path:path>")
        def serve_spa(path):
            if path.startswith("api/"):
                return jsonify({"error": "API endpoint not found."}), 404
            candidate = os.path.join(FRONTEND_DIST_DIR, path)
            if os.path.isfile(candidate):
                return send_from_directory(FRONTEND_DIST_DIR, path)
            return send_from_directory(FRONTEND_DIST_DIR, "index.html")

    @app.errorhandler(404)
    def not_found(_e):
        if has_dist and not request.path.startswith("/api/"):
            return send_from_directory(FRONTEND_DIST_DIR, "index.html")
        return jsonify({"error": "Resource not found."}), 404

    @app.errorhandler(pymysql.err.MySQLError)
    def mysql_error(e):
        return jsonify({
            "error": "MySQL database is not connected yet. Set your MySQL password in wanderwise/backend/.env and import database/schema.sql + database/seed.sql.",
            "detail": str(e),
        }), 503

    @app.errorhandler(500)
    def server_error(e):
        return jsonify({"error": "Internal server error.", "detail": str(e)}), 500

    return app
