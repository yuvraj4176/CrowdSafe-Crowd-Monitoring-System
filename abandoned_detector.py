"""
CrowdSafe v2.0 — Abandoned Object Detector
Detects stationary objects using background subtraction. Live mode only.
"""

import cv2
import time
import numpy as np

import config


class AbandonedObjectDetector:
    """Detects stationary objects that appear and don't move."""

    def __init__(self, event_callback=None):
        self.bg_subtractor = cv2.createBackgroundSubtractorMOG2(
            history=500, varThreshold=50, detectShadows=True
        )
        self.stationary_blobs = {}  # blob_key -> {"bbox": ..., "first_seen": ...}
        self.event_callback = event_callback
        self.alerted_blobs = set()
        self.enabled = True

    def update(self, frame, person_boxes):
        """
        Detect abandoned objects in the frame.

        Args:
            frame: BGR image
            person_boxes: list of (x1,y1,x2,y2) bounding boxes for detected people

        Returns:
            list of abandoned object events
        """
        if not self.enabled:
            return []

        events = []
        now = time.time()

        # Apply background subtraction
        fg_mask = self.bg_subtractor.apply(frame, learningRate=config.ABANDONED_LEARNING_RATE)

        # Remove shadows (gray pixels) — keep only strong foreground
        fg_mask[fg_mask == 127] = 0
        fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_OPEN, np.ones((5, 5)))
        fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_CLOSE, np.ones((15, 15)))

        # Find contours
        contours, _ = cv2.findContours(fg_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        current_blobs = {}
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area < config.ABANDONED_MIN_AREA:
                continue

            x, y, w, h = cv2.boundingRect(cnt)

            # Skip if overlaps with a detected person
            if self._overlaps_person((x, y, x+w, y+h), person_boxes):
                continue

            blob_key = self._get_blob_key(x, y, w, h)
            current_blobs[blob_key] = {"bbox": (x, y, x+w, y+h), "area": area}

        # Match against existing stationary blobs
        new_stationary = {}
        for key, blob in current_blobs.items():
            if key in self.stationary_blobs:
                entry = self.stationary_blobs[key]
                duration = now - entry["first_seen"]

                if duration >= config.ABANDONED_TIMEOUT and key not in self.alerted_blobs:
                    self.alerted_blobs.add(key)
                    event = {
                        "type": "abandoned_object",
                        "bbox": blob["bbox"],
                        "duration_seconds": round(duration, 1),
                        "timestamp": now,
                        "description": f"Stationary object at ({blob['bbox'][0]},{blob['bbox'][1]}) for {int(duration)}s"
                    }
                    events.append(event)
                    if self.event_callback:
                        self.event_callback(event)
                    print(f"[Abandoned] Object detected at {blob['bbox']} ({int(duration)}s)")

                new_stationary[key] = entry
            else:
                new_stationary[key] = {"first_seen": now, "bbox": blob["bbox"]}

        self.stationary_blobs = new_stationary

        # Cleanup old alerts for blobs no longer present
        self.alerted_blobs = {k for k in self.alerted_blobs if k in self.stationary_blobs}

        return events

    def _overlaps_person(self, obj_bbox, person_boxes):
        """Check if an object bbox significantly overlaps with any person bbox."""
        ox1, oy1, ox2, oy2 = obj_bbox
        for pb in person_boxes:
            px1, py1, px2, py2 = pb
            ix1 = max(ox1, px1)
            iy1 = max(oy1, py1)
            ix2 = min(ox2, px2)
            iy2 = min(oy2, py2)
            if ix1 < ix2 and iy1 < iy2:
                inter = (ix2 - ix1) * (iy2 - iy1)
                obj_area = (ox2 - ox1) * (oy2 - oy1)
                if obj_area > 0 and inter / obj_area > 0.3:
                    return True
        return False

    @staticmethod
    def _get_blob_key(x, y, w, h):
        """Quantize position to create a stable key for matching across frames."""
        return (x // 20, y // 20, w // 20, h // 20)

    def get_active_objects(self):
        """Get currently tracked stationary objects."""
        now = time.time()
        return [
            {"bbox": v["bbox"], "duration": round(now - v["first_seen"], 1)}
            for v in self.stationary_blobs.values()
            if now - v["first_seen"] > 5  # at least 5s
        ]

    def draw_annotations(self, frame):
        """Draw abandoned object indicators on frame."""
        now = time.time()
        for key, blob in self.stationary_blobs.items():
            duration = now - blob["first_seen"]
            if duration < 5:
                continue
            x1, y1, x2, y2 = blob["bbox"]
            color = (0, 0, 255) if duration >= config.ABANDONED_TIMEOUT else (0, 165, 255)
            cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
            label = f"OBJ {int(duration)}s"
            cv2.putText(frame, label, (x1, y1 - 5),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.4, color, 1)
        return frame
