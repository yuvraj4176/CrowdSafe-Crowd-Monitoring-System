"""
CrowdSafe v2.0 — Evacuation Manager
Handles evacuation mode activation, route optimization, and staff notification.
"""

import time
import threading

import config
import database as db


class EvacuationManager:
    """Manages evacuation mode with route optimization."""

    def __init__(self, occupancy_engine=None, event_callback=None):
        self.active = False
        self.activated_at = None
        self.activated_by = None
        self.occupancy_engine = occupancy_engine
        self.event_callback = event_callback
        self.lock = threading.Lock()

    def activate(self, activated_by="System"):
        """Activate evacuation mode."""
        with self.lock:
            if self.active:
                return {"status": "already_active"}

            self.active = True
            self.activated_at = time.time()
            self.activated_by = activated_by
            config.EVACUATION_MODE = True

            print(f"[EVACUATION] ⚠️ ACTIVATED by {activated_by}")

            # Push emergency SSE event
            if self.event_callback:
                self.event_callback({
                    "type": "evacuation",
                    "action": "ACTIVATED",
                    "activated_by": activated_by,
                    "timestamp": time.time(),
                    "routes": self.get_routes(),
                    "message": "🚨 EVACUATION MODE ACTIVATED — Direct all personnel to exits"
                })

            return {"status": "activated", "routes": self.get_routes()}

    def deactivate(self, deactivated_by="System"):
        """Deactivate evacuation mode."""
        with self.lock:
            if not self.active:
                return {"status": "already_inactive"}

            duration = time.time() - self.activated_at if self.activated_at else 0
            self.active = False
            config.EVACUATION_MODE = False

            print(f"[EVACUATION] ✅ Deactivated by {deactivated_by} (duration: {int(duration)}s)")

            if self.event_callback:
                self.event_callback({
                    "type": "evacuation",
                    "action": "DEACTIVATED",
                    "deactivated_by": deactivated_by,
                    "duration_seconds": round(duration, 1),
                    "timestamp": time.time(),
                    "message": "✅ Evacuation mode deactivated — Normal operations resumed"
                })

            self.activated_at = None
            self.activated_by = None
            return {"status": "deactivated", "duration": round(duration, 1)}

    def get_routes(self):
        """Get exit routes sorted by least crowded (best exits first)."""
        if not self.occupancy_engine:
            return []

        states = self.occupancy_engine.get_all_states()
        routes = []

        for zid, state in states.items():
            occupancy = state.get("occupancy", 0)
            capacity = state.get("capacity", 1)
            est_time = occupancy / config.EVACUATION_EST_PERSONS_PER_SEC

            routes.append({
                "zone_id": zid,
                "zone_name": state.get("name", "Unknown"),
                "current_occupancy": occupancy,
                "capacity": capacity,
                "density_pct": state.get("density_pct", 0),
                "estimated_clear_time_seconds": round(est_time, 0),
                "estimated_clear_time_display": self._format_time(est_time),
                "priority": "HIGH" if state.get("density_pct", 0) > 80 else
                           "MEDIUM" if state.get("density_pct", 0) > 50 else "LOW",
                "recommended_action": self._get_action(state.get("density_pct", 0))
            })

        # Sort by density (least crowded first = best exit)
        routes.sort(key=lambda r: r["density_pct"])
        return routes

    def get_status(self):
        """Get current evacuation status."""
        with self.lock:
            return {
                "active": self.active,
                "activated_at": self.activated_at,
                "activated_by": self.activated_by,
                "duration": round(time.time() - self.activated_at, 1) if self.activated_at else 0,
                "routes": self.get_routes() if self.active else []
            }

    @staticmethod
    def _format_time(seconds):
        if seconds < 60:
            return f"{int(seconds)}s"
        return f"{int(seconds // 60)}m {int(seconds % 60)}s"

    @staticmethod
    def _get_action(density_pct):
        if density_pct > 90:
            return "URGENT: Redirect traffic to alternate exits"
        elif density_pct > 60:
            return "Deploy additional staff to manage flow"
        elif density_pct > 30:
            return "Monitor — moderate traffic"
        return "Clear — use as primary exit route"
