"""
CrowdSafe v1.0 — Database Layer
SQLite helper: schema creation, CRUD operations, analytics queries.
"""

import sqlite3
import threading
import time
import uuid
import json
import numpy as np
from contextlib import contextmanager

import config

# Thread-local storage for connections
_local = threading.local()


@contextmanager
def get_db():
    """Get a thread-safe database connection."""
    if not hasattr(_local, "conn") or _local.conn is None:
        _local.conn = sqlite3.connect(config.DATABASE_PATH)
        _local.conn.row_factory = sqlite3.Row
        _local.conn.execute("PRAGMA journal_mode=WAL")
        _local.conn.execute("PRAGMA busy_timeout=5000")
    try:
        yield _local.conn
        _local.conn.commit()
    except Exception:
        _local.conn.rollback()
        raise


def init_db():
    """Create all tables if they don't exist."""
    with get_db() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS zones (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                capacity INTEGER NOT NULL DEFAULT 50,
                warning_pct INTEGER DEFAULT 80,
                critical_pct INTEGER DEFAULT 95,
                line_x1 INTEGER DEFAULT 0,
                line_y1 INTEGER DEFAULT 240,
                line_x2 INTEGER DEFAULT 640,
                line_y2 INTEGER DEFAULT 240,
                normal_x REAL DEFAULT 0.0,
                normal_y REAL DEFAULT -1.0,
                polygon_points TEXT DEFAULT '[]',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS crossings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                zone_id TEXT REFERENCES zones(id),
                direction TEXT CHECK(direction IN ('ENTRY','EXIT')),
                confidence REAL DEFAULT 0.0,
                timestamp REAL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                zone_id TEXT REFERENCES zones(id),
                level TEXT CHECK(level IN ('WARNING','CRITICAL','EMERGENCY')),
                previous_level TEXT,
                occupancy INTEGER,
                capacity INTEGER,
                acknowledged INTEGER DEFAULT 0,
                acknowledged_by TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                acknowledged_at DATETIME
            );

            CREATE TABLE IF NOT EXISTS snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                zone_id TEXT REFERENCES zones(id),
                occupancy INTEGER,
                density_pct REAL,
                entries_total INTEGER DEFAULT 0,
                exits_total INTEGER DEFAULT 0,
                sampled_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS staff (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                role TEXT DEFAULT 'Guard',
                email TEXT DEFAULT '',
                phone TEXT DEFAULT '',
                assigned_zone TEXT REFERENCES zones(id),
                on_duty INTEGER DEFAULT 1,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS heatmap_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                data BLOB NOT NULL,
                width INTEGER,
                height INTEGER,
                sampled_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            -- v2.0 Tables --

            CREATE TABLE IF NOT EXISTS analysis_runs (
                id TEXT PRIMARY KEY,
                video_filename TEXT,
                status TEXT DEFAULT 'running',
                total_frames INTEGER DEFAULT 0,
                started_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                completed_at DATETIME,
                summary_json TEXT
            );

            CREATE TABLE IF NOT EXISTS incidents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                zone_id TEXT REFERENCES zones(id),
                alert_id INTEGER,
                type TEXT DEFAULT 'general',
                description TEXT,
                severity TEXT DEFAULT 'MEDIUM',
                reported_by TEXT DEFAULT 'System',
                status TEXT DEFAULT 'open',
                response_time_seconds REAL,
                screenshot_blob BLOB,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                resolved_at DATETIME
            );

            CREATE TABLE IF NOT EXISTS dwell_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                zone_id TEXT,
                track_id INTEGER,
                entered_at REAL,
                exited_at REAL,
                dwell_seconds REAL
            );

            CREATE TABLE IF NOT EXISTS anomaly_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                zone_id TEXT,
                type TEXT,
                description TEXT,
                track_id INTEGER,
                severity TEXT DEFAULT 'MEDIUM',
                timestamp REAL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS capacity_schedule (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                zone_id TEXT REFERENCES zones(id),
                day_of_week INTEGER,
                start_time TEXT,
                end_time TEXT,
                capacity INTEGER
            );

            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                role TEXT DEFAULT 'viewer',
                pin_hash TEXT NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS cameras (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                source TEXT NOT NULL,
                is_active INTEGER DEFAULT 1,
                assigned_zones_json TEXT DEFAULT '[]',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE INDEX IF NOT EXISTS idx_crossings_zone_ts
                ON crossings(zone_id, timestamp);
            CREATE INDEX IF NOT EXISTS idx_snapshots_zone_ts
                ON snapshots(zone_id, sampled_at);
            CREATE INDEX IF NOT EXISTS idx_alerts_zone
                ON alerts(zone_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_incidents_zone
                ON incidents(zone_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_anomaly_ts
                ON anomaly_events(timestamp);
        """)

        # ── Migrations: add columns that may not exist in older DBs ──
        try:
            db.execute("ALTER TABLE zones ADD COLUMN polygon_points TEXT DEFAULT '[]'")
            print("[DB] Migration: added polygon_points column to zones")
        except sqlite3.OperationalError:
            pass  # Column already exists


# ─── Zone Operations ────────────────────────────────────────

def get_zones():
    """Return all zones as list of dicts."""
    with get_db() as db:
        rows = db.execute("SELECT * FROM zones ORDER BY name").fetchall()
        return [dict(r) for r in rows]


def get_zone(zone_id):
    """Return a single zone by ID."""
    with get_db() as db:
        row = db.execute("SELECT * FROM zones WHERE id = ?", (zone_id,)).fetchone()
        return dict(row) if row else None


def create_zone(name, capacity, warning_pct=80, critical_pct=95,
                line_x1=0, line_y1=240, line_x2=640, line_y2=240,
                normal_x=0.0, normal_y=-1.0):
    """Create a new zone."""
    zone_id = str(uuid.uuid4())[:8]
    with get_db() as db:
        db.execute(
            """INSERT INTO zones (id, name, capacity, warning_pct, critical_pct,
               line_x1, line_y1, line_x2, line_y2, normal_x, normal_y)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (zone_id, name, capacity, warning_pct, critical_pct,
             line_x1, line_y1, line_x2, line_y2, normal_x, normal_y)
        )
    return zone_id


def update_zone(zone_id, **kwargs):
    """Update zone fields."""
    allowed = {"name", "capacity", "warning_pct", "critical_pct",
               "line_x1", "line_y1", "line_x2", "line_y2",
               "normal_x", "normal_y", "polygon_points"}
    fields = {k: v for k, v in kwargs.items() if k in allowed}
    if not fields:
        return
    set_clause = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [zone_id]
    with get_db() as db:
        db.execute(f"UPDATE zones SET {set_clause} WHERE id = ?", values)


def delete_zone(zone_id):
    """Delete a zone and its related data."""
    with get_db() as db:
        db.execute("DELETE FROM crossings WHERE zone_id = ?", (zone_id,))
        db.execute("DELETE FROM alerts WHERE zone_id = ?", (zone_id,))
        db.execute("DELETE FROM snapshots WHERE zone_id = ?", (zone_id,))
        db.execute("UPDATE staff SET assigned_zone = NULL WHERE assigned_zone = ?", (zone_id,))
        db.execute("DELETE FROM zones WHERE id = ?", (zone_id,))


# ─── Crossing Operations ────────────────────────────────────

def record_crossing(zone_id, direction, confidence=0.0, timestamp=None):
    """Record a zone entry/exit event."""
    if timestamp is None:
        timestamp = time.time()
    with get_db() as db:
        db.execute(
            "INSERT INTO crossings (zone_id, direction, confidence, timestamp) VALUES (?, ?, ?, ?)",
            (zone_id, direction, confidence, timestamp)
        )


def get_crossings_since(zone_id, since_timestamp):
    """Get crossings for a zone since a given timestamp."""
    with get_db() as db:
        rows = db.execute(
            "SELECT * FROM crossings WHERE zone_id = ? AND timestamp >= ? ORDER BY timestamp",
            (zone_id, since_timestamp)
        ).fetchall()
        return [dict(r) for r in rows]


def get_hourly_crossings(zone_id=None, hours=24):
    """Get crossing counts grouped by hour."""
    since = time.time() - (hours * 3600)
    query = """
        SELECT
            strftime('%H', datetime(timestamp, 'unixepoch', 'localtime')) as hour,
            COUNT(CASE WHEN direction = 'ENTRY' THEN 1 END) as entries,
            COUNT(CASE WHEN direction = 'EXIT' THEN 1 END) as exits
        FROM crossings
        WHERE timestamp >= ?
    """
    params = [since]
    if zone_id:
        query += " AND zone_id = ?"
        params.append(zone_id)
    query += " GROUP BY hour ORDER BY hour"

    with get_db() as db:
        rows = db.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def get_today_stats():
    """Get today's summary statistics."""
    import datetime
    today_start = datetime.datetime.now().replace(
        hour=0, minute=0, second=0, microsecond=0
    ).timestamp()

    with get_db() as db:
        row = db.execute("""
            SELECT
                COUNT(CASE WHEN direction = 'ENTRY' THEN 1 END) as total_entries,
                COUNT(CASE WHEN direction = 'EXIT' THEN 1 END) as total_exits
            FROM crossings WHERE timestamp >= ?
        """, (today_start,)).fetchone()

        alert_count = db.execute(
            "SELECT COUNT(*) as cnt FROM alerts WHERE created_at >= datetime(?, 'unixepoch', 'localtime')",
            (today_start,)
        ).fetchone()

        return {
            "total_visitors": row["total_entries"] if row else 0,
            "total_exits": row["total_exits"] if row else 0,
            "alerts_triggered": alert_count["cnt"] if alert_count else 0
        }


# ─── Alert Operations ───────────────────────────────────────

def record_alert(zone_id, level, previous_level, occupancy, capacity):
    """Record an alert event."""
    with get_db() as db:
        db.execute(
            """INSERT INTO alerts (zone_id, level, previous_level, occupancy, capacity)
               VALUES (?, ?, ?, ?, ?)""",
            (zone_id, level, previous_level, occupancy, capacity)
        )
        return db.execute("SELECT last_insert_rowid()").fetchone()[0]


def acknowledge_alert(alert_id, staff_name="Staff"):
    """Mark an alert as acknowledged."""
    with get_db() as db:
        db.execute(
            """UPDATE alerts SET acknowledged = 1, acknowledged_by = ?,
               acknowledged_at = CURRENT_TIMESTAMP WHERE id = ?""",
            (staff_name, alert_id)
        )


def get_active_alerts():
    """Get unacknowledged alerts."""
    with get_db() as db:
        rows = db.execute("""
            SELECT a.*, z.name as zone_name
            FROM alerts a JOIN zones z ON a.zone_id = z.id
            WHERE a.acknowledged = 0
            ORDER BY a.created_at DESC
        """).fetchall()
        return [dict(r) for r in rows]


def get_alert_history(limit=50):
    """Get recent alerts including acknowledged ones."""
    with get_db() as db:
        rows = db.execute("""
            SELECT a.*, z.name as zone_name
            FROM alerts a JOIN zones z ON a.zone_id = z.id
            ORDER BY a.created_at DESC LIMIT ?
        """, (limit,)).fetchall()
        return [dict(r) for r in rows]


# ─── Snapshot Operations ─────────────────────────────────────

def save_snapshot(zone_id, occupancy, density_pct, entries_total=0, exits_total=0):
    """Save a periodic occupancy snapshot."""
    with get_db() as db:
        db.execute(
            """INSERT INTO snapshots (zone_id, occupancy, density_pct, entries_total, exits_total)
               VALUES (?, ?, ?, ?, ?)""",
            (zone_id, occupancy, density_pct, entries_total, exits_total)
        )


def get_snapshots(zone_id, hours=8):
    """Get snapshots for a zone over the last N hours."""
    since = time.time() - (hours * 3600)
    with get_db() as db:
        rows = db.execute("""
            SELECT * FROM snapshots
            WHERE zone_id = ? AND sampled_at >= datetime(?, 'unixepoch', 'localtime')
            ORDER BY sampled_at
        """, (zone_id, since)).fetchall()
        return [dict(r) for r in rows]


# ─── Staff Operations ───────────────────────────────────────

def get_all_staff():
    """Return all staff members."""
    with get_db() as db:
        rows = db.execute("""
            SELECT s.*, z.name as zone_name
            FROM staff s LEFT JOIN zones z ON s.assigned_zone = z.id
            ORDER BY s.name
        """).fetchall()
        return [dict(r) for r in rows]


def get_staff_for_zone(zone_id):
    """Get staff assigned to a specific zone."""
    with get_db() as db:
        rows = db.execute(
            "SELECT * FROM staff WHERE assigned_zone = ? AND on_duty = 1 ORDER BY name",
            (zone_id,)
        ).fetchall()
        return [dict(r) for r in rows]


def create_staff(name, role="Guard", email="", phone="", assigned_zone=None):
    """Add a new staff member."""
    staff_id = str(uuid.uuid4())[:8]
    with get_db() as db:
        db.execute(
            """INSERT INTO staff (id, name, role, email, phone, assigned_zone)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (staff_id, name, role, email, phone, assigned_zone)
        )
    return staff_id


def update_staff(staff_id, **kwargs):
    """Update staff fields."""
    allowed = {"name", "role", "email", "phone", "assigned_zone", "on_duty"}
    fields = {k: v for k, v in kwargs.items() if k in allowed}
    if not fields:
        return
    set_clause = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [staff_id]
    with get_db() as db:
        db.execute(f"UPDATE staff SET {set_clause} WHERE id = ?", values)


def delete_staff(staff_id):
    """Remove a staff member."""
    with get_db() as db:
        db.execute("DELETE FROM staff WHERE id = ?", (staff_id,))


# ─── Heatmap Operations ─────────────────────────────────────

def save_heatmap_snapshot(heatmap_array):
    """Save a compressed heatmap snapshot."""
    data = heatmap_array.astype(np.float32).tobytes()
    h, w = heatmap_array.shape
    with get_db() as db:
        db.execute(
            "INSERT INTO heatmap_snapshots (data, width, height) VALUES (?, ?, ?)",
            (data, w, h)
        )


def get_heatmap_snapshots(hours=1):
    """Get heatmap snapshots for the last N hours."""
    since = time.time() - (hours * 3600)
    with get_db() as db:
        rows = db.execute("""
            SELECT * FROM heatmap_snapshots
            WHERE sampled_at >= datetime(?, 'unixepoch', 'localtime')
            ORDER BY sampled_at
        """, (since,)).fetchall()

        results = []
        for row in rows:
            arr = np.frombuffer(row["data"], dtype=np.float32).reshape(row["height"], row["width"])
            results.append({"data": arr, "sampled_at": row["sampled_at"]})
        return results


# ─── Settings Operations ────────────────────────────────────

def get_setting(key, default=None):
    """Get a setting value."""
    with get_db() as db:
        row = db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default


def set_setting(key, value):
    """Set a setting value."""
    with get_db() as db:
        db.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (key, str(value))
        )


def get_all_settings():
    """Get all settings as a dict."""
    with get_db() as db:
        rows = db.execute("SELECT * FROM settings").fetchall()
        return {row["key"]: row["value"] for row in rows}


# ─── Seed Default Data ──────────────────────────────────────

def seed_defaults():
    """Insert default zone if no zones exist."""
    with get_db() as db:
        count = db.execute("SELECT COUNT(*) as cnt FROM zones").fetchone()["cnt"]
        if count == 0:
            mid_y = config.FRAME_HEIGHT // 2
            create_zone(
                name="Main Hall",
                capacity=50,
                line_x1=0, line_y1=mid_y,
                line_x2=config.FRAME_WIDTH, line_y2=mid_y,
                normal_x=0.0, normal_y=-1.0
            )
            print(f"[DB] Created default zone: Main Hall (line: 0,{mid_y} -> {config.FRAME_WIDTH},{mid_y})")


# ─── v2.0: Analysis Run Operations ─────────────────────────

def create_analysis_run(run_id, video_filename, total_frames):
    """Create a new analysis run record."""
    with get_db() as db:
        db.execute(
            "INSERT INTO analysis_runs (id, video_filename, total_frames) VALUES (?, ?, ?)",
            (run_id, video_filename, total_frames)
        )


def complete_analysis_run(run_id, summary_json):
    """Mark an analysis run as complete."""
    with get_db() as db:
        db.execute(
            "UPDATE analysis_runs SET status='completed', completed_at=CURRENT_TIMESTAMP, summary_json=? WHERE id=?",
            (summary_json, run_id)
        )


def get_analysis_runs():
    """Get all analysis runs."""
    with get_db() as db:
        rows = db.execute("SELECT * FROM analysis_runs ORDER BY started_at DESC").fetchall()
        return [dict(r) for r in rows]


def get_analysis_run(run_id):
    """Get a single analysis run."""
    with get_db() as db:
        row = db.execute("SELECT * FROM analysis_runs WHERE id=?", (run_id,)).fetchone()
        return dict(row) if row else None


# ─── v2.0: Incident Operations ──────────────────────────────

def create_incident(zone_id, incident_type, description, severity="MEDIUM",
                    reported_by="System", alert_id=None):
    """Create a new incident."""
    with get_db() as db:
        db.execute(
            """INSERT INTO incidents (zone_id, alert_id, type, description, severity, reported_by)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (zone_id, alert_id, incident_type, description, severity, reported_by)
        )
        return db.execute("SELECT last_insert_rowid()").fetchone()[0]


def get_incidents(status=None, limit=50):
    """Get incidents, optionally filtered by status."""
    query = """SELECT i.*, z.name as zone_name FROM incidents i
               LEFT JOIN zones z ON i.zone_id = z.id"""
    params = []
    if status:
        query += " WHERE i.status = ?"
        params.append(status)
    query += " ORDER BY i.created_at DESC LIMIT ?"
    params.append(limit)
    with get_db() as db:
        rows = db.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def update_incident(incident_id, **kwargs):
    """Update an incident."""
    allowed = {"status", "description", "severity", "response_time_seconds"}
    fields = {k: v for k, v in kwargs.items() if k in allowed}
    if not fields:
        return
    if "status" in fields and fields["status"] == "resolved":
        fields["resolved_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    set_clause = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [incident_id]
    with get_db() as db:
        db.execute(f"UPDATE incidents SET {set_clause} WHERE id = ?", values)


# ─── v2.0: Dwell Record Operations ─────────────────────────

def record_dwell(zone_id, track_id, entered_at, exited_at, dwell_seconds):
    """Record a completed dwell period."""
    with get_db() as db:
        db.execute(
            "INSERT INTO dwell_records (zone_id, track_id, entered_at, exited_at, dwell_seconds) VALUES (?,?,?,?,?)",
            (zone_id, track_id, entered_at, exited_at, dwell_seconds)
        )


def get_dwell_stats(zone_id=None, hours=24):
    """Get dwell time statistics."""
    since = time.time() - (hours * 3600)
    if zone_id:
        query = "SELECT dwell_seconds FROM dwell_records WHERE zone_id=? AND entered_at>=?"
        params = (zone_id, since)
    else:
        query = "SELECT dwell_seconds FROM dwell_records WHERE entered_at>=?"
        params = (since,)
    with get_db() as db:
        rows = db.execute(query, params).fetchall()
        data = [r["dwell_seconds"] for r in rows]
    if not data:
        return {"avg": 0, "min": 0, "max": 0, "count": 0}
    return {
        "avg": round(sum(data) / len(data), 1),
        "min": round(min(data), 1),
        "max": round(max(data), 1),
        "count": len(data)
    }


# ─── v2.0: Anomaly Event Operations ────────────────────────

def record_anomaly(zone_id, anomaly_type, description, track_id=-1, severity="MEDIUM"):
    """Record an anomaly event."""
    with get_db() as db:
        db.execute(
            "INSERT INTO anomaly_events (zone_id, type, description, track_id, severity, timestamp) VALUES (?,?,?,?,?,?)",
            (zone_id, anomaly_type, description, track_id, severity, time.time())
        )


def get_anomaly_events(limit=50):
    """Get recent anomaly events."""
    with get_db() as db:
        rows = db.execute(
            "SELECT * FROM anomaly_events ORDER BY timestamp DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


# ─── v2.0: Capacity Schedule Operations ────────────────────

def set_capacity_schedule(zone_id, day_of_week, start_time, end_time, capacity):
    """Set a capacity schedule entry."""
    with get_db() as db:
        # Remove existing entry for same zone/day/time
        db.execute(
            "DELETE FROM capacity_schedule WHERE zone_id=? AND day_of_week=? AND start_time=?",
            (zone_id, day_of_week, start_time)
        )
        db.execute(
            "INSERT INTO capacity_schedule (zone_id, day_of_week, start_time, end_time, capacity) VALUES (?,?,?,?,?)",
            (zone_id, day_of_week, start_time, end_time, capacity)
        )


def get_capacity_schedule(zone_id):
    """Get capacity schedule for a zone."""
    with get_db() as db:
        rows = db.execute(
            "SELECT * FROM capacity_schedule WHERE zone_id=? ORDER BY day_of_week, start_time",
            (zone_id,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_current_scheduled_capacity(zone_id):
    """Get the capacity override for current day/time, or None."""
    import datetime
    now = datetime.datetime.now()
    day = now.weekday()
    current_time = now.strftime("%H:%M")
    with get_db() as db:
        row = db.execute(
            "SELECT capacity FROM capacity_schedule WHERE zone_id=? AND day_of_week=? AND start_time<=? AND end_time>?",
            (zone_id, day, current_time, current_time)
        ).fetchone()
        return row["capacity"] if row else None


# ─── v2.0: User Operations (RBAC) ──────────────────────────

def create_user(name, role, pin_hash):
    """Create a new user."""
    user_id = str(uuid.uuid4())[:8]
    with get_db() as db:
        db.execute(
            "INSERT INTO users (id, name, role, pin_hash) VALUES (?,?,?,?)",
            (user_id, name, role, pin_hash)
        )
    return user_id


def get_all_users():
    """Get all users (without pin_hash)."""
    with get_db() as db:
        rows = db.execute("SELECT id, name, role, pin_hash, created_at FROM users ORDER BY name").fetchall()
        return [dict(r) for r in rows]


def delete_user(user_id):
    """Delete a user."""
    with get_db() as db:
        db.execute("DELETE FROM users WHERE id=?", (user_id,))


# ─── v2.0: Camera Operations ───────────────────────────────

def create_camera(name, source, assigned_zones=None):
    """Add a new camera source."""
    cam_id = str(uuid.uuid4())[:8]
    zones_json = json.dumps(assigned_zones or [])
    with get_db() as db:
        db.execute(
            "INSERT INTO cameras (id, name, source, assigned_zones_json) VALUES (?,?,?,?)",
            (cam_id, name, source, zones_json)
        )
    return cam_id


def get_cameras():
    """Get all cameras."""
    with get_db() as db:
        rows = db.execute("SELECT * FROM cameras ORDER BY name").fetchall()
        result = []
        for r in rows:
            d = dict(r)
            try:
                d["assigned_zones"] = json.loads(d.get("assigned_zones_json", "[]"))
            except (json.JSONDecodeError, TypeError):
                d["assigned_zones"] = []
            result.append(d)
        return result


def delete_camera(cam_id):
    """Delete a camera."""
    with get_db() as db:
        db.execute("DELETE FROM cameras WHERE id=?", (cam_id,))

