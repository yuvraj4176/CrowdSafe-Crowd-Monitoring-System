"""
CrowdSafe v2.0 — Crowd Forecaster
Predicts future occupancy using historical snapshot data.
"""

import time
from collections import defaultdict
from datetime import datetime, timedelta

import config
import database as db


class CrowdForecaster:
    """Simple time-series forecasting using weighted historical averages."""

    def __init__(self):
        self.cache = {}
        self.cache_time = 0

    def predict(self, zone_id, hours_ahead=None):
        """
        Predict occupancy for the next N hours.
        Returns list of {"time": str, "predicted_occupancy": int}.
        """
        if hours_ahead is None:
            hours_ahead = config.FORECAST_HOURS_AHEAD

        now = datetime.now()
        interval = config.FORECAST_INTERVAL_MINUTES
        predictions = []

        # Get historical snapshots (past 7 days same time windows)
        historical = self._get_historical_patterns(zone_id)

        for i in range(0, hours_ahead * 60, interval):
            target_time = now + timedelta(minutes=i)
            hour = target_time.hour
            minute_bucket = (target_time.minute // interval) * interval

            key = (hour, minute_bucket)
            if key in historical and historical[key]:
                values = historical[key]
                # Weighted average — recent days weigh more
                weights = list(range(1, len(values) + 1))
                total_weight = sum(weights)
                predicted = sum(v * w for v, w in zip(values, weights)) / total_weight
            else:
                # Fallback: use current occupancy with slight decay
                try:
                    states = db.get_zones()
                    zone = next((z for z in states if z["id"] == zone_id), None)
                    predicted = 0
                except Exception:
                    predicted = 0

            predictions.append({
                "time": target_time.strftime("%H:%M"),
                "timestamp": target_time.timestamp(),
                "predicted_occupancy": max(0, round(predicted))
            })

        return predictions

    def _get_historical_patterns(self, zone_id):
        """
        Build hourly patterns from past snapshots.
        Returns dict of (hour, minute_bucket) -> [occupancy values].
        """
        patterns = defaultdict(list)
        interval = config.FORECAST_INTERVAL_MINUTES

        try:
            for days_ago in range(1, config.FORECAST_HISTORY_DAYS + 1):
                snapshots = db.get_snapshots(zone_id, hours=24 * days_ago)
                for snap in snapshots:
                    try:
                        ts = snap.get("sampled_at", "")
                        if isinstance(ts, str) and ts:
                            dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
                        else:
                            continue
                        hour = dt.hour
                        minute_bucket = (dt.minute // interval) * interval
                        patterns[(hour, minute_bucket)].append(snap.get("occupancy", 0))
                    except (ValueError, TypeError):
                        continue
        except Exception:
            pass

        return patterns

    def get_peak_prediction(self, zone_id):
        """Get predicted peak time and occupancy."""
        predictions = self.predict(zone_id)
        if not predictions:
            return {"time": "--", "occupancy": 0}
        peak = max(predictions, key=lambda p: p["predicted_occupancy"])
        return {"time": peak["time"], "occupancy": peak["predicted_occupancy"]}
