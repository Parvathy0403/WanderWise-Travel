"""Database connection manager supporting MySQL (primary) with automatic local SQLite fallback."""

from contextlib import contextmanager
import csv
import json
import os
import sqlite3
import sys

import pymysql
from pymysql.cursors import DictCursor

from config.settings import Config

_SQLITE_READY = False

SQLITE_SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  profile_photo TEXT,
  preferred_language TEXT NOT NULL DEFAULT 'en',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS user_preferences (
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  interests TEXT,
  preferred_categories TEXT,
  preferred_regions TEXT,
  min_budget INTEGER NOT NULL DEFAULT 5000,
  max_budget INTEGER NOT NULL DEFAULT 45000,
  preferred_duration INTEGER NOT NULL DEFAULT 5,
  preferred_travel_style TEXT NOT NULL DEFAULT 'Balanced Explorer',
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS destination_categories (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  slug TEXT NOT NULL UNIQUE,
  description TEXT NOT NULL,
  icon TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS destinations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  slug TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  state TEXT NOT NULL,
  region TEXT NOT NULL,
  category_id INTEGER NOT NULL REFERENCES destination_categories(id),
  category_name TEXT NOT NULL,
  tagline TEXT NOT NULL,
  description TEXT NOT NULL,
  highlights TEXT NOT NULL,
  activities TEXT NOT NULL,
  best_months TEXT NOT NULL,
  peak_months TEXT NOT NULL,
  avoid_months TEXT NOT NULL,
  avg_daily_budget INTEGER NOT NULL,
  avg_duration_days INTEGER NOT NULL DEFAULT 4,
  latitude REAL NOT NULL,
  longitude REAL NOT NULL,
  image_url TEXT NOT NULL,
  gallery_urls TEXT NOT NULL,
  local_travel_info TEXT NOT NULL,
  nearest_airport TEXT NOT NULL,
  nearest_railway TEXT NOT NULL,
  elevation_m INTEGER NOT NULL DEFAULT 100,
  popularity_score INTEGER NOT NULL DEFAULT 80,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS attractions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  destination_id INTEGER NOT NULL REFERENCES destinations(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  category TEXT NOT NULL,
  description TEXT NOT NULL,
  estimated_hours REAL NOT NULL DEFAULT 2.0,
  entry_fee INTEGER NOT NULL DEFAULT 0,
  latitude REAL NOT NULL,
  longitude REAL NOT NULL,
  best_time_of_day TEXT NOT NULL DEFAULT 'Morning',
  sequence_order INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS historical_weather (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  destination_id INTEGER NOT NULL REFERENCES destinations(id) ON DELETE CASCADE,
  month INTEGER NOT NULL,
  avg_temp_c REAL NOT NULL,
  min_temp_c REAL NOT NULL,
  max_temp_c REAL NOT NULL,
  avg_rainfall_mm REAL NOT NULL,
  humidity_pct INTEGER NOT NULL,
  sunny_days INTEGER NOT NULL DEFAULT 18,
  suitability_label TEXT NOT NULL,
  seasonal_notes TEXT NOT NULL,
  UNIQUE(destination_id, month)
);
CREATE TABLE IF NOT EXISTS seasonal_predictions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  destination_id INTEGER NOT NULL REFERENCES destinations(id) ON DELETE CASCADE,
  travel_month INTEGER NOT NULL,
  travel_year INTEGER,
  predicted_suitability TEXT NOT NULL,
  confidence_score REAL NOT NULL,
  avg_temp_c REAL NOT NULL,
  avg_rainfall_mm REAL NOT NULL,
  humidity_pct INTEGER NOT NULL,
  model_version TEXT NOT NULL DEFAULT 'rf-seasonsmart-v1',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS budget_predictions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  destination_id INTEGER NOT NULL REFERENCES destinations(id) ON DELETE CASCADE,
  travellers INTEGER NOT NULL,
  duration_days INTEGER NOT NULL,
  transport_type TEXT NOT NULL,
  accommodation_tier TEXT NOT NULL,
  food_preference TEXT NOT NULL,
  travel_month INTEGER NOT NULL,
  estimated_total INTEGER NOT NULL,
  cost_per_traveller INTEGER NOT NULL,
  daily_cost INTEGER NOT NULL,
  breakdown_json TEXT NOT NULL,
  model_version TEXT NOT NULL DEFAULT 'rf-budget-v1',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS trips (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  destination_id INTEGER NOT NULL REFERENCES destinations(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  start_date TEXT,
  end_date TEXT,
  duration_days INTEGER NOT NULL DEFAULT 4,
  travellers INTEGER NOT NULL DEFAULT 2,
  status TEXT NOT NULL DEFAULT 'Planned',
  estimated_budget INTEGER NOT NULL DEFAULT 0,
  notes TEXT,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS itineraries (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  trip_id INTEGER REFERENCES trips(id) ON DELETE SET NULL,
  user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
  destination_id INTEGER NOT NULL REFERENCES destinations(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  start_date TEXT,
  num_days INTEGER NOT NULL,
  travellers INTEGER NOT NULL DEFAULT 2,
  activity_level TEXT NOT NULL DEFAULT 'Balanced',
  daily_budget INTEGER NOT NULL DEFAULT 3000,
  interests TEXT,
  source_mode TEXT NOT NULL DEFAULT 'rule-based',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS itinerary_activities (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  itinerary_id INTEGER NOT NULL REFERENCES itineraries(id) ON DELETE CASCADE,
  day_number INTEGER NOT NULL,
  time_slot TEXT NOT NULL,
  attraction_id INTEGER REFERENCES attractions(id) ON DELETE SET NULL,
  title TEXT NOT NULL,
  description TEXT NOT NULL,
  location_name TEXT NOT NULL,
  latitude REAL,
  longitude REAL,
  duration_hours REAL NOT NULL DEFAULT 2.5,
  estimated_cost INTEGER NOT NULL DEFAULT 0,
  sort_order INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS expenses (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  category TEXT NOT NULL,
  amount REAL NOT NULL,
  expense_date TEXT NOT NULL,
  description TEXT NOT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS wishlist (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  destination_id INTEGER NOT NULL REFERENCES destinations(id) ON DELETE CASCADE,
  notes TEXT,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(user_id, destination_id)
);
CREATE TABLE IF NOT EXISTS reviews (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  destination_id INTEGER NOT NULL REFERENCES destinations(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  rating INTEGER NOT NULL,
  title TEXT NOT NULL,
  comment TEXT NOT NULL,
  sentiment_label TEXT NOT NULL DEFAULT 'Positive',
  sentiment_score REAL NOT NULL DEFAULT 0.750,
  visit_month INTEGER,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS travel_companion_posts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  destination_id INTEGER NOT NULL REFERENCES destinations(id) ON DELETE CASCADE,
  planned_month INTEGER NOT NULL,
  preferred_activities TEXT NOT NULL,
  approx_budget INTEGER NOT NULL,
  available_slots INTEGER NOT NULL DEFAULT 2,
  description TEXT NOT NULL,
  privacy_level TEXT NOT NULL DEFAULT 'MembersOnly',
  status TEXT NOT NULL DEFAULT 'Open',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS companion_interests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  post_id INTEGER NOT NULL REFERENCES travel_companion_posts(id) ON DELETE CASCADE,
  interested_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  message TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'Pending',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(post_id, interested_user_id)
);
CREATE TABLE IF NOT EXISTS crowd_estimates (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  destination_id INTEGER NOT NULL REFERENCES destinations(id) ON DELETE CASCADE,
  month INTEGER NOT NULL,
  crowd_level TEXT NOT NULL,
  crowd_index INTEGER NOT NULL,
  estimation_method TEXT NOT NULL DEFAULT 'Historical Seasonal & Holiday Model',
  seasonal_context TEXT NOT NULL,
  UNIQUE(destination_id, month)
);
"""


def _ensure_sqlite_seeded():
    global _SQLITE_READY
    if _SQLITE_READY:
        return
    conn = sqlite3.connect(Config.SQLITE_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(SQLITE_SCHEMA)
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM destinations")
    count = cur.fetchone()[0]
    if count == 0:
        if Config.ML_DIR not in sys.path:
            sys.path.insert(0, Config.ML_DIR)
        from datasets.destinations_catalog import CATEGORIES, DESTINATIONS

        for c in CATEGORIES:
            cur.execute(
                "INSERT OR IGNORE INTO destination_categories (id, name, slug, description, icon) VALUES (?, ?, ?, ?, ?)",
                (c["id"], c["name"], c["slug"], c["description"], c["icon"]),
            )
        attr_id = 1
        for d in DESTINATIONS:
            cur.execute(
                """INSERT INTO destinations
                   (id, slug, name, state, region, category_id, category_name, tagline, description, highlights,
                    activities, best_months, peak_months, avoid_months, avg_daily_budget, avg_duration_days,
                    latitude, longitude, image_url, gallery_urls, local_travel_info, nearest_airport, nearest_railway,
                    elevation_m, popularity_score)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    d["id"], d["slug"], d["name"], d["state"], d["region"], d["category_id"], d["category_name"],
                    d["tagline"], d["description"], d["highlights"], json.dumps(d["activities"]),
                    json.dumps(d["best_months"]), json.dumps(d["peak_months"]), json.dumps(d["avoid_months"]),
                    d["avg_daily_budget"], d["avg_duration_days"], d["latitude"], d["longitude"], d["image_url"],
                    json.dumps(d["gallery_urls"]), d["local_travel_info"], d["nearest_airport"],
                    d["nearest_railway"], d["elevation_m"], d["popularity_score"],
                ),
            )
            for a in d["attractions"]:
                cur.execute(
                    """INSERT INTO attractions
                       (id, destination_id, name, category, description, estimated_hours, entry_fee, latitude, longitude, best_time_of_day, sequence_order)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (attr_id, d["id"], a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7], a[8]),
                )
                attr_id += 1

        w_path = os.path.join(Config.ML_DIR, "datasets", "historical_weather_summary.csv")
        if os.path.exists(w_path):
            with open(w_path, "r", encoding="utf-8") as f:
                for w in csv.DictReader(f):
                    cur.execute(
                        """INSERT INTO historical_weather
                           (destination_id, month, avg_temp_c, min_temp_c, max_temp_c, avg_rainfall_mm, humidity_pct, sunny_days, suitability_label, seasonal_notes)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            int(w["destination_id"]), int(w["month"]), float(w["avg_temp_c"]), float(w["min_temp_c"]),
                            float(w["max_temp_c"]), float(w["avg_rainfall_mm"]), int(w["humidity_pct"]),
                            int(w["sunny_days"]), w["suitability_label"], w["seasonal_notes"],
                        ),
                    )

        c_path = os.path.join(Config.ML_DIR, "datasets", "crowd_estimates.csv")
        if os.path.exists(c_path):
            with open(c_path, "r", encoding="utf-8") as f:
                for cr in csv.DictReader(f):
                    cur.execute(
                        """INSERT INTO crowd_estimates
                           (destination_id, month, crowd_level, crowd_index, estimation_method, seasonal_context)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (
                            int(cr["destination_id"]), int(cr["month"]), cr["crowd_level"],
                            int(cr["crowd_index"]), cr["estimation_method"], cr["seasonal_context"],
                        ),
                    )
        conn.commit()
    conn.close()
    _SQLITE_READY = True


class _SQLiteCursorWrapper:
    def __init__(self, cur):
        self._cur = cur

    def execute(self, sql, params=()):
        q = sql.replace("%s", "?")
        return self._cur.execute(q, params or ())

    def fetchone(self):
        row = self._cur.fetchone()
        return dict(row) if row is not None else None

    def fetchall(self):
        return [dict(r) for r in self._cur.fetchall()]

    @property
    def lastrowid(self):
        return self._cur.lastrowid

    @property
    def rowcount(self):
        return self._cur.rowcount


def _mysql_connect():
    return pymysql.connect(
        host=Config.DB_HOST,
        port=Config.DB_PORT,
        user=Config.DB_USER,
        password=Config.DB_PASSWORD,
        database=Config.DB_NAME,
        charset="utf8mb4",
        cursorclass=DictCursor,
        autocommit=False,
        connect_timeout=2,
    )


def get_connection():
    if Config.DB_ENGINE == "sqlite":
        _ensure_sqlite_seeded()
        conn = sqlite3.connect(Config.SQLITE_PATH)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn, True
    if Config.DB_ENGINE == "mysql":
        return _mysql_connect(), False

    # DB_ENGINE == 'auto': Try MySQL first, fall back to seeded SQLite if MySQL credentials/DB aren't ready
    try:
        return _mysql_connect(), False
    except pymysql.err.MySQLError:
        _ensure_sqlite_seeded()
        conn = sqlite3.connect(Config.SQLITE_PATH)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn, True


@contextmanager
def db_cursor(commit=False):
    conn, is_sqlite = get_connection()
    try:
        if is_sqlite:
            cur = _SQLiteCursorWrapper(conn.cursor())
            yield cur
            if commit:
                conn.commit()
        else:
            with conn.cursor() as cur:
                yield cur
            if commit:
                conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def parse_json_fields(row: dict, fields: list[str]) -> dict:
    if not row:
        return row
    for f in fields:
        val = row.get(f)
        if isinstance(val, (str, bytes)):
            try:
                row[f] = json.loads(val)
            except Exception:
                pass
    return row
