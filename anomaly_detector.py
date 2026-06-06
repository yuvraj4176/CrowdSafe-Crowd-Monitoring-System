"""
CrowdSafe v2.0 — Anomaly Detector
Detects unusual behaviors: running, fallen person, crowd scatter.
"""

import time
import math
from collections import defaultdict

import config


class AnomalyDetector:
    """Detects behavioral anomalies from tracker velocity data."""

    def __init__(self, event_callback=None):
        self.event_callback = event_callback
        self.track_speeds = defaultdict(list)  # track_id -> recent speeds
        self.anomaly_cooldown = {}  # (track_id, type) -> last_alert_time
        self.recent_anomalies = []  # last 100 anomalies

    def update(self, detections):
        """
        Analyze detections for anomalies.
        Returns list of anomaly events.
        """
        anomalies = []
        now = time.time()
        speeds = []

        for det in detections:
            tid = det.get("track_id", -1)
            prev = det.get("prev_center")
            curr = det.get("center")
            bbox = det.get("bbox")

            if prev is None or curr is None or bbox is None:
                continue

            # Calculate speed (pixels/frame)
            dx = curr[0] - prev[0]
            dy = curr[1] - prev[1]
            speed = math.sqrt(dx * dx + dy * dy)
            self.track_speeds[tid].append(speed)
            if len(self.track_speeds[tid]) > 10:
                self.track_speeds[tid] = self.track_speeds[tid][-10:]
            speeds.append((tid, speed, dx, dy))

            # Check: Running
            if speed > config.ANOMALY_SPEED_THRESHOLD:
                a = self._fire_anomaly(tid, "RUNNING", now,
                    f"Person #{tid} running (speed: {speed:.1f} px/frame)")
                if a:
                    anomalies.append(a)

            # Check: Fallen (bbox wider than tall)
            bw = bbox[2] - bbox[0]
            bh = bbox[3] - bbox[1]
            if bh > 0 and bw / bh > config.ANOMALY_FALLEN_RATIO:
                a = self._fire_anomaly(tid, "FALLEN", now,
                    f"Person #{tid} may have fallen (w/h ratio: {bw/bh:.2f})")
                if a:
                    anomalies.append(a)

        # Check: Crowd scatter (multiple people moving fast)
        fast_movers = [(tid, s, dx, dy) for tid, s, dx, dy in speeds
                       if s > config.ANOMALY_SCATTER_SPEED]
        if len(fast_movers) >= config.ANOMALY_SCATTER_COUNT:
            a = self._fire_anomaly(-1, "SCATTER", now,
                f"Crowd scatter detected: {len(fast_movers)} people moving rapidly")
            if a:
                anomalies.append(a)

        return anomalies

    def _fire_anomaly(self, track_id, anomaly_type, now, description):
        """Fire an anomaly event with cooldown check."""
        key = (track_id, anomaly_type)
        if now - self.anomaly_cooldown.get(key, 0) < 10:
            return None

        self.anomaly_cooldown[key] = now
        event = {
            "type": "anomaly",
            "anomaly_type": anomaly_type,
            "track_id": track_id,
            "description": description,
            "severity": "HIGH" if anomaly_type in ("FALLEN", "SCATTER") else "MEDIUM",
            "timestamp": now
        }

        self.recent_anomalies.append(event)
        if len(self.recent_anomalies) > 100:
            self.recent_anomalies = self.recent_anomalies[-100:]

        if self.event_callback:
            self.event_callback(event)

        print(f"[Anomaly] {anomaly_type}: {description}")
        return event

    def get_recent(self, limit=20):
        """Get recent anomaly events."""
        return self.recent_anomalies[-limit:]

    def cleanup_old_tracks(self, active_track_ids):
        """Remove speed data for tracks no longer active."""
        stale = [tid for tid in self.track_speeds if tid not in active_track_ids]
        for tid in stale:
            del self.track_speeds[tid]
