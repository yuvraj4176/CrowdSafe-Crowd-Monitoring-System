"""
CrowdSafe v2.0 — Trajectory Recorder & Flow Visualizer
Records movement paths and computes crowd flow vectors.
"""

import cv2
import math
import time
import numpy as np
from collections import defaultdict

import config


class TrajectoryRecorder:
    """Records and analyzes movement trajectories."""

    def __init__(self, width=640, height=480):
        self.width = width
        self.height = height
        self.tracks = defaultdict(list)  # track_id -> [(x, y, timestamp), ...]
        self.flow_grid = None
        self.last_flow_compute = 0

    def update(self, detections):
        """Record positions for all tracked people."""
        now = time.time()
        for det in detections:
            tid = det.get("track_id", -1)
            center = det.get("center")
            if tid < 0 or center is None:
                continue
            self.tracks[tid].append((center[0], center[1], now))
            # Trim history
            if len(self.tracks[tid]) > config.TRAJECTORY_HISTORY_LENGTH:
                self.tracks[tid] = self.tracks[tid][-config.TRAJECTORY_HISTORY_LENGTH:]

    def get_flow_vectors(self):
        """Compute dominant flow direction in a grid."""
        grid_size = config.TRAJECTORY_FLOW_GRID_SIZE
        cell_w = self.width / grid_size
        cell_h = self.height / grid_size
        grid = [[{"dx": 0, "dy": 0, "count": 0} for _ in range(grid_size)]
                for _ in range(grid_size)]

        for tid, points in self.tracks.items():
            if len(points) < 2:
                continue
            for i in range(1, len(points)):
                x0, y0, _ = points[i - 1]
                x1, y1, _ = points[i]
                dx, dy = x1 - x0, y1 - y0
                gx = min(int(x1 / cell_w), grid_size - 1)
                gy = min(int(y1 / cell_h), grid_size - 1)
                if 0 <= gx < grid_size and 0 <= gy < grid_size:
                    grid[gy][gx]["dx"] += dx
                    grid[gy][gx]["dy"] += dy
                    grid[gy][gx]["count"] += 1

        # Average
        result = []
        for gy in range(grid_size):
            for gx in range(grid_size):
                cell = grid[gy][gx]
                if cell["count"] > 0:
                    avg_dx = cell["dx"] / cell["count"]
                    avg_dy = cell["dy"] / cell["count"]
                    mag = math.sqrt(avg_dx**2 + avg_dy**2)
                    if mag > 0.5:
                        result.append({
                            "grid_x": gx, "grid_y": gy,
                            "dx": round(avg_dx, 2), "dy": round(avg_dy, 2),
                            "magnitude": round(mag, 2),
                            "center_x": int((gx + 0.5) * cell_w),
                            "center_y": int((gy + 0.5) * cell_h)
                        })
        return result

    def get_bottlenecks(self):
        """Find regions where average speed drops significantly."""
        grid_size = config.TRAJECTORY_FLOW_GRID_SIZE
        cell_w = self.width / grid_size
        cell_h = self.height / grid_size
        speed_grid = [[[] for _ in range(grid_size)] for _ in range(grid_size)]

        for tid, points in self.tracks.items():
            if len(points) < 2:
                continue
            for i in range(1, len(points)):
                x0, y0, t0 = points[i - 1]
                x1, y1, t1 = points[i]
                dt = t1 - t0
                if dt <= 0:
                    continue
                speed = math.sqrt((x1-x0)**2 + (y1-y0)**2) / dt
                gx = min(int(x1 / cell_w), grid_size - 1)
                gy = min(int(y1 / cell_h), grid_size - 1)
                if 0 <= gx < grid_size and 0 <= gy < grid_size:
                    speed_grid[gy][gx].append(speed)

        # Find cells with low average speed but high traffic
        bottlenecks = []
        all_speeds = [s for row in speed_grid for cell in row for s in cell]
        if not all_speeds:
            return []
        global_avg = sum(all_speeds) / len(all_speeds)

        for gy in range(grid_size):
            for gx in range(grid_size):
                speeds = speed_grid[gy][gx]
                if len(speeds) < 3:
                    continue
                avg_speed = sum(speeds) / len(speeds)
                if avg_speed < global_avg * 0.4:
                    bottlenecks.append({
                        "grid_x": gx, "grid_y": gy,
                        "avg_speed": round(avg_speed, 2),
                        "traffic": len(speeds),
                        "center_x": int((gx + 0.5) * cell_w),
                        "center_y": int((gy + 0.5) * cell_h)
                    })
        return bottlenecks

    def render_flow_overlay(self, frame):
        """Draw flow direction arrows on a frame."""
        overlay = frame.copy()
        vectors = self.get_flow_vectors()

        for v in vectors:
            cx, cy = v["center_x"], v["center_y"]
            scale = min(v["magnitude"] * 5, 40)
            end_x = int(cx + v["dx"] * scale / max(v["magnitude"], 0.1))
            end_y = int(cy + v["dy"] * scale / max(v["magnitude"], 0.1))
            color = (0, 255, 255)  # cyan
            cv2.arrowedLine(overlay, (cx, cy), (end_x, end_y), color, 2, tipLength=0.3)

        # Draw bottleneck indicators
        for b in self.get_bottlenecks():
            cv2.circle(overlay, (b["center_x"], b["center_y"]), 15, (0, 0, 255), 2)
            cv2.putText(overlay, "SLOW", (b["center_x"]-15, b["center_y"]-18),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.35, (0, 0, 255), 1)

        return cv2.addWeighted(frame, 0.7, overlay, 0.3, 0)

    def cleanup_old_tracks(self, active_ids):
        """Remove data for tracks no longer active."""
        stale = [tid for tid in self.tracks if tid not in active_ids]
        for tid in stale:
            del self.tracks[tid]

    def get_all_paths(self):
        """Get all active trajectory paths for rendering."""
        return {tid: [(x, y) for x, y, _ in pts] for tid, pts in self.tracks.items() if len(pts) > 1}
