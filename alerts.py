"""
CrowdSafe v1.0 — Alert Engine
State machine with hysteresis for multi-level alerts.
Dispatches to dashboard (SSE), browser notifications, email, and sound.
"""

import time
import threading
from enum import Enum

import config
import database as db


class AlertLevel(Enum):
    NORMAL = "NORMAL"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"
    EMERGENCY = "EMERGENCY"

    def __lt__(self, other):
        order = [AlertLevel.NORMAL, AlertLevel.WARNING, AlertLevel.CRITICAL, AlertLevel.EMERGENCY]
        return order.index(self) < order.index(other)


class AlertEngine:
    """
    Per-zone alert state machine with hysteresis.
    Fires notifications on state transitions only.
    """

    def __init__(self, event_callback=None):
        """
        Args:
            event_callback: function(event_dict) called on each alert event.
                Used by app.py to push to SSE.
        """
        self.zone_states = {}  # zone_id -> AlertLevel
        self.zone_alert_times = {}  # zone_id -> last alert timestamp
        self.zone_alert_ids = {}  # zone_id -> last alert DB id
        self.unacked_alerts = {}  # alert_id -> zone_id
        self.event_callback = event_callback
        self.lock = threading.Lock()

    def evaluate(self, zone_state):
        """
        Evaluate a zone's occupancy against thresholds.
        Fires alert events on state transitions.

        Args:
            zone_state: dict with id, name, occupancy, capacity, density_pct,
                        warning_pct, critical_pct

        Returns:
            AlertLevel: current alert level for this zone
        """
        zone_id = zone_state["id"]
        density = zone_state["density_pct"]
        warning_pct = zone_state.get("warning_pct", config.DEFAULT_WARNING_PCT)
        critical_pct = zone_state.get("critical_pct", config.DEFAULT_CRITICAL_PCT)

        with self.lock:
            current_level = self.zone_states.get(zone_id, AlertLevel.NORMAL)
            new_level = self._compute_level(density, current_level, warning_pct, critical_pct)

            if new_level != current_level:
                self._transition(zone_state, current_level, new_level)
                self.zone_states[zone_id] = new_level

            return new_level

    def _compute_level(self, density, current_level, warning_pct, critical_pct):
        """
        Determine the new alert level using hysteresis.
        Thresholds are asymmetric: higher to trigger, lower to clear.
        """
        # Clear thresholds (lower than trigger)
        warning_clear = warning_pct - 5   # e.g., 75% if warning is 80%
        critical_clear = critical_pct - 5  # e.g., 90% if critical is 95%
        emergency_clear = critical_pct     # e.g., 95% to clear emergency

        if current_level == AlertLevel.NORMAL:
            if density >= config.EMERGENCY_PCT:
                return AlertLevel.EMERGENCY
            elif density >= critical_pct:
                return AlertLevel.CRITICAL
            elif density >= warning_pct:
                return AlertLevel.WARNING
            return AlertLevel.NORMAL

        elif current_level == AlertLevel.WARNING:
            if density >= config.EMERGENCY_PCT:
                return AlertLevel.EMERGENCY
            elif density >= critical_pct:
                return AlertLevel.CRITICAL
            elif density < warning_clear:
                return AlertLevel.NORMAL
            return AlertLevel.WARNING

        elif current_level == AlertLevel.CRITICAL:
            if density >= config.EMERGENCY_PCT:
                return AlertLevel.EMERGENCY
            elif density < critical_clear:
                return AlertLevel.WARNING
            return AlertLevel.CRITICAL

        elif current_level == AlertLevel.EMERGENCY:
            # Emergency requires manual acknowledgment to clear
            if density < emergency_clear:
                # Check if acknowledged
                if zone_id := self._get_zone_with_level(current_level):
                    return AlertLevel.CRITICAL
            return AlertLevel.EMERGENCY

        return AlertLevel.NORMAL

    def _get_zone_with_level(self, level):
        """Helper to check if any zone has this level."""
        for zid, lvl in self.zone_states.items():
            if lvl == level:
                return zid
        return None

    def _transition(self, zone_state, old_level, new_level):
        """Handle a state transition — fire notifications."""
        zone_id = zone_state["id"]
        zone_name = zone_state["name"]
        occupancy = zone_state["occupancy"]
        capacity = zone_state["capacity"]
        density = zone_state["density_pct"]

        print(f"[Alert] {zone_name}: {old_level.value} → {new_level.value} "
              f"({occupancy}/{capacity} = {density}%)")

        # Record to database
        alert_id = None
        if new_level != AlertLevel.NORMAL:
            alert_id = db.record_alert(
                zone_id, new_level.value, old_level.value, occupancy, capacity
            )
            self.zone_alert_ids[zone_id] = alert_id
            self.unacked_alerts[alert_id] = zone_id

        self.zone_alert_times[zone_id] = time.time()

        # Build event for SSE push
        event = {
            "type": "alert",
            "zone_id": zone_id,
            "zone_name": zone_name,
            "level": new_level.value,
            "previous_level": old_level.value,
            "occupancy": occupancy,
            "capacity": capacity,
            "density_pct": density,
            "alert_id": alert_id,
            "timestamp": time.time(),
            "sound": self._get_sound(new_level),
            "message": self._get_message(zone_name, new_level, occupancy, capacity, density)
        }

        if self.event_callback:
            self.event_callback(event)

        # Trigger email for critical/emergency
        if new_level in (AlertLevel.CRITICAL, AlertLevel.EMERGENCY):
            self._send_email_alert(zone_state, new_level)

    def _get_sound(self, level):
        """Return which sound to play."""
        if level == AlertLevel.WARNING:
            return "chime"
        elif level == AlertLevel.CRITICAL:
            return "alarm"
        elif level == AlertLevel.EMERGENCY:
            return "siren"
        return None

    def _get_message(self, zone_name, level, occupancy, capacity, density):
        """Build human-readable alert message."""
        if level == AlertLevel.WARNING:
            return f"⚠ WARNING: {zone_name} at {density}% capacity ({occupancy}/{capacity})"
        elif level == AlertLevel.CRITICAL:
            return f"🚨 CRITICAL: {zone_name} at {density}% capacity ({occupancy}/{capacity})"
        elif level == AlertLevel.EMERGENCY:
            return f"🚨 EMERGENCY: {zone_name} OVER CAPACITY — {occupancy}/{capacity} ({density}%)"
        return f"✅ {zone_name} returned to normal"

    def _send_email_alert(self, zone_state, level):
        """Send email alert (non-blocking)."""
        try:
            from email_alerts import send_alert_email
            threading.Thread(
                target=send_alert_email,
                args=(zone_state, level.value),
                daemon=True
            ).start()
        except ImportError:
            pass

    def acknowledge(self, alert_id, staff_name="Staff"):
        """Acknowledge an alert."""
        with self.lock:
            db.acknowledge_alert(alert_id, staff_name)

            # Remove from unacked
            if alert_id in self.unacked_alerts:
                zone_id = self.unacked_alerts.pop(alert_id)

                # If zone was in EMERGENCY and is now below threshold, drop to CRITICAL
                if zone_id in self.zone_states and self.zone_states[zone_id] == AlertLevel.EMERGENCY:
                    self.zone_states[zone_id] = AlertLevel.CRITICAL

            # Push ack event
            if self.event_callback:
                self.event_callback({
                    "type": "alert_ack",
                    "alert_id": alert_id,
                    "acknowledged_by": staff_name,
                    "timestamp": time.time()
                })

            return True

    def get_level(self, zone_id):
        """Get current alert level for a zone."""
        with self.lock:
            return self.zone_states.get(zone_id, AlertLevel.NORMAL)

    def get_all_levels(self):
        """Get alert levels for all zones."""
        with self.lock:
            return {zid: lvl.value for zid, lvl in self.zone_states.items()}

    def get_unacked_count(self):
        """Get count of unacknowledged alerts."""
        with self.lock:
            return len(self.unacked_alerts)
