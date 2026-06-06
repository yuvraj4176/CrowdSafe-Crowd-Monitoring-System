"""
CrowdSafe v1.0 — Heatmap Generator
Real-time crowd density heatmap overlay and historical snapshots.
"""

import cv2
import numpy as np
import time

import config
import database as db


class HeatmapGenerator:
    """
    Generates a live heatmap overlay showing crowd density.
    Supports time decay so only recent positions are visible.
    """

    def __init__(self, width=640, height=480):
        self.width = width
        self.height = height
        self.accumulator = np.zeros((height, width), dtype=np.float32)
        self.enabled = True
        self.last_snapshot_time = time.time()

    def update(self, detections):
        """
        Add heat at each detected person's foot position.

        Args:
            detections: list of dicts with "foot" key: (x, y)
        """
        # Apply time decay — old heat fades
        self.accumulator *= config.HEATMAP_DECAY

        # Add new heat blobs
        for det in detections:
            foot = det.get("foot")
            if foot is None:
                continue
            x, y = int(foot[0]), int(foot[1])
            if 0 <= x < self.width and 0 <= y < self.height:
                cv2.circle(
                    self.accumulator,
                    (x, y),
                    config.HEATMAP_RADIUS,
                    1.0,
                    thickness=-1
                )

    def overlay(self, frame):
        """
        Apply heatmap overlay to a video frame.

        Args:
            frame: BGR image (numpy array)

        Returns:
            frame with heatmap overlay applied
        """
        if not self.enabled:
            return frame

        # Smooth the accumulator
        blurred = cv2.GaussianBlur(self.accumulator, (51, 51), 0)

        # Normalize to 0-255
        max_val = blurred.max()
        if max_val > 0.01:
            normalized = np.uint8(255 * blurred / max_val)
        else:
            return frame  # No heat to show

        # Apply colormap (COLORMAP_JET: blue=cold → red=hot)
        colored = cv2.applyColorMap(normalized, cv2.COLORMAP_JET)

        # Create mask — only overlay where there's meaningful heat
        mask = normalized > 10
        mask_3ch = np.stack([mask, mask, mask], axis=-1)

        # Blend with original frame
        result = frame.copy()
        result[mask_3ch] = cv2.addWeighted(
            frame, 1 - config.HEATMAP_OPACITY,
            colored, config.HEATMAP_OPACITY,
            0
        )[mask_3ch]

        return result

    def should_save_snapshot(self):
        """Check if it's time to save a heatmap snapshot."""
        return (time.time() - self.last_snapshot_time) >= config.HEATMAP_SNAPSHOT_INTERVAL

    def save_snapshot(self):
        """Save current heatmap to database for historical analytics."""
        # Downsample to save space (160x120 is enough for a heatmap)
        small = cv2.resize(self.accumulator, (160, 120))
        db.save_heatmap_snapshot(small)
        self.last_snapshot_time = time.time()

    def get_historical_heatmap(self, hours=1):
        """
        Build an accumulated heatmap from historical snapshots.

        Args:
            hours: number of hours to look back

        Returns:
            numpy array (colored BGR image) or None
        """
        snapshots = db.get_heatmap_snapshots(hours)
        if not snapshots:
            return None

        # Accumulate all snapshots
        accumulated = np.zeros((120, 160), dtype=np.float32)
        for snap in snapshots:
            accumulated += snap["data"]

        # Normalize and colorize
        max_val = accumulated.max()
        if max_val > 0:
            normalized = np.uint8(255 * accumulated / max_val)
        else:
            return None

        colored = cv2.applyColorMap(normalized, cv2.COLORMAP_JET)

        # Upscale for display
        colored = cv2.resize(colored, (self.width, self.height), interpolation=cv2.INTER_LINEAR)
        return colored

    def reset(self):
        """Clear the heatmap accumulator."""
        self.accumulator = np.zeros((self.height, self.width), dtype=np.float32)

    def toggle(self):
        """Toggle heatmap overlay on/off."""
        self.enabled = not self.enabled
        return self.enabled
