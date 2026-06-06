"""
CrowdSafe v2.0 — Analysis Engine
Batch processes video files for crowd analysis (no live alerts).
"""

import cv2
import time
import threading
import uuid
import json
import numpy as np

import config
import database as db
from detector import PersonDetector
from counter import process_crossings
from heatmap import HeatmapGenerator
from demographics import DemographicEstimator
from trajectory import TrajectoryRecorder
from dwell_tracker import DwellTracker


class AnalysisEngine:
    """Processes a video file at max speed for crowd analysis."""

    def __init__(self, event_callback=None):
        self.event_callback = event_callback
        self.current_run = None
        self.running = False
        self.progress = {"frame": 0, "total": 0, "pct": 0, "status": "idle"}
        self.results = None

    def start_analysis(self, video_path):
        """Start analyzing a video file in a background thread."""
        if self.running:
            return {"error": "Analysis already in progress"}

        # Validate video
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            return {"error": f"Cannot open video: {video_path}"}

        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS) or 30
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        duration = total_frames / fps if fps > 0 else 0
        cap.release()

        if total_frames < 1:
            return {"error": "Video has no frames"}

        # Pre-check: detect people in first 5 frames
        people_found = self._precheck(video_path)

        run_id = str(uuid.uuid4())[:8]
        self.current_run = {
            "run_id": run_id,
            "video_path": video_path,
            "total_frames": total_frames,
            "fps": fps,
            "width": width,
            "height": height,
            "duration_seconds": round(duration, 1),
            "people_detected_precheck": people_found
        }

        # Save run to DB
        try:
            db.create_analysis_run(run_id, video_path, total_frames)
        except Exception:
            pass

        self.running = True
        thread = threading.Thread(target=self._process, args=(video_path, run_id), daemon=True)
        thread.start()

        return {"status": "started", "run_id": run_id, "info": self.current_run,
                "warning": None if people_found else "No people detected in preview frames"}

    def _precheck(self, video_path):
        """Check first 5 frames for people."""
        cap = cv2.VideoCapture(video_path)
        detector = PersonDetector()
        found = False

        for _ in range(5):
            ret, frame = cap.read()
            if not ret:
                break
            frame = cv2.resize(frame, (config.FRAME_WIDTH, config.FRAME_HEIGHT))
            dets = detector.detect(frame)
            if len(dets) > 0:
                found = True
                break

        cap.release()
        return found

    def _process(self, video_path, run_id):
        """Main analysis loop — runs at max speed."""
        try:
            self._run_analysis(video_path, run_id)
        except Exception as e:
            print(f"[Analysis] Error: {e}")
            self.progress = {"frame": 0, "total": 0, "pct": 0, "status": "error", "error": str(e)}
        finally:
            self.running = False

    def _run_analysis(self, video_path, run_id):
        """Internal analysis implementation."""
        cap = cv2.VideoCapture(video_path)
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

        detector = PersonDetector()
        heatmap = HeatmapGenerator(config.FRAME_WIDTH, config.FRAME_HEIGHT)
        demographics = DemographicEstimator(config.FRAME_HEIGHT)
        trajectory = TrajectoryRecorder(config.FRAME_WIDTH, config.FRAME_HEIGHT)
        dwell = DwellTracker()

        # Load zone configs
        zones = db.get_zones()
        zone_configs = [{
            "id": z["id"], "line_x1": z["line_x1"], "line_y1": z["line_y1"],
            "line_x2": z["line_x2"], "line_y2": z["line_y2"],
            "normal_x": z["normal_x"], "normal_y": z["normal_y"]
        } for z in zones]

        # Stats accumulators
        total_entries = 0
        total_exits = 0
        peak_count = 0
        frame_counts = []
        hourly_data = {}
        start_time = time.time()

        frame_num = 0
        while cap.isOpened() and self.running:
            ret, frame = cap.read()
            if not ret:
                break

            frame = cv2.resize(frame, (config.FRAME_WIDTH, config.FRAME_HEIGHT))
            frame_num += 1

            # Update progress
            pct = round(frame_num / max(total, 1) * 100, 1)
            self.progress = {"frame": frame_num, "total": total, "pct": pct, "status": "processing"}

            # Push progress via SSE every 50 frames
            if frame_num % 50 == 0 and self.event_callback:
                self.event_callback({
                    "type": "analysis_progress",
                    "run_id": run_id,
                    "frame": frame_num,
                    "total": total,
                    "pct": pct
                })

            # Detect
            detections = detector.detect(frame)
            count = len(detections)
            frame_counts.append(count)
            peak_count = max(peak_count, count)

            # Heatmap
            heatmap.update(detections)

            # Demographics
            demographics.update(detections)

            # Trajectory
            trajectory.update(detections)

            # Dwell
            dwell.update(detections, zone_configs)

            # Crossings
            crossings = process_crossings(detections, zone_configs)
            for c in crossings:
                if c["direction"] == "ENTRY":
                    total_entries += 1
                else:
                    total_exits += 1

        cap.release()
        elapsed = time.time() - start_time

        # Build results
        avg_count = sum(frame_counts) / max(len(frame_counts), 1)
        self.results = {
            "run_id": run_id,
            "status": "completed",
            "video_path": video_path,
            "total_frames": frame_num,
            "processing_time_seconds": round(elapsed, 1),
            "fps_processed": round(frame_num / max(elapsed, 0.1), 1),
            "total_entries": total_entries,
            "total_exits": total_exits,
            "peak_person_count": peak_count,
            "avg_person_count": round(avg_count, 1),
            "demographics": demographics.get_cumulative(),
            "dwell_stats": dwell.get_stats(),
            "flow_vectors": trajectory.get_flow_vectors(),
            "bottlenecks": trajectory.get_bottlenecks()
        }

        # Update DB
        try:
            db.complete_analysis_run(run_id, json.dumps(self.results))
        except Exception:
            pass

        self.progress = {"frame": frame_num, "total": total, "pct": 100, "status": "completed"}

        if self.event_callback:
            self.event_callback({
                "type": "analysis_complete",
                "run_id": run_id,
                "results": self.results
            })

        print(f"[Analysis] Complete: {frame_num} frames in {elapsed:.1f}s "
              f"({self.results['fps_processed']} FPS)")

    def stop(self):
        """Stop a running analysis."""
        self.running = False

    def get_progress(self):
        """Get current analysis progress."""
        return dict(self.progress)

    def get_results(self):
        """Get results of the last completed analysis."""
        return self.results
