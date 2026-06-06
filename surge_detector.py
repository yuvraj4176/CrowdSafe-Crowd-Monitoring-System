"""
CrowdSafe v2.0 — Surge / Stampede Detector
Detects sudden density spikes and mass unidirectional movement.
"""

import time
import cv2
import numpy as np
from collections import deque

import config


class SurgeDetector:
    """Detects crowd surges using density rate-of-change and optical flow."""

    def __init__(self):
        self.zone_history = {}  # zone_id -> deque of (timestamp, density_pct)
        self.prev_gray = None
        self.surge_active = {}  # zone_id -> bool
        self.last_surge_time = {}

    def update_density(self, zone_id, density_pct):
        """Record a density reading for surge analysis."""
        now = time.time()
        if zone_id not in self.zone_history:
            self.zone_history[zone_id] = deque(maxlen=100)
            self.surge_active[zone_id] = False
            self.last_surge_time[zone_id] = 0
        self.zone_history[zone_id].append((now, density_pct))

    def check_surge(self, zone_id):
        """
        Check if a surge is occurring in the given zone.
        Returns dict with surge info or None.
        """
        history = self.zone_history.get(zone_id)
        if not history or len(history) < 3:
            return None

        now = time.time()
        window_start = now - config.SURGE_WINDOW_SECONDS

        # Get readings within the window
        recent = [(t, d) for t, d in history if t >= window_start]
        if len(recent) < 2:
            return None

        oldest_density = recent[0][1]
        newest_density = recent[-1][1]
        delta = newest_density - oldest_density

        # Cooldown check
        if now - self.last_surge_time.get(zone_id, 0) < 30:
            return None

        if delta >= config.SURGE_THRESHOLD_PCT:
            self.surge_active[zone_id] = True
            self.last_surge_time[zone_id] = now
            return {
                "zone_id": zone_id,
                "type": "SURGE",
                "delta_pct": round(delta, 1),
                "from_density": round(oldest_density, 1),
                "to_density": round(newest_density, 1),
                "window_seconds": config.SURGE_WINDOW_SECONDS,
                "timestamp": now
            }

        # Clear surge if density stabilized
        if self.surge_active.get(zone_id) and delta < config.SURGE_THRESHOLD_PCT / 2:
            self.surge_active[zone_id] = False

        return None

    def compute_optical_flow(self, frame):
        """
        Compute optical flow to detect mass movement.
        Returns (magnitude, direction_degrees) or None.
        """
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        gray = cv2.resize(gray, (320, 240))

        if self.prev_gray is None:
            self.prev_gray = gray
            return None

        flow = cv2.calcOpticalFlowFarneback(
            self.prev_gray, gray, None,
            pyr_scale=0.5, levels=3, winsize=15,
            iterations=3, poly_n=5, poly_sigma=1.2, flags=0
        )
        self.prev_gray = gray

        mag, ang = cv2.cartToPolar(flow[..., 0], flow[..., 1])
        avg_mag = float(np.mean(mag))
        avg_ang = float(np.mean(ang)) * 180 / np.pi

        if avg_mag > config.SURGE_OPTICAL_FLOW_MAG:
            return {
                "type": "MASS_MOVEMENT",
                "magnitude": round(avg_mag, 2),
                "direction_deg": round(avg_ang, 1),
                "timestamp": time.time()
            }
        return None

    def get_status(self):
        """Get current surge status for all zones."""
        return {zid: active for zid, active in self.surge_active.items()}

    def get_active_surges(self):
        """Get active surges map for threat intel engine."""
        return {zid: active for zid, active in self.surge_active.items()}
