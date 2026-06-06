"""
CrowdSafe v2.0 — Dwell Time Tracker
Tracks how long each person stays within a zone.
"""

import time
from collections import defaultdict

import config


class DwellTracker:
    """Tracks per-person dwell time within zones."""

    def __init__(self, db_module=None):
        self.active_tracks = {}  # track_id -> {"entered_at": ..., "zone_id": ...}
        self.dwell_stats = defaultdict(list)  # zone_id -> list of dwell_seconds
        self.db = db_module
        self.loitering_alerts = set()  # track_ids already alerted

    def update(self, detections, zone_configs):
        """
        Update dwell tracking for all detected people.
        Returns list of loitering events.
        """
        events = []
        now = time.time()
        active_ids = set()

        for det in detections:
            tid = det.get("track_id", -1)
            foot = det.get("foot")
            if tid < 0 or foot is None:
                continue

            active_ids.add(tid)

            # Determine which zone the person is in
            zone_id = self._point_in_zone(foot, zone_configs)

            if tid in self.active_tracks:
                entry = self.active_tracks[tid]
                dwell = now - entry["entered_at"]

                # Zone changed — record exit from old zone
                if zone_id != entry["zone_id"]:
                    self._record_exit(tid, entry, now)
                    if zone_id:
                        self.active_tracks[tid] = {"entered_at": now, "zone_id": zone_id}
                    else:
                        del self.active_tracks[tid]

                # Loitering check
                elif (dwell > config.DWELL_TIME_ALERT_SECONDS
                      and tid not in self.loitering_alerts):
                    self.loitering_alerts.add(tid)
                    events.append({
                        "type": "anomaly",
                        "anomaly_type": "LOITERING",
                        "track_id": tid,
                        "zone_id": zone_id,
                        "dwell_seconds": round(dwell, 1),
                        "description": f"Person #{tid} loitering for {int(dwell)}s",
                        "severity": "MEDIUM",
                        "timestamp": now
                    })
            else:
                if zone_id:
                    self.active_tracks[tid] = {"entered_at": now, "zone_id": zone_id}

        # Handle exits (tracks that disappeared)
        gone = set(self.active_tracks.keys()) - active_ids
        for tid in gone:
            entry = self.active_tracks.pop(tid)
            self._record_exit(tid, entry, now)
            self.loitering_alerts.discard(tid)

        return events

    def _record_exit(self, track_id, entry, exit_time):
        """Record a completed dwell period."""
        dwell = exit_time - entry["entered_at"]
        zone_id = entry["zone_id"]

        if dwell < 1:  # ignore very short stays
            return

        self.dwell_stats[zone_id].append(dwell)
        # Keep last 500 readings per zone
        if len(self.dwell_stats[zone_id]) > 500:
            self.dwell_stats[zone_id] = self.dwell_stats[zone_id][-500:]

        if self.db:
            try:
                self.db.record_dwell(zone_id, track_id, entry["entered_at"], exit_time, dwell)
            except Exception:
                pass

    def _point_in_zone(self, point, zone_configs):
        """Simple check: assign point to the nearest zone line."""
        if not zone_configs:
            return None

        # Use first zone as default (multi-zone uses line proximity)
        best_zone = None
        best_dist = float("inf")

        for zone in zone_configs:
            lx1, ly1 = zone["line_x1"], zone["line_y1"]
            lx2, ly2 = zone["line_x2"], zone["line_y2"]
            # Distance from point to line segment
            dist = self._point_line_dist(point, (lx1, ly1), (lx2, ly2))
            if dist < best_dist:
                best_dist = dist
                best_zone = zone["id"]

        return best_zone

    @staticmethod
    def _point_line_dist(point, line_start, line_end):
        """Perpendicular distance from point to line segment."""
        px, py = point
        x1, y1 = line_start
        x2, y2 = line_end
        dx, dy = x2 - x1, y2 - y1
        if dx == 0 and dy == 0:
            return ((px - x1)**2 + (py - y1)**2) ** 0.5
        t = max(0, min(1, ((px - x1)*dx + (py - y1)*dy) / (dx*dx + dy*dy)))
        proj_x = x1 + t * dx
        proj_y = y1 + t * dy
        return ((px - proj_x)**2 + (py - proj_y)**2) ** 0.5

    def get_stats(self, zone_id=None):
        """Get dwell time statistics."""
        if zone_id:
            data = self.dwell_stats.get(zone_id, [])
        else:
            data = [d for dlist in self.dwell_stats.values() for d in dlist]

        if not data:
            return {"avg": 0, "min": 0, "max": 0, "count": 0, "histogram": []}

        return {
            "avg": round(sum(data) / len(data), 1),
            "min": round(min(data), 1),
            "max": round(max(data), 1),
            "count": len(data),
            "histogram": self._build_histogram(data)
        }

    @staticmethod
    def _build_histogram(data, bins=10):
        """Build a simple histogram for UI display."""
        if not data:
            return []
        mn, mx = min(data), max(data)
        if mx == mn:
            return [{"range": f"{int(mn)}s", "count": len(data)}]
        step = (mx - mn) / bins
        result = []
        for i in range(bins):
            lo = mn + i * step
            hi = lo + step
            count = sum(1 for d in data if lo <= d < hi)
            result.append({"range": f"{int(lo)}-{int(hi)}s", "count": count})
        return result
