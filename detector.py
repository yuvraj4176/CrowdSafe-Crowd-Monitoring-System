"""
CrowdSafe v1.0 — Person Detector & Tracker
YOLOv8-nano (ONNX) for detection + ByteTrack for multi-object tracking.
"""

import cv2
import numpy as np
import time
from collections import defaultdict

import config


class PersonDetector:
    """
    Detects people using YOLOv8-nano and tracks them across frames
    using a simple IoU-based tracker (ByteTrack-lite).
    """

    def __init__(self):
        self.model = None
        self.tracker = SimpleTracker()
        self._load_model()

    def _load_model(self):
        """Load YOLOv8-nano model."""
        try:
            from ultralytics import YOLO
            self.model = YOLO(config.YOLO_MODEL)
            print(f"[Detector] Loaded {config.YOLO_MODEL}")
        except Exception as e:
            print(f"[Detector] Error loading model: {e}")
            print("[Detector] Will run in DEMO mode (simulated detections)")
            self.model = None

    def detect(self, frame):
        """
        Detect people in a frame and return tracked detections.

        Returns:
            list of dict: Each detection has:
                - track_id: int, stable ID across frames
                - bbox: (x1, y1, x2, y2)
                - center: (cx, cy)
                - foot: (cx, y2)  — bottom-center, used for line crossing
                - confidence: float
        """
        if self.model is None:
            return self._demo_detections(frame)

        # Run YOLOv8 inference — use YOLO_IMGSZ (640 default) for best speed/accuracy
        results = self.model(
            frame,
            imgsz=config.YOLO_IMGSZ,
            conf=config.CONFIDENCE_THRESHOLD,
            iou=config.IOU_THRESHOLD,
            classes=[config.PERSON_CLASS_ID],
            agnostic_nms=True,
            verbose=False
        )

        # Extract bounding boxes
        raw_detections = []
        for result in results:
            boxes = result.boxes
            if boxes is not None:
                for box in boxes:
                    x1, y1, x2, y2 = box.xyxy[0].cpu().numpy().astype(int)
                    conf = float(box.conf[0])
                    raw_detections.append({
                        "bbox": (int(x1), int(y1), int(x2), int(y2)),
                        "confidence": conf
                    })

        # Track across frames
        tracked = self.tracker.update(raw_detections)
        return tracked

    def _demo_detections(self, frame):
        """Generate simulated detections for demo mode (no YOLO)."""
        h, w = frame.shape[:2]
        t = time.time()

        # Simulate 3-5 people moving around
        detections = []
        np.random.seed(int(t) % 100)
        num_people = np.random.randint(2, 6)

        for i in range(num_people):
            cx = int((np.sin(t * 0.5 + i * 1.5) * 0.3 + 0.5) * w)
            cy = int((np.cos(t * 0.3 + i * 2.0) * 0.3 + 0.5) * h)
            bw, bh = 40, 100
            detections.append({
                "bbox": (cx - bw//2, cy - bh//2, cx + bw//2, cy + bh//2),
                "confidence": 0.85 + np.random.random() * 0.1
            })

        tracked = self.tracker.update(detections)
        return tracked

    def count_people(self, frame):
        """
        One-shot people count for drift correction.
        Returns the total count without tracking.
        """
        if self.model is None:
            return np.random.randint(3, 8)

        results = self.model(
            frame,
            conf=config.CONFIDENCE_THRESHOLD,
            iou=config.IOU_THRESHOLD,
            classes=[config.PERSON_CLASS_ID],
            verbose=False
        )

        count = 0
        for result in results:
            if result.boxes is not None:
                count += len(result.boxes)
        return count


class SimpleTracker:
    """
    Lightweight IoU-based multi-object tracker (ByteTrack-lite).
    Assigns stable IDs to detections across frames using IoU matching.
    """

    def __init__(self, max_age=30, iou_threshold=0.3):
        self.max_age = max_age  # frames before dropping a lost track
        self.iou_threshold = iou_threshold
        self.tracks = {}  # track_id -> Track
        self.next_id = 1

    def update(self, raw_detections):
        """
        Match new detections to existing tracks using IoU.

        Args:
            raw_detections: list of {"bbox": (x1,y1,x2,y2), "confidence": float}

        Returns:
            list of tracked detections with stable IDs
        """
        # Age all existing tracks
        for track in self.tracks.values():
            track["age"] += 1

        if not raw_detections:
            # Remove old tracks
            self._cleanup()
            return []

        # Compute IoU matrix between existing tracks and new detections
        track_ids = list(self.tracks.keys())
        track_boxes = [self.tracks[tid]["bbox"] for tid in track_ids]

        det_boxes = [d["bbox"] for d in raw_detections]
        matched_tracks = set()
        matched_dets = set()
        results = []

        if track_boxes and det_boxes:
            iou_matrix = self._compute_iou_matrix(track_boxes, det_boxes)

            # Greedy matching: assign each detection to the best track
            while True:
                if iou_matrix.size == 0:
                    break
                max_iou = iou_matrix.max()
                if max_iou < self.iou_threshold:
                    break

                ti, di = np.unravel_index(iou_matrix.argmax(), iou_matrix.shape)
                tid = track_ids[ti]

                prev_center = self._center(self.tracks[tid]["bbox"])
                new_bbox = raw_detections[di]["bbox"]
                new_center = self._center(new_bbox)

                self.tracks[tid]["prev_center"] = prev_center
                self.tracks[tid]["bbox"] = new_bbox
                self.tracks[tid]["center"] = new_center
                self.tracks[tid]["foot"] = (new_center[0], new_bbox[3])
                self.tracks[tid]["confidence"] = raw_detections[di]["confidence"]
                self.tracks[tid]["age"] = 0

                results.append({
                    "track_id": tid,
                    "bbox": new_bbox,
                    "center": new_center,
                    "foot": (new_center[0], new_bbox[3]),
                    "prev_center": prev_center,
                    "prev_foot": (prev_center[0], self.tracks[tid].get("prev_bbox", new_bbox)[3]),
                    "confidence": raw_detections[di]["confidence"]
                })
                self.tracks[tid]["prev_bbox"] = self.tracks[tid]["bbox"]

                matched_tracks.add(ti)
                matched_dets.add(di)
                iou_matrix[ti, :] = -1
                iou_matrix[:, di] = -1

        # Create new tracks for unmatched detections
        for di, det in enumerate(raw_detections):
            if di not in matched_dets:
                tid = self.next_id
                self.next_id += 1
                center = self._center(det["bbox"])
                foot = (center[0], det["bbox"][3])

                self.tracks[tid] = {
                    "bbox": det["bbox"],
                    "prev_bbox": det["bbox"],
                    "center": center,
                    "prev_center": center,
                    "foot": foot,
                    "confidence": det["confidence"],
                    "age": 0
                }

                results.append({
                    "track_id": tid,
                    "bbox": det["bbox"],
                    "center": center,
                    "foot": foot,
                    "prev_center": center,
                    "prev_foot": foot,
                    "confidence": det["confidence"]
                })

        self._cleanup()
        return results

    def _compute_iou_matrix(self, boxes_a, boxes_b):
        """Compute IoU between two lists of boxes."""
        matrix = np.zeros((len(boxes_a), len(boxes_b)))
        for i, a in enumerate(boxes_a):
            for j, b in enumerate(boxes_b):
                matrix[i, j] = self._iou(a, b)
        return matrix

    @staticmethod
    def _iou(box_a, box_b):
        """Compute Intersection over Union."""
        x1 = max(box_a[0], box_b[0])
        y1 = max(box_a[1], box_b[1])
        x2 = min(box_a[2], box_b[2])
        y2 = min(box_a[3], box_b[3])

        inter = max(0, x2 - x1) * max(0, y2 - y1)
        area_a = (box_a[2] - box_a[0]) * (box_a[3] - box_a[1])
        area_b = (box_b[2] - box_b[0]) * (box_b[3] - box_b[1])
        union = area_a + area_b - inter

        return inter / union if union > 0 else 0

    @staticmethod
    def _center(bbox):
        """Get center point of bounding box."""
        return ((bbox[0] + bbox[2]) // 2, (bbox[1] + bbox[3]) // 2)

    def _cleanup(self):
        """Remove tracks that have been lost for too long."""
        to_remove = [tid for tid, t in self.tracks.items() if t["age"] > self.max_age]
        for tid in to_remove:
            del self.tracks[tid]
