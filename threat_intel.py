"""
CrowdSafe v3.0 — Threat Intelligence Engine
Computes a real-time composite threat score (0-100) by fusing signals
from all detection subsystems into a single actionable metric.

Threat Levels:
  LEVEL 1 (GREEN)  : 0-25   — Normal operations
  LEVEL 2 (YELLOW) : 26-50  — Elevated awareness
  LEVEL 3 (ORANGE) : 51-75  — Active concern — staff mobilization
  LEVEL 4 (RED)    : 76-100 — Crisis — initiate emergency protocols
"""

import time
import threading
from collections import deque


class ThreatIntelEngine:
    """
    Fuses signals from occupancy, alerts, anomalies, surges, and
    abandoned objects into a single composite threat score.
    """

    # Signal weights (must sum to ~1.0)
    WEIGHTS = {
        "occupancy":  0.30,   # Zone density pressure
        "alerts":     0.25,   # Active alert levels
        "anomalies":  0.20,   # Behavioral anomalies (running, fallen, scatter)
        "surge":      0.15,   # Density rate-of-change
        "abandoned":  0.10,   # Unattended objects
    }

    LEVEL_THRESHOLDS = [
        (76, "LEVEL_4", "CRITICAL CRISIS", "red"),
        (51, "LEVEL_3", "ACTIVE CONCERN", "orange"),
        (26, "LEVEL_2", "ELEVATED",       "yellow"),
        (0,  "LEVEL_1", "NORMAL",         "green"),
    ]

    def __init__(self):
        self.lock = threading.Lock()
        self.score_history = deque(maxlen=120)   # ~2 min at 1/s
        self._signals = {
            "occupancy": 0.0,
            "alerts": 0.0,
            "anomalies": 0.0,
            "surge": 0.0,
            "abandoned": 0.0,
        }
        self._composite = 0.0
        self._level = "LEVEL_1"
        self._level_label = "NORMAL"
        self._level_color = "green"
        self._last_update = time.time()
        self._active_anomalies = []
        self._sos_reports = []         # guest SOS reports

    # ── Signal Ingestion ─────────────────────────────────────

    def update_occupancy_signal(self, zone_states, alert_levels):
        """Called every ~1s from the processing loop."""
        with self.lock:
            if not zone_states:
                self._signals["occupancy"] = 0
                self._signals["alerts"] = 0
                return

            # Occupancy signal: weighted average density, capped at 100
            densities = [s.get("density_pct", 0) for s in zone_states.values()]
            max_density = max(densities) if densities else 0
            avg_density = sum(densities) / len(densities) if densities else 0
            # Blend: 70% peak zone, 30% average (peak matters more)
            self._signals["occupancy"] = min(100, max_density * 0.7 + avg_density * 0.3)

            # Alert signal: map alert levels to scores
            alert_scores = {"NORMAL": 0, "WARNING": 40, "CRITICAL": 75, "EMERGENCY": 100}
            level_vals = [alert_scores.get(v, 0) for v in alert_levels.values()]
            self._signals["alerts"] = max(level_vals) if level_vals else 0

    def update_anomaly_signal(self, anomaly_events):
        """Feed recent anomaly events."""
        with self.lock:
            if not anomaly_events:
                # Decay toward zero
                self._signals["anomalies"] = max(0, self._signals["anomalies"] - 2)
                return

            severity_scores = {"LOW": 10, "MEDIUM": 30, "HIGH": 60, "CRITICAL": 90}
            type_boost = {"FALLEN": 25, "SCATTER": 40, "RUNNING": 10, "LOITERING": 5}

            score = 0
            for evt in anomaly_events:
                base = severity_scores.get(evt.get("severity", "MEDIUM"), 30)
                boost = type_boost.get(evt.get("anomaly_type", ""), 0)
                score = max(score, base + boost)

            self._signals["anomalies"] = min(100, score)
            self._active_anomalies = anomaly_events[-5:]

    def update_surge_signal(self, surge_active_map):
        """Feed surge detector status."""
        with self.lock:
            if not surge_active_map:
                self._signals["surge"] = max(0, self._signals["surge"] - 3)
                return

            active_count = sum(1 for v in surge_active_map.values() if v)
            if active_count > 0:
                self._signals["surge"] = min(100, 50 + active_count * 25)
            else:
                self._signals["surge"] = max(0, self._signals["surge"] - 3)

    def update_abandoned_signal(self, abandoned_objects):
        """Feed abandoned object detector."""
        with self.lock:
            if not abandoned_objects:
                self._signals["abandoned"] = max(0, self._signals["abandoned"] - 2)
                return
            self._signals["abandoned"] = min(100, len(abandoned_objects) * 35)

    def record_sos(self, report):
        """Record a guest SOS report — instant threat boost."""
        with self.lock:
            self._sos_reports.append({
                **report,
                "timestamp": time.time(),
                "status": "active"
            })
            # SOS immediately spikes anomaly signal
            sos_severity = {"low": 15, "medium": 40, "high": 70, "critical": 95}
            boost = sos_severity.get(report.get("severity", "medium"), 40)
            self._signals["anomalies"] = min(100,
                max(self._signals["anomalies"], boost))

    def resolve_sos(self, sos_index):
        """Mark an SOS report as resolved."""
        with self.lock:
            if 0 <= sos_index < len(self._sos_reports):
                self._sos_reports[sos_index]["status"] = "resolved"

    # ── Score Computation ────────────────────────────────────

    def compute(self):
        """Recompute composite threat score. Call at ~1 Hz."""
        with self.lock:
            raw = sum(
                self._signals[k] * self.WEIGHTS[k]
                for k in self.WEIGHTS
            )
            # Clamp 0-100
            self._composite = round(max(0, min(100, raw)), 1)

            # Determine level
            for threshold, level, label, color in self.LEVEL_THRESHOLDS:
                if self._composite >= threshold:
                    self._level = level
                    self._level_label = label
                    self._level_color = color
                    break

            self._last_update = time.time()
            self.score_history.append({
                "score": self._composite,
                "timestamp": self._last_update
            })

    # ── Query ────────────────────────────────────────────────

    def get_threat_level(self):
        """Return the current threat assessment."""
        with self.lock:
            active_sos = [s for s in self._sos_reports if s["status"] == "active"]
            return {
                "score": self._composite,
                "level": self._level,
                "level_label": self._level_label,
                "level_color": self._level_color,
                "signals": dict(self._signals),
                "last_update": self._last_update,
                "active_anomalies": self._active_anomalies[-5:],
                "active_sos_count": len(active_sos),
                "sos_reports": self._sos_reports[-20:],
                "history": list(self.score_history)[-60:],  # last 60 data points
            }

    def get_score(self):
        """Quick score-only accessor."""
        with self.lock:
            return self._composite

    def get_active_sos(self):
        """Return active SOS reports."""
        with self.lock:
            return [s for s in self._sos_reports if s["status"] == "active"]
