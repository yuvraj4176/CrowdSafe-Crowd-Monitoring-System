"""
CrowdSafe v2.0 — Timelapse Generator
Records keyframes and provides playback for historical review.
"""

import cv2
import time
import threading
import numpy as np
from collections import deque

import config


class TimelapseGenerator:
    """Records keyframes during live monitoring for later replay."""

    def __init__(self, max_frames=None):
        self.frames = deque(maxlen=max_frames or config.TIMELAPSE_MAX_FRAMES)
        self.last_capture = 0
        self.enabled = config.TIMELAPSE_ENABLED
        self.lock = threading.Lock()
        self.metadata = []  # [{timestamp, person_count, alert_level}, ...]

    def capture(self, frame, person_count=0, alert_level="NORMAL"):
        """Capture a keyframe if interval has elapsed."""
        if not self.enabled:
            return

        now = time.time()
        if now - self.last_capture < config.TIMELAPSE_CAPTURE_INTERVAL:
            return

        self.last_capture = now

        # Downsample for storage efficiency (320x240)
        small = cv2.resize(frame, (320, 240))
        _, jpeg = cv2.imencode('.jpg', small, [cv2.IMWRITE_JPEG_QUALITY, 60])

        with self.lock:
            self.frames.append(jpeg.tobytes())
            self.metadata.append({
                "timestamp": now,
                "person_count": person_count,
                "alert_level": alert_level,
                "index": len(self.frames) - 1
            })
            # Keep metadata in sync
            while len(self.metadata) > len(self.frames):
                self.metadata.pop(0)

    def get_frame_count(self):
        """Get number of stored frames."""
        return len(self.frames)

    def get_frame(self, index):
        """Get a specific frame by index."""
        with self.lock:
            if 0 <= index < len(self.frames):
                return self.frames[index]
        return None

    def get_metadata(self):
        """Get metadata for all stored frames."""
        with self.lock:
            return list(self.metadata)

    def generate_timelapse_stream(self, start_idx=0, end_idx=None, fps=None):
        """Generate MJPEG stream of stored frames."""
        if fps is None:
            fps = config.TIMELAPSE_FPS

        with self.lock:
            frames_copy = list(self.frames)

        if end_idx is None:
            end_idx = len(frames_copy)

        for i in range(start_idx, min(end_idx, len(frames_copy))):
            yield (b'--frame\r\n'
                   b'Content-Type: image/jpeg\r\n\r\n' + frames_copy[i] + b'\r\n')
            time.sleep(1.0 / fps)

    def get_key_moments(self):
        """Get timestamps of notable events (alerts, peak counts)."""
        with self.lock:
            meta = list(self.metadata)

        moments = []
        for m in meta:
            if m["alert_level"] != "NORMAL":
                moments.append({
                    "index": m["index"],
                    "timestamp": m["timestamp"],
                    "type": m["alert_level"],
                    "person_count": m["person_count"]
                })

        # Also find peak person count
        if meta:
            peak = max(meta, key=lambda x: x["person_count"])
            moments.append({
                "index": peak["index"],
                "timestamp": peak["timestamp"],
                "type": "PEAK",
                "person_count": peak["person_count"]
            })

        moments.sort(key=lambda x: x["timestamp"])
        return moments

    def toggle(self):
        """Toggle timelapse recording."""
        self.enabled = not self.enabled
        return self.enabled

    def clear(self):
        """Clear all stored frames."""
        with self.lock:
            self.frames.clear()
            self.metadata.clear()
