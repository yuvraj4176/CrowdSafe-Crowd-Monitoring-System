"""
CrowdSafe v1.0 — Occupancy Engine
Maintains per-zone occupancy counters. Handles drift correction.
"""

import time
import threading
import json

import config
import database as db


class OccupancyEngine:
    """
    Maintains live occupancy state for all zones.
    Thread-safe counter with drift correction.
    """

    def __init__(self):
        self.zones = {}  # zone_id -> zone state dict
        self.lock = threading.Lock()
        self.last_snapshot_time = time.time()
        self._load_zones()

    def _load_zones(self):
        """Load zones from database and initialize counters."""
        zones = db.get_zones()
        with self.lock:
            for zone in zones:
                try:
                    poly_pts = json.loads(zone.get("polygon_points", "[]"))
                except Exception:
                    poly_pts = []

                self.zones[zone["id"]] = {
                    "id": zone["id"],
                    "name": zone["name"],
                    "capacity": zone["capacity"],
                    "warning_pct": zone["warning_pct"],
                    "critical_pct": zone["critical_pct"],
                    "occupancy": 0,
                    "entries": 0,
                    "exits": 0,
                    "density_pct": 0.0,
                    "trend": "stable",
                    "trend_history": [],
                    "last_updated": time.time(),
                    "line_x1": zone["line_x1"],
                    "line_y1": zone["line_y1"],
                    "line_x2": zone["line_x2"],
                    "line_y2": zone["line_y2"],
                    "normal_x": zone["normal_x"],
                    "normal_y": zone["normal_y"],
                    "polygon_points": poly_pts,
                }
        print(f"[Occupancy] Loaded {len(self.zones)} zones")

    def reload_zones(self):
        """Reload zone configs from database (called after settings change)."""
        zones = db.get_zones()
        with self.lock:
            existing_ids = set(self.zones.keys())
            new_ids = {z["id"] for z in zones}

            # Remove deleted zones
            for zid in existing_ids - new_ids:
                del self.zones[zid]

            # Add/update zones
            for zone in zones:
                try:
                    poly_pts = json.loads(zone.get("polygon_points", "[]"))
                except Exception:
                    poly_pts = []

                if zone["id"] in self.zones:
                    # Update config but keep counters
                    self.zones[zone["id"]].update({
                        "name": zone["name"],
                        "capacity": zone["capacity"],
                        "warning_pct": zone["warning_pct"],
                        "critical_pct": zone["critical_pct"],
                        "line_x1": zone["line_x1"],
                        "line_y1": zone["line_y1"],
                        "line_x2": zone["line_x2"],
                        "line_y2": zone["line_y2"],
                        "normal_x": zone["normal_x"],
                        "normal_y": zone["normal_y"],
                        "polygon_points": poly_pts,
                    })
                    self._recalc_density(zone["id"])
                else:
                    # New zone
                    self.zones[zone["id"]] = {
                        "id": zone["id"],
                        "name": zone["name"],
                        "capacity": zone["capacity"],
                        "warning_pct": zone["warning_pct"],
                        "critical_pct": zone["critical_pct"],
                        "occupancy": 0,
                        "entries": 0,
                        "exits": 0,
                        "density_pct": 0.0,
                        "trend": "stable",
                        "trend_history": [],
                        "last_updated": time.time(),
                        "line_x1": zone["line_x1"],
                        "line_y1": zone["line_y1"],
                        "line_x2": zone["line_x2"],
                        "line_y2": zone["line_y2"],
                        "normal_x": zone["normal_x"],
                        "normal_y": zone["normal_y"],
                        "polygon_points": poly_pts,
                    }

    def process_crossing(self, zone_id, direction, confidence=0.0):
        """
        Process a single crossing event. Updates occupancy counter.

        Returns:
            dict: Updated zone state, or None if zone not found
        """
        with self.lock:
            zone = self.zones.get(zone_id)
            if zone is None:
                return None

            if direction == "ENTRY":
                zone["occupancy"] += 1
                zone["entries"] += 1
            elif direction == "EXIT":
                zone["occupancy"] = max(0, zone["occupancy"] - 1)
                zone["exits"] += 1

            self._recalc_density(zone_id)
            zone["last_updated"] = time.time()

            # Record to database
            db.record_crossing(zone_id, direction, confidence, time.time())

            return dict(zone)

    def _recalc_density(self, zone_id):
        """Recalculate density percentage and trend."""
        zone = self.zones[zone_id]
        if zone["capacity"] > 0:
            zone["density_pct"] = round(
                (zone["occupancy"] / zone["capacity"]) * 100, 1
            )
        else:
            zone["density_pct"] = 0.0

        # Track trend (last 10 readings)
        zone["trend_history"].append(zone["occupancy"])
        if len(zone["trend_history"]) > 10:
            zone["trend_history"] = zone["trend_history"][-10:]

        if len(zone["trend_history"]) >= 3:
            recent = zone["trend_history"][-3:]
            if recent[-1] > recent[0] + 1:
                zone["trend"] = "rising"
            elif recent[-1] < recent[0] - 1:
                zone["trend"] = "falling"
            else:
                zone["trend"] = "stable"

    def correct_drift(self, zone_id, actual_count):
        """
        Apply drift correction from a snapshot head count.
        Only corrects if difference exceeds threshold.
        """
        with self.lock:
            zone = self.zones.get(zone_id)
            if zone is None:
                return

            current = zone["occupancy"]
            diff_pct = abs(current - actual_count) / max(current, 1)

            if diff_pct > config.DRIFT_CORRECTION_THRESHOLD:
                print(f"[Drift] {zone['name']}: correcting {current} → {actual_count}")
                zone["occupancy"] = actual_count
                self._recalc_density(zone_id)

    def override_occupancy(self, zone_id, new_count):
        """Manual occupancy override by staff."""
        with self.lock:
            zone = self.zones.get(zone_id)
            if zone is None:
                return
            zone["occupancy"] = max(0, new_count)
            self._recalc_density(zone_id)
            zone["last_updated"] = time.time()

    def update_polygon_occupancy(self, zone_id, count):
        """Update occupancy instantaneously based on polygon counts, if changed."""
        with self.lock:
            zone = self.zones.get(zone_id)
            if zone is None:
                return False
            if zone["occupancy"] != count:
                zone["occupancy"] = max(0, count)
                self._recalc_density(zone_id)
                zone["last_updated"] = time.time()
                return True
            return False

    def get_zone_state(self, zone_id):
        """Get current state of a zone."""
        with self.lock:
            zone = self.zones.get(zone_id)
            return dict(zone) if zone else None

    def get_all_states(self):
        """Get all zone states."""
        with self.lock:
            return {zid: dict(z) for zid, z in self.zones.items()}

    def get_zone_configs(self):
        """Get zone configs for line-crossing (used by detection thread)."""
        with self.lock:
            return [
                {
                    "id": z["id"],
                    "line_x1": z["line_x1"],
                    "line_y1": z["line_y1"],
                    "line_x2": z["line_x2"],
                    "line_y2": z["line_y2"],
                    "normal_x": z["normal_x"],
                    "normal_y": z["normal_y"],
                    "polygon_points": z.get("polygon_points", []),
                }
                for z in self.zones.values()
            ]

    def save_snapshots(self):
        """Save periodic occupancy snapshots for analytics."""
        with self.lock:
            for zone in self.zones.values():
                db.save_snapshot(
                    zone["id"],
                    zone["occupancy"],
                    zone["density_pct"],
                    zone["entries"],
                    zone["exits"]
                )
        self.last_snapshot_time = time.time()

    def get_total_occupancy(self):
        """Get total people across all zones."""
        with self.lock:
            return sum(z["occupancy"] for z in self.zones.values())

    def get_peak_occupancy(self):
        """Get peak occupancy from today's snapshots."""
        stats = db.get_today_stats()
        return stats.get("total_visitors", 0)
