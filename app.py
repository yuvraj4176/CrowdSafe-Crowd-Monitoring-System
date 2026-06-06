"""
CrowdSafe v3.0 — Rapid Crisis Response Platform
Flask server, SSE streaming, video processing thread, threat intelligence, API routes.
"""

import cv2
import json
import time
import threading
import queue
import argparse
import webbrowser
import numpy as np
from flask import Flask, Response, render_template, request, jsonify, redirect, url_for, session

import config
import database as db
from detector import PersonDetector
from counter import process_crossings
from occupancy import OccupancyEngine
from alerts import AlertEngine
from heatmap import HeatmapGenerator
import staff as staff_mgr

# v2.0 imports
from surge_detector import SurgeDetector
from anomaly_detector import AnomalyDetector
from abandoned_detector import AbandonedObjectDetector
from dwell_tracker import DwellTracker
from trajectory import TrajectoryRecorder
from demographics import DemographicEstimator
from forecaster import CrowdForecaster
from evacuation import EvacuationManager
from timelapse import TimelapseGenerator
from analysis_engine import AnalysisEngine
import auth
from threat_intel import ThreatIntelEngine

# ─── Flask App ───────────────────────────────────────────────
app = Flask(__name__)

# ─── Shared State ────────────────────────────────────────────
detector = None
occupancy_engine = None
alert_engine = None
heatmap_gen = None
video_capture = None
processing_active = False

# SSE event queue — dashboard clients subscribe here
sse_queues = []  # list of Queue objects, one per connected client
sse_lock = threading.Lock()

# Latest annotated frame for video streaming
latest_frame = None
frame_lock = threading.Lock()

# Latest clean frame for zone drawing modal
latest_clean_frame = None
clean_frame_lock = threading.Lock()

# Signal to restart the processing loop with new settings
restart_request = None  # dict with 'source', 'width', 'height' when a restart is needed
restart_lock = threading.Lock()

# v2.0 engines
surge_detector = None
anomaly_det = None
abandoned_det = None
dwell_tracker = None
trajectory_rec = None
demographics_est = None
forecaster_engine = None
evacuation_mgr = None
timelapse_gen = None
analysis_eng = None
threat_intel = None


def push_sse_event(event):
    """Push an event to all connected SSE clients."""
    data = json.dumps(event)
    with sse_lock:
        dead = []
        for q in sse_queues:
            try:
                q.put_nowait(data)
            except queue.Full:
                dead.append(q)
        for q in dead:
            sse_queues.remove(q)


# ─── Video Processing Thread ────────────────────────────────

import threading

class VideoStream:
    """Background thread to read video frames and eliminate OpenCV buffer lag for live streams."""
    def __init__(self, source):
        import os
        # On Windows, try DirectShow first for webcams (MSMF can open but fail to read)
        if isinstance(source, int) and os.name == 'nt':
            self.stream = cv2.VideoCapture(source, cv2.CAP_DSHOW)
            if not self.stream.isOpened():
                self.stream = cv2.VideoCapture(source)
        else:
            self.stream = cv2.VideoCapture(source)
            if not self.stream.isOpened() and isinstance(source, int):
                self.stream = cv2.VideoCapture(source, cv2.CAP_DSHOW)

        self.stopped = False
        if not self.stream.isOpened():
            self.ret = False
            self.frame = None
            return

        # ── Performance tuning for webcams ──
        if isinstance(source, int):
            # Minimize internal buffer to prevent frame accumulation lag
            self.stream.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            # Hint the camera to deliver at our target FPS
            self.stream.set(cv2.CAP_PROP_FPS, config.TARGET_FPS)
            # Set capture resolution on the device itself (avoids software resize)
            self.stream.set(cv2.CAP_PROP_FRAME_WIDTH, config.FRAME_WIDTH)
            self.stream.set(cv2.CAP_PROP_FRAME_HEIGHT, config.FRAME_HEIGHT)
            # Use MJPEG codec on webcam for faster decode
            self.stream.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*'MJPG'))
            print(f"[VideoStream] Webcam tuned: buf=1, FPS={config.TARGET_FPS}, "
                  f"res={config.FRAME_WIDTH}x{config.FRAME_HEIGHT}, codec=MJPG")

        # Verify we can actually read a frame
        self.ret, self.frame = self.stream.read()
        if not self.ret:
            self.stream.release()
            return
            
        # Only use background thread for live streams (webcams and RTSP)
        # For video files, we want to process frame-by-frame synchronously
        if isinstance(source, int) or str(source).startswith("rtsp"):
            self.is_live = True
            self.thread = threading.Thread(target=self.update, daemon=True)
            self.thread.start()
        else:
            self.is_live = False

    def update(self):
        """Constantly read frames in the background to keep the buffer empty."""
        while not self.stopped:
            ret, frame = self.stream.read()
            if not ret:
                self.stopped = True
                self.ret = False
                break
            self.ret = ret
            self.frame = frame

    def read(self):
        if self.is_live:
            return self.ret, self.frame
        else:
            return self.stream.read()

    def isOpened(self):
        return self.stream.isOpened() and not self.stopped

    def release(self):
        self.stopped = True
        if getattr(self, 'is_live', False) and hasattr(self, 'thread'):
            self.thread.join(timeout=1.0)
        if hasattr(self, 'stream'):
            self.stream.release()

def open_video_source(source):
    """Open a video source and return the capture object."""
    cap = VideoStream(source)
    if not cap.isOpened() or not cap.ret:
        print(f"[App] ERROR: Cannot open video source or read frames: {source}")
        return None
    return cap


def processing_loop(source):
    """Main processing loop running in a background thread."""
    global video_capture, processing_active, latest_frame, latest_clean_frame, restart_request
    global detector, occupancy_engine, alert_engine, heatmap_gen
    global surge_detector, anomaly_det, abandoned_det, dwell_tracker
    global trajectory_rec, demographics_est, forecaster_engine, evacuation_mgr, timelapse_gen
    global threat_intel

    # Initialize components
    detector = PersonDetector()
    occupancy_engine = OccupancyEngine()
    alert_engine = AlertEngine(event_callback=push_sse_event)
    heatmap_gen = HeatmapGenerator(config.FRAME_WIDTH, config.FRAME_HEIGHT)

    # v2.0 engines
    surge_detector = SurgeDetector()
    anomaly_det = AnomalyDetector(event_callback=push_sse_event)
    abandoned_det = AbandonedObjectDetector(event_callback=push_sse_event)
    dwell_tracker = DwellTracker(db_module=db)
    trajectory_rec = TrajectoryRecorder(config.FRAME_WIDTH, config.FRAME_HEIGHT)
    demographics_est = DemographicEstimator(config.FRAME_HEIGHT)
    forecaster_engine = CrowdForecaster()
    evacuation_mgr = EvacuationManager(occupancy_engine, event_callback=push_sse_event)
    timelapse_gen = TimelapseGenerator()
    threat_intel = ThreatIntelEngine()

    # Open video source
    video_capture = open_video_source(source)

    processing_active = True
    last_snapshot_time = time.time()
    last_drift_time = time.time()
    last_clean_frame_time = time.time()
    loop_start_time = time.time()
    frame_interval = 1.0 / config.TARGET_FPS
    frame_counter = 0  # Used for frame-skipping optimizations

    print(f"[App] Processing started (source: {source})")

    while processing_active:
        loop_start = time.time()

        # Check for restart request (settings changed)
        with restart_lock:
            if restart_request is not None:
                req = restart_request
                restart_request = None

                # Apply new settings
                new_width = req.get('width', config.FRAME_WIDTH)
                new_height = req.get('height', config.FRAME_HEIGHT)
                new_source = req.get('source', source)
                new_mode = req.get('mode', config.APP_MODE)

                config.FRAME_WIDTH = new_width
                config.FRAME_HEIGHT = new_height
                source = new_source
                config.APP_MODE = new_mode

                print(f"[App] Applying new settings: {new_width}x{new_height}, source={source}, mode={new_mode}")

                # Re-create heatmap generator with new dimensions
                heatmap_gen = HeatmapGenerator(new_width, new_height)

                # Reopen video source
                if video_capture:
                    video_capture.release()
                    time.sleep(0.5)  # Hardware delay: let the current webcam free up properly
                video_capture = open_video_source(source)

                frame_interval = 1.0 / config.TARGET_FPS
                print(f"[App] Settings applied successfully")
                continue

        # Grab frame
        if video_capture and video_capture.isOpened():
            ret, frame = video_capture.read()
            if not ret:
                # Video file ended — stop playback (don't loop)
                if not isinstance(source, int):
                    # It's a file, not a webcam — show "Playback Complete" and wait
                    elapsed_min = int((time.time() - loop_start_time) // 60)
                    elapsed_sec = int((time.time() - loop_start_time) % 60)
                    end_frame = np.zeros((config.FRAME_HEIGHT, config.FRAME_WIDTH, 3), dtype=np.uint8)
                    end_frame[:] = (20, 20, 25)
                    cv2.putText(end_frame, "PLAYBACK COMPLETE", (140, 200),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 200, 150), 2)
                    cv2.putText(end_frame, f"Duration: {elapsed_min}m {elapsed_sec}s", (190, 250),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (150, 150, 150), 1)
                    cv2.putText(end_frame, "Change source in Settings to continue", (110, 300),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (100, 100, 100), 1)
                    with frame_lock:
                        latest_frame = end_frame
                    # Push event to dashboard
                    push_sse_event({"type": "video_ended", "timestamp": time.time()})
                    # Idle loop — wait for a restart request
                    while processing_active:
                        with restart_lock:
                            if restart_request is not None:
                                break
                        time.sleep(0.5)
                    continue
                else:
                    # Webcam glitch — retry
                    time.sleep(0.1)
                    continue
            frame = cv2.resize(frame, (config.FRAME_WIDTH, config.FRAME_HEIGHT))
        else:
            # Demo mode — generate a blank frame
            frame = np.zeros((config.FRAME_HEIGHT, config.FRAME_WIDTH, 3), dtype=np.uint8)
            t = time.time()
            cv2.putText(frame, "DEMO MODE - No Camera", (120, 220),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8, (100, 100, 100), 2)
            cv2.putText(frame, "Connect a camera or use --source video.mp4", (80, 260),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (80, 80, 80), 1)

        frame_counter += 1

        # Skip processing on some frames if PROCESS_EVERY_N > 1 (for very slow CPUs)
        if config.PROCESS_EVERY_N > 1 and (frame_counter % config.PROCESS_EVERY_N) != 0:
            # Still update the displayed frame (no processing lag visible)
            with frame_lock:
                latest_frame = frame
            elapsed = time.time() - loop_start
            if elapsed < frame_interval:
                time.sleep(frame_interval - elapsed)
            continue

        # Store clean frame for drawing UI (only every 2 seconds — not needed per frame)
        now_cf = time.time()
        if now_cf - last_clean_frame_time >= 2.0:
            with clean_frame_lock:
                latest_clean_frame = frame.copy()
            last_clean_frame_time = now_cf

        # Step 1: Detect & track people
        detections = detector.detect(frame)

        # Step 2: Update heatmap
        heatmap_gen.update(detections)

        # Step 3: Check line crossings
        zone_configs = occupancy_engine.get_zone_configs()
        crossing_events = process_crossings(detections, zone_configs)

        # Step 4: Process crossings & evaluate alerts
        for event in crossing_events:
            zone_state = occupancy_engine.process_crossing(
                event["zone_id"], event["direction"], event["confidence"]
            )
            if zone_state:
                alert_engine.evaluate(zone_state)

                # Push crossing event to SSE
                push_sse_event({
                    "type": "crossing",
                    "zone_id": event["zone_id"],
                    "zone_name": zone_state["name"],
                    "direction": event["direction"],
                    "timestamp": time.time()
                })

        # Step 4.5: Instant Polygon Occupancy
        # Count people physically inside the polygon for instant UI updates
        for z_conf in zone_configs:
            poly_pts = z_conf.get("polygon_points", [])
            inside_count = 0
            if len(poly_pts) >= 3:
                poly_arr = np.array([[p["x"], p["y"]] for p in poly_pts], np.int32)
                for d in detections:
                    if "bbox" in d:
                        x1, y1, x2, y2 = d["bbox"]
                        cx = (x1 + x2) / 2
                        cy = y2
                        if cv2.pointPolygonTest(poly_arr, (cx, cy), False) >= 0:
                            inside_count += 1
            else:
                # Fallback: if no polygon is drawn, assume the whole frame is the zone
                inside_count = len(detections)
                
            changed = occupancy_engine.update_polygon_occupancy(z_conf["id"], inside_count)
            if changed:
                state = occupancy_engine.get_zone_state(z_conf["id"])
                if state:
                    alert_engine.evaluate(state)

        # ─── v2.0 Steps ────────────────────────────────
        # Step 4a: Trajectory recording
        if trajectory_rec:
            trajectory_rec.update(detections)

        # Step 4b: Demographics
        if demographics_est:
            demographics_est.update(detections)

        # Step 4c: Dwell time tracking
        if dwell_tracker:
            loitering_events = dwell_tracker.update(detections, zone_configs)
            for le in loitering_events:
                push_sse_event(le)

        # Step 4d: Anomaly detection
        if anomaly_det:
            anomalies = anomaly_det.update(detections)
            for a in anomalies:
                try:
                    db.record_anomaly(None, a["anomaly_type"], a["description"],
                                      a.get("track_id", -1), a.get("severity", "MEDIUM"))
                except Exception:
                    pass

        # Step 4e: Surge detection
        if surge_detector and config.APP_MODE == "live":
            all_states = occupancy_engine.get_all_states()
            for zid, state in all_states.items():
                surge_detector.update_density(zid, state["density_pct"])
                surge = surge_detector.check_surge(zid)
                if surge:
                    push_sse_event(surge)
                    try:
                        db.record_anomaly(zid, "SURGE", f"Density surge: {surge['delta_pct']}%")
                    except Exception:
                        pass

            # Optical flow for mass movement (throttled — expensive operation)
            if frame_counter % config.SKIP_OPTICAL_FLOW_N == 0:
                flow_event = surge_detector.compute_optical_flow(frame)
                if flow_event:
                    push_sse_event(flow_event)

        # Step 4f: Abandoned object detection (live mode only, throttled)
        if abandoned_det and config.APP_MODE == "live" and frame_counter % config.SKIP_ABANDONED_N == 0:
            person_boxes = [d["bbox"] for d in detections if "bbox" in d]
            abandoned_det.update(frame, person_boxes)

        # Step 4g: Timelapse capture
        if timelapse_gen:
            alert_levels = alert_engine.get_all_levels() if alert_engine else {}
            max_level = max(alert_levels.values(), default="NORMAL") if alert_levels else "NORMAL"
            timelapse_gen.capture(frame, len(detections), max_level)

        # Step 5: Push periodic zone updates to SSE (every 1s)
        if int(time.time()) != int(loop_start - 1):
            all_states = occupancy_engine.get_all_states()
            alert_levels = alert_engine.get_all_levels()
            zone_updates = []
            for zid, state in all_states.items():
                zone_staff = db.get_staff_for_zone(zid)
                zone_updates.append({
                    "zone_id": zid,
                    "name": state["name"],
                    "occupancy": state["occupancy"],
                    "capacity": state["capacity"],
                    "density_pct": state["density_pct"],
                    "trend": state["trend"],
                    "alert_level": alert_levels.get(zid, "NORMAL"),
                    "entries": state["entries"],
                    "exits": state["exits"],
                    "staff": [s["name"] for s in zone_staff]
                })
            push_sse_event({"type": "zone_update", "zones": zone_updates})

            # v3.0: Feed threat intelligence engine
            if threat_intel:
                threat_intel.update_occupancy_signal(all_states, alert_levels)
                if anomaly_det:
                    recent_anomalies = anomaly_det.get_recent()
                    threat_intel.update_anomaly_signal(recent_anomalies)
                if surge_detector:
                    threat_intel.update_surge_signal(surge_detector.get_active_surges() if hasattr(surge_detector, 'get_active_surges') else {})
                if abandoned_det:
                    threat_intel.update_abandoned_signal(abandoned_det.get_active_objects())
                threat_intel.compute()

        # Step 6: Draw annotations on frame (no heatmap overlay on live feed)
        annotated = draw_annotations(frame, detections, zone_configs, crossing_events)

        # Store latest frame for video streaming (clean, without heatmap)
        with frame_lock:
            latest_frame = annotated

        # Step 7: Periodic tasks
        now = time.time()

        # Save snapshots every 2 minutes
        if now - last_snapshot_time >= config.SNAPSHOT_INTERVAL:
            occupancy_engine.save_snapshots()
            last_snapshot_time = now

        # Save heatmap snapshot
        if heatmap_gen.should_save_snapshot():
            heatmap_gen.save_snapshot()

        # Drift correction
        if now - last_drift_time >= config.DRIFT_CORRECTION_INTERVAL:
            if video_capture and video_capture.isOpened():
                count = detector.count_people(frame)
                # For simplicity, apply to first zone
                zones = occupancy_engine.get_zone_configs()
                if zones:
                    occupancy_engine.correct_drift(zones[0]["id"], count)
                    # Evaluate alerts after drift correction (occupancy may have jumped)
                    corrected_state = occupancy_engine.get_zone_state(zones[0]["id"])
                    if corrected_state:
                        alert_engine.evaluate(corrected_state)
            last_drift_time = now

        # Throttle to target FPS
        elapsed = time.time() - loop_start
        if elapsed < frame_interval:
            time.sleep(frame_interval - elapsed)

    if video_capture:
        video_capture.release()
    print("[App] Processing stopped")


def draw_annotations(frame, detections, zones, crossings):
    """Draw bounding boxes, boundary lines, polygon zones, and crossing indicators."""
    annotated = frame.copy()

    # Zone colors (cycle through for multiple zones)
    zone_colors = [
        (0, 255, 255),   # Cyan
        (255, 200, 0),   # Gold
        (0, 200, 255),   # Orange-ish
        (200, 100, 255), # Purple
        (100, 255, 100), # Light green
    ]

    for zi, zone in enumerate(zones):
        color = zone_colors[zi % len(zone_colors)]

        # Draw polygon boundary if defined
        polygon_json = zone.get("polygon_points", "[]")
        try:
            import json as _json
            poly_pts = _json.loads(polygon_json) if isinstance(polygon_json, str) else polygon_json
        except Exception:
            poly_pts = []

        if poly_pts and len(poly_pts) >= 3:
            pts = np.array([[p["x"], p["y"]] for p in poly_pts], dtype=np.int32)
            # Semi-transparent fill
            overlay = annotated.copy()
            cv2.fillPoly(overlay, [pts], color)
            cv2.addWeighted(overlay, 0.15, annotated, 0.85, 0, annotated)
            # Polygon border
            cv2.polylines(annotated, [pts], isClosed=True, color=color, thickness=2)
            # Zone name label at top of polygon
            top_pt = pts[pts[:, 1].argmin()]
            cv2.putText(annotated, zone.get("name", "Zone"), (top_pt[0], top_pt[1] - 8),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)

        # Draw crossing line
        pt1 = (zone["line_x1"], zone["line_y1"])
        pt2 = (zone["line_x2"], zone["line_y2"])
        cv2.line(annotated, pt1, pt2, color, 2)

        # Draw normal arrow (entry direction indicator)
        mid = ((pt1[0] + pt2[0]) // 2, (pt1[1] + pt2[1]) // 2)
        arrow_end = (
            int(mid[0] + zone["normal_x"] * 30),
            int(mid[1] + zone["normal_y"] * 30)
        )
        cv2.arrowedLine(annotated, mid, arrow_end, color, 1, tipLength=0.4)

    # Draw bounding boxes
    for det in detections:
        bbox = det["bbox"]
        cv2.rectangle(annotated, (bbox[0], bbox[1]), (bbox[2], bbox[3]),
                       (0, 255, 0), 2)
        # Track ID
        cv2.putText(annotated, f"#{det['track_id']}",
                     (bbox[0], bbox[1] - 5),
                     cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 0), 1)

    # Flash indicator for crossings
    for cross in crossings:
        color = (0, 255, 0) if cross["direction"] == "ENTRY" else (0, 0, 255)
        label = f"+1 ENTRY" if cross["direction"] == "ENTRY" else "-1 EXIT"
        cv2.putText(annotated, label, (10, 30),
                     cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)

    # FPS and status overlay
    cv2.putText(annotated, f"Persons: {len(detections)}", (10, annotated.shape[0] - 40),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1)

    return annotated


# ─── Video Stream Route ─────────────────────────────────────

def generate_video():
    """MJPEG video stream generator."""
    while True:
        with frame_lock:
            if latest_frame is not None:
                _, jpeg = cv2.imencode('.jpg', latest_frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
                frame_bytes = jpeg.tobytes()
            else:
                # Blank frame
                blank = np.zeros((config.FRAME_HEIGHT, config.FRAME_WIDTH, 3), dtype=np.uint8)
                cv2.putText(blank, "Waiting for video...", (160, 240),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.8, (100, 100, 100), 2)
                _, jpeg = cv2.imencode('.jpg', blank)
                frame_bytes = jpeg.tobytes()

        yield (b'--frame\r\n'
               b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')
        time.sleep(1.0 / config.TARGET_FPS)


@app.route('/video_feed')
def video_feed():
    """MJPEG video stream endpoint."""
    return Response(generate_video(),
                    mimetype='multipart/x-mixed-replace; boundary=frame')


# ─── Separate Heatmap Feed ──────────────────────────────────

def generate_heatmap():
    """Generate a standalone heatmap image stream."""
    while True:
        if heatmap_gen:
            # Create a blank dark background
            bg = np.zeros((config.FRAME_HEIGHT, config.FRAME_WIDTH, 3), dtype=np.uint8)
            bg[:] = (20, 20, 25)  # Dark background

            # Apply heatmap overlay onto the dark background
            blurred = cv2.GaussianBlur(heatmap_gen.accumulator, (51, 51), 0)
            max_val = blurred.max()
            if max_val > 0.01:
                normalized = np.uint8(255 * blurred / max_val)
                colored = cv2.applyColorMap(normalized, cv2.COLORMAP_JET)
                mask = normalized > 10
                mask_3ch = np.stack([mask, mask, mask], axis=-1)
                bg[mask_3ch] = colored[mask_3ch]

            # Add label
            cv2.putText(bg, "HEATMAP", (10, 25),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 200), 1)

            _, jpeg = cv2.imencode('.jpg', bg, [cv2.IMWRITE_JPEG_QUALITY, 80])
            frame_bytes = jpeg.tobytes()
        else:
            blank = np.zeros((config.FRAME_HEIGHT, config.FRAME_WIDTH, 3), dtype=np.uint8)
            cv2.putText(blank, "Heatmap not available", (120, 240),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (100, 100, 100), 2)
            _, jpeg = cv2.imencode('.jpg', blank)
            frame_bytes = jpeg.tobytes()

        yield (b'--frame\r\n'
               b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')
        time.sleep(0.5)  # Heatmap updates at 2 FPS (no need for high rate)


@app.route('/heatmap_feed')
def heatmap_feed():
    """Separate heatmap MJPEG stream endpoint."""
    return Response(generate_heatmap(),
                    mimetype='multipart/x-mixed-replace; boundary=frame')


@app.route('/api/frame/clean')
def get_clean_frame():
    """Return a single unannotated frame for drawing UI."""
    with clean_frame_lock:
        if latest_clean_frame is not None:
            _, jpeg = cv2.imencode('.jpg', latest_clean_frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            return Response(jpeg.tobytes(), mimetype='image/jpeg')
        else:
            # Return a blank frame if not ready
            blank = np.zeros((config.FRAME_HEIGHT, config.FRAME_WIDTH, 3), dtype=np.uint8)
            cv2.putText(blank, "Camera not ready...", (160, 240),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8, (100, 100, 100), 2)
            _, jpeg = cv2.imencode('.jpg', blank)
            return Response(jpeg.tobytes(), mimetype='image/jpeg')


# ─── SSE Stream ──────────────────────────────────────────────

@app.route('/stream')
def stream():
    """Server-Sent Events endpoint for real-time updates."""
    def event_stream():
        q = queue.Queue(maxsize=100)
        with sse_lock:
            sse_queues.append(q)
        try:
            while True:
                try:
                    data = q.get(timeout=30)
                    yield f"data: {data}\n\n"
                except queue.Empty:
                    # Send keepalive
                    yield f"data: {json.dumps({'type': 'keepalive'})}\n\n"
        except GeneratorExit:
            with sse_lock:
                if q in sse_queues:
                    sse_queues.remove(q)

    return Response(event_stream(), content_type='text/event-stream',
                    headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})


# ─── Page Routes ─────────────────────────────────────────────

@app.route('/')
def index():
    """Main dashboard page."""
    zones = occupancy_engine.get_all_states() if occupancy_engine else {}
    alert_levels = alert_engine.get_all_levels() if alert_engine else {}
    zone_list = []
    for zid, state in zones.items():
        zone_staff = db.get_staff_for_zone(zid)
        zone_list.append({
            **state,
            "alert_level": alert_levels.get(zid, "NORMAL"),
            "staff": [s["name"] for s in zone_staff]
        })
    return render_template('dashboard.html',
                           zones=zone_list)


@app.route('/alerts')
def alerts_page():
    """Alert center page."""
    active = db.get_active_alerts()
    history = db.get_alert_history(limit=50)
    return render_template('alerts.html',
                           active_alerts=active,
                           alert_history=history,
                           unacked_count=len(active))


@app.route('/analytics')
def analytics_page():
    """Analytics page."""
    zones = db.get_zones()
    stats = db.get_today_stats()
    total_occ = occupancy_engine.get_total_occupancy() if occupancy_engine else 0
    return render_template('analytics.html',
                           zones=zones,
                           stats=stats,
                           total_occupancy=total_occ)


@app.route('/staff')
def staff_page():
    """Staff management page."""
    roster = staff_mgr.get_roster()
    zones = db.get_zones()
    coverage = staff_mgr.get_zone_coverage()
    return render_template('staff.html',
                           roster=roster,
                           zones=zones,
                           coverage=coverage)


@app.route('/settings')
def settings_page():
    """Settings page."""
    zones = db.get_zones()
    settings = db.get_all_settings()
    return render_template('settings.html',
                           zones=zones,
                           settings=settings)


# ─── API Routes ──────────────────────────────────────────────

@app.route('/api/zones')
def api_zones():
    """Get all zones with current state."""
    if occupancy_engine is None:
        return jsonify([])
    states = occupancy_engine.get_all_states()
    levels = alert_engine.get_all_levels() if alert_engine else {}
    result = []
    for zid, state in states.items():
        zone_staff = db.get_staff_for_zone(zid)
        result.append({
            **state,
            "alert_level": levels.get(zid, "NORMAL"),
            "staff": [{"name": s["name"], "role": s["role"]} for s in zone_staff],
            "trend_history": []  # Don't send full history
        })
    return jsonify(result)


@app.route('/api/zones/<zone_id>/override', methods=['POST'])
def api_override(zone_id):
    """Manual occupancy override."""
    data = request.json
    new_count = data.get("occupancy", 0)
    if occupancy_engine:
        occupancy_engine.override_occupancy(zone_id, int(new_count))
    return jsonify({"status": "ok"})


@app.route('/api/alerts/<int:alert_id>/ack', methods=['POST'])
def api_ack_alert(alert_id):
    """Acknowledge an alert."""
    data = request.json or {}
    staff_name = data.get("staff_name", "Staff")
    if alert_engine:
        alert_engine.acknowledge(alert_id, staff_name)
    return jsonify({"status": "ok"})


@app.route('/api/heatmap/toggle', methods=['POST'])
def api_toggle_heatmap():
    """Toggle heatmap data collection."""
    if heatmap_gen:
        enabled = heatmap_gen.toggle()
        return jsonify({"enabled": enabled})
    return jsonify({"enabled": False})


@app.route('/api/analytics/hourly')
def api_hourly():
    """Hourly crossing data for charts."""
    zone_id = request.args.get('zone_id')
    data = db.get_hourly_crossings(zone_id)
    return jsonify(data)


@app.route('/api/analytics/snapshots')
def api_snapshots():
    """Snapshot data for occupancy over time chart."""
    zone_id = request.args.get('zone_id')
    hours = int(request.args.get('hours', 8))
    if zone_id:
        data = db.get_snapshots(zone_id, hours)
    else:
        # Get for all zones
        zones = db.get_zones()
        data = {}
        for z in zones:
            data[z["id"]] = {
                "name": z["name"],
                "snapshots": db.get_snapshots(z["id"], hours)
            }
    return jsonify(data)


@app.route('/api/analytics/stats')
def api_stats():
    """Today's summary stats."""
    stats = db.get_today_stats()
    stats["current_total"] = occupancy_engine.get_total_occupancy() if occupancy_engine else 0
    return jsonify(stats)


# ─── Staff API ───────────────────────────────────────────────

@app.route('/api/staff', methods=['GET'])
def api_get_staff():
    """Get all staff."""
    return jsonify(staff_mgr.get_roster())


@app.route('/api/staff', methods=['POST'])
def api_add_staff():
    """Add a new staff member."""
    data = request.json
    staff_id = staff_mgr.add_staff(
        name=data.get("name", "New Staff"),
        role=data.get("role", "Guard"),
        email=data.get("email", ""),
        phone=data.get("phone", ""),
        assigned_zone=data.get("assigned_zone")
    )
    return jsonify({"status": "ok", "id": staff_id})


@app.route('/api/staff/<staff_id>', methods=['PUT'])
def api_update_staff(staff_id):
    """Update staff details."""
    data = request.json
    staff_mgr.update_staff(staff_id, **data)
    return jsonify({"status": "ok"})


@app.route('/api/staff/<staff_id>', methods=['DELETE'])
def api_delete_staff(staff_id):
    """Remove a staff member."""
    staff_mgr.remove_staff(staff_id)
    return jsonify({"status": "ok"})


# ─── Zone Config API ────────────────────────────────────────

@app.route('/api/zones/create', methods=['POST'])
def api_create_zone():
    """Create a new zone."""
    data = request.json
    zone_id = db.create_zone(
        name=data.get("name", "New Zone"),
        capacity=int(data.get("capacity", 50)),
        warning_pct=int(data.get("warning_pct", 80)),
        critical_pct=int(data.get("critical_pct", 95)),
        line_x1=int(data.get("line_x1", 0)),
        line_y1=int(data.get("line_y1", 240)),
        line_x2=int(data.get("line_x2", 640)),
        line_y2=int(data.get("line_y2", 240)),
        normal_x=float(data.get("normal_x", 0.0)),
        normal_y=float(data.get("normal_y", -1.0))
    )
    if occupancy_engine:
        occupancy_engine.reload_zones()
    return jsonify({"status": "ok", "id": zone_id})


@app.route('/api/zones/<zone_id>/update', methods=['PUT'])
def api_update_zone(zone_id):
    """Update zone configuration."""
    data = request.json
    db.update_zone(zone_id, **data)
    if occupancy_engine:
        occupancy_engine.reload_zones()
    return jsonify({"status": "ok"})


@app.route('/api/zones/<zone_id>/delete', methods=['DELETE'])
def api_delete_zone(zone_id):
    """Delete a zone."""
    db.delete_zone(zone_id)
    if occupancy_engine:
        occupancy_engine.reload_zones()
    return jsonify({"status": "ok"})


# ─── Settings API ────────────────────────────────────────────

@app.route('/api/settings', methods=['POST'])
def api_save_settings():
    """Save settings and apply runtime changes."""
    global restart_request
    data = request.json

    # Read OLD values BEFORE saving so we can detect changes
    old_source = db.get_setting('source_path', '')
    old_resolution = db.get_setting('resolution', f'{config.FRAME_WIDTH}x{config.FRAME_HEIGHT}')
    old_fps = db.get_setting('fps', str(config.TARGET_FPS))

    # Strip quotes from source path if it's a string, as users often paste paths with quotes
    if 'source_path' in data and isinstance(data['source_path'], str):
        data['source_path'] = data['source_path'].strip(' "\'')

    # Now save all new values to DB
    for key, value in data.items():
        db.set_setting(key, value)

    # Check if resolution or source changed — trigger a restart of the processing loop
    needs_restart = False
    new_width = config.FRAME_WIDTH
    new_height = config.FRAME_HEIGHT
    new_source = None

    if 'resolution' in data and data['resolution'] != old_resolution:
        try:
            parts = data['resolution'].split('x')
            w, h = int(parts[0]), int(parts[1])
            if w != config.FRAME_WIDTH or h != config.FRAME_HEIGHT:
                new_width = w
                new_height = h
                needs_restart = True
                print(f"[Settings] Resolution changed to {w}x{h}")
        except (ValueError, IndexError):
            pass

    if 'source_path' in data:
        new_path = data['source_path'].strip()
        if new_path != old_source:
            try:
                new_source = int(new_path)
                new_mode = "live"
            except (ValueError, TypeError):
                new_source = new_path
                new_mode = "analysis" if not new_source.startswith("rtsp") else "live"
            needs_restart = True
            print(f"[Settings] Video source changed to {new_source} (mode: {new_mode})")

    if 'fps' in data and data['fps'] != old_fps:
        try:
            new_fps = int(data['fps'])
            if new_fps != config.TARGET_FPS:
                config.TARGET_FPS = new_fps
                needs_restart = True
                print(f"[Settings] FPS changed to {new_fps}")
        except (ValueError, TypeError):
            pass

    if needs_restart:
        with restart_lock:
            restart_request = {
                'width': new_width,
                'height': new_height,
            }
            if new_source is not None:
                restart_request['source'] = new_source
                restart_request['mode'] = new_mode

    return jsonify({"status": "ok", "restarted": needs_restart})


# ─── v3.0 Page Routes ───────────────────────────────────────

@app.route('/command-center')
def command_center_page():
    """Unified Command Center — single-screen situation room."""
    zones = occupancy_engine.get_all_states() if occupancy_engine else {}
    alert_levels = alert_engine.get_all_levels() if alert_engine else {}
    zone_list = []
    for zid, state in zones.items():
        zone_staff = db.get_staff_for_zone(zid)
        zone_list.append({
            **state,
            "alert_level": alert_levels.get(zid, "NORMAL"),
            "staff": [s["name"] for s in zone_staff]
        })
    roster = staff_mgr.get_roster()
    return render_template('command_center.html',
                           zones=zone_list,
                           zone_count=len(zone_list),
                           staff_count=len(roster))


@app.route('/sos')
def sos_page():
    """Guest-facing SOS emergency reporting page."""
    return render_template('sos.html')


@app.route('/api/threat-level')
def api_threat_level():
    """Get current composite threat level."""
    if threat_intel:
        return jsonify(threat_intel.get_threat_level())
    return jsonify({"score": 0, "level": "LEVEL_1", "level_label": "NORMAL",
                    "level_color": "green", "signals": {}, "active_sos_count": 0,
                    "sos_reports": [], "history": []})


@app.route('/api/sos', methods=['POST'])
def api_sos_report():
    """Receive a guest SOS report."""
    data = request.json or {}
    report = {
        "emergency_type": data.get("emergency_type", "general"),
        "severity": data.get("severity", "medium"),
        "description": data.get("description", ""),
        "location": data.get("location", "Unknown")
    }
    if threat_intel:
        threat_intel.record_sos(report)
    # Also push as SSE event so Command Center sees it instantly
    push_sse_event({
        "type": "sos_report",
        "emergency_type": report["emergency_type"],
        "severity": report["severity"],
        "description": report["description"],
        "location": report["location"],
        "timestamp": time.time()
    })
    # Create an incident record
    try:
        db.create_incident(
            zone_id=None,
            incident_type=f"SOS: {report['emergency_type']}",
            description=f"[Guest SOS] {report['description']} — Location: {report['location']}",
            severity=report['severity'].upper(),
            reported_by="Guest (Anonymous)"
        )
    except Exception:
        pass
    return jsonify({"status": "received", "message": "SOS alert sent to security team"})


@app.route('/api/sos/resolve', methods=['POST'])
def api_sos_resolve():
    """Resolve an SOS report."""
    data = request.json or {}
    idx = data.get("index", -1)
    if threat_intel:
        threat_intel.resolve_sos(idx)
    return jsonify({"status": "ok"})


# ─── v2.0 Page Routes ───────────────────────────────────────

@app.route('/analysis')
def analysis_page():
    """Video analysis page."""
    runs = db.get_analysis_runs()
    return render_template('analysis.html', runs=runs)


@app.route('/incidents')
def incidents_page():
    """Incident management page."""
    open_incidents = db.get_incidents(status="open")
    all_incidents = db.get_incidents(limit=100)
    zones = db.get_zones()
    return render_template('incidents.html',
                           open_incidents=open_incidents,
                           all_incidents=all_incidents,
                           zones=zones)


@app.route('/evacuation')
def evacuation_page():
    """Evacuation management page."""
    status = evacuation_mgr.get_status() if evacuation_mgr else {"active": False, "routes": []}
    return render_template('evacuation.html', evac_status=status)


@app.route('/timelapse')
def timelapse_page():
    """Timelapse replay page."""
    frame_count = timelapse_gen.get_frame_count() if timelapse_gen else 0
    moments = timelapse_gen.get_key_moments() if timelapse_gen else []
    return render_template('timelapse.html', frame_count=frame_count, moments=moments)


@app.route('/login')
def login_page():
    """Login page."""
    if not config.RBAC_ENABLED:
        return redirect('/')
    return render_template('login.html')


# ─── v2.0 API Routes ────────────────────────────────────────

@app.route('/api/analysis/start', methods=['POST'])
def api_start_analysis():
    """Start a video analysis run."""
    global analysis_eng
    data = request.json or {}
    video_path = data.get("video_path", "")
    if not video_path:
        return jsonify({"error": "video_path required"}), 400
    if analysis_eng is None:
        analysis_eng = AnalysisEngine(event_callback=push_sse_event)
    result = analysis_eng.start_analysis(video_path)
    return jsonify(result)


@app.route('/api/analysis/progress')
def api_analysis_progress():
    return jsonify(analysis_eng.get_progress() if analysis_eng else {"status": "idle"})


@app.route('/api/analysis/results')
def api_analysis_results():
    return jsonify(analysis_eng.get_results() if analysis_eng else None)


@app.route('/api/analysis/runs')
def api_analysis_runs():
    return jsonify(db.get_analysis_runs())


@app.route('/api/analysis/runs/<run_id>')
def api_analysis_run(run_id):
    run = db.get_analysis_run(run_id)
    return jsonify(run) if run else (jsonify({"error": "not found"}), 404)


@app.route('/api/anomalies')
def api_anomalies():
    return jsonify(db.get_anomaly_events(limit=50))


@app.route('/api/demographics')
def api_demographics():
    if demographics_est:
        return jsonify(demographics_est.get_cumulative())
    return jsonify({"child": 0, "adult": 0, "elderly": 0})


@app.route('/api/dwell/<zone_id>')
def api_dwell(zone_id):
    if dwell_tracker:
        return jsonify(dwell_tracker.get_stats(zone_id))
    return jsonify({"avg": 0, "count": 0})


@app.route('/api/dwell/all')
def api_dwell_all():
    if dwell_tracker:
        return jsonify(dwell_tracker.get_stats())
    return jsonify({"avg": 0, "count": 0})


@app.route('/api/trajectory')
def api_trajectory():
    if trajectory_rec:
        return jsonify({
            "flow_vectors": trajectory_rec.get_flow_vectors(),
            "bottlenecks": trajectory_rec.get_bottlenecks(),
            "paths": {str(k): v for k, v in trajectory_rec.get_all_paths().items()}
        })
    return jsonify({"flow_vectors": [], "bottlenecks": [], "paths": {}})


@app.route('/api/forecast/<zone_id>')
def api_forecast(zone_id):
    if forecaster_engine:
        return jsonify({
            "predictions": forecaster_engine.predict(zone_id),
            "peak": forecaster_engine.get_peak_prediction(zone_id)
        })
    return jsonify({"predictions": [], "peak": {"time": "--", "occupancy": 0}})


@app.route('/api/surge/status')
def api_surge_status():
    if surge_detector:
        return jsonify(surge_detector.get_status())
    return jsonify({})


@app.route('/api/evacuation/activate', methods=['POST'])
def api_evac_activate():
    if evacuation_mgr:
        data = request.json or {}
        return jsonify(evacuation_mgr.activate(data.get("activated_by", "Dashboard")))
    return jsonify({"error": "not available"})


@app.route('/api/evacuation/deactivate', methods=['POST'])
def api_evac_deactivate():
    if evacuation_mgr:
        data = request.json or {}
        return jsonify(evacuation_mgr.deactivate(data.get("deactivated_by", "Dashboard")))
    return jsonify({"error": "not available"})


@app.route('/api/evacuation/status')
def api_evac_status():
    if evacuation_mgr:
        return jsonify(evacuation_mgr.get_status())
    return jsonify({"active": False})


@app.route('/api/incidents', methods=['GET'])
def api_get_incidents():
    status = request.args.get("status")
    return jsonify(db.get_incidents(status=status))


@app.route('/api/incidents', methods=['POST'])
def api_create_incident():
    data = request.json or {}
    inc_id = db.create_incident(
        zone_id=data.get("zone_id"),
        incident_type=data.get("type", "general"),
        description=data.get("description", ""),
        severity=data.get("severity", "MEDIUM"),
        reported_by=data.get("reported_by", "Dashboard User")
    )
    return jsonify({"status": "ok", "id": inc_id})


@app.route('/api/incidents/<int:incident_id>', methods=['PUT'])
def api_update_incident(incident_id):
    data = request.json or {}
    db.update_incident(incident_id, **data)
    return jsonify({"status": "ok"})


@app.route('/api/capacity-schedule/<zone_id>', methods=['GET'])
def api_get_schedule(zone_id):
    return jsonify(db.get_capacity_schedule(zone_id))


@app.route('/api/capacity-schedule', methods=['POST'])
def api_set_schedule():
    data = request.json or {}
    db.set_capacity_schedule(
        data["zone_id"], data["day_of_week"],
        data["start_time"], data["end_time"], data["capacity"]
    )
    return jsonify({"status": "ok"})


@app.route('/api/cameras', methods=['GET'])
def api_get_cameras():
    return jsonify(db.get_cameras())


@app.route('/api/cameras', methods=['POST'])
def api_add_camera():
    data = request.json or {}
    cam_id = db.create_camera(data.get("name", "Camera"), data.get("source", "0"))
    return jsonify({"status": "ok", "id": cam_id})


@app.route('/api/cameras/<cam_id>', methods=['DELETE'])
def api_delete_camera(cam_id):
    db.delete_camera(cam_id)
    return jsonify({"status": "ok"})


@app.route('/api/timelapse/info')
def api_timelapse_info():
    if timelapse_gen:
        return jsonify({
            "frame_count": timelapse_gen.get_frame_count(),
            "moments": timelapse_gen.get_key_moments(),
            "metadata": timelapse_gen.get_metadata()[-20:]  # last 20
        })
    return jsonify({"frame_count": 0})


@app.route('/timelapse_feed')
def timelapse_feed():
    """MJPEG stream of timelapse frames."""
    if timelapse_gen:
        start = int(request.args.get("start", 0))
        end = request.args.get("end")
        end = int(end) if end else None
        return Response(timelapse_gen.generate_timelapse_stream(start, end),
                        mimetype='multipart/x-mixed-replace; boundary=frame')
    return Response("No timelapse data", status=404)


@app.route('/api/auth/login', methods=['POST'])
def api_login():
    data = request.json or {}
    user = auth.login(data.get("name", ""), data.get("pin", ""))
    if user:
        session["user"] = {"name": user["name"], "role": user["role"], "id": user["id"]}
        return jsonify({"status": "ok", "role": user["role"], "name": user["name"]})
    return jsonify({"error": "Invalid credentials"}), 401


@app.route('/api/auth/logout', methods=['POST'])
def api_logout():
    session.pop("user", None)
    return jsonify({"status": "ok"})


@app.route('/api/auth/check')
def api_auth_check():
    user = auth.get_current_user()
    return jsonify({"user": user})


@app.route('/api/users', methods=['GET'])
def api_get_users():
    users = db.get_all_users()
    return jsonify([{"id": u["id"], "name": u["name"], "role": u["role"]} for u in users])


@app.route('/api/users', methods=['POST'])
def api_add_user():
    data = request.json or {}
    uid = db.create_user(data.get("name", "User"), data.get("role", "viewer"),
                         auth.hash_pin(data.get("pin", "0000")))
    return jsonify({"status": "ok", "id": uid})


@app.route('/api/users/<user_id>', methods=['DELETE'])
def api_delete_user(user_id):
    db.delete_user(user_id)
    return jsonify({"status": "ok"})
@app.route('/api/abandoned-objects')
def api_abandoned():
    if abandoned_det:
        return jsonify(abandoned_det.get_active_objects())
    return jsonify([])


def start_background_thread(source=None, skip_init=False):
    global analysis_eng
    
    if not skip_init:
        # Initialize database
        db.init_db()
        db.seed_defaults()

        # Initialize auth
        auth.init_default_users()

        # Check for saved source path in DB, override if present
        saved_source = db.get_setting('source_path')
        if saved_source:
            if isinstance(saved_source, str):
                saved_source = saved_source.strip(' "\'')
            try:
                source = int(saved_source)
            except (ValueError, TypeError):
                source = saved_source
    
    if source is None:
        source = config.VIDEO_SOURCE

    # Initialize analysis engine
    analysis_eng = AnalysisEngine(event_callback=push_sse_event)

    # Start processing thread (live mode)
    proc_thread = threading.Thread(target=processing_loop, args=(source,), daemon=True)
    proc_thread.start()
    return proc_thread


# ─── Main ────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="CrowdSafe v3.0 — Rapid Crisis Response Platform")
    parser.add_argument("--source", default=config.VIDEO_SOURCE,
                        help="Video source: 0 for webcam, path to video file, or RTSP URL")
    parser.add_argument("--port", type=int, default=5000, help="Web server port")
    parser.add_argument("--no-browser", action="store_true", help="Don't auto-open browser")
    parser.add_argument("--mode", choices=["live", "analysis"], default=None,
                        help="Operating mode: live (default) or analysis")
    args = parser.parse_args()

    # Try to convert source to int (webcam index) if possible
    try:
        source = int(args.source)
    except (ValueError, TypeError):
        source = args.source

    # Initialize DB early so we can read saved source BEFORE mode detection
    db.init_db()
    db.seed_defaults()
    auth.init_default_users()

    # Check for saved source path in DB — this overrides CLI arg
    saved_source = db.get_setting('source_path')
    if saved_source:
        if isinstance(saved_source, str):
            saved_source = saved_source.strip(' "\'')
        try:
            source = int(saved_source)
        except (ValueError, TypeError):
            source = saved_source
        print(f"[App] Using saved source from settings: {source}")

    # Auto-detect mode AFTER resolving the real source
    if args.mode:
        config.APP_MODE = args.mode
    elif isinstance(source, int) or (isinstance(source, str) and source.startswith("rtsp")):
        config.APP_MODE = "live"
    elif isinstance(source, str):
        config.APP_MODE = "analysis"
        print(f"[App] Auto-detected analysis mode (file source)")
    else:
        config.APP_MODE = "live"

    # Set Flask secret key for sessions
    app.secret_key = config.SECRET_KEY

    # Start the background video processing loop (DB already initialized)
    start_background_thread(source, skip_init=True)

    # Give the processing thread a moment to initialize
    time.sleep(2)

    # Auto-open browser
    if not args.no_browser:
        webbrowser.open(f"http://localhost:{args.port}")

    # Start Flask
    print(f"\n{'='*56}")
    print(f"  [SHIELD] CrowdSafe v3.0 - Rapid Crisis Response Platform")
    print(f"  Mode: {config.APP_MODE.upper()}")
    print(f"  Dashboard:  http://localhost:{args.port}")
    print(f"  SOS Page:   http://localhost:{args.port}/sos")
    print(f"  Command:    http://localhost:{args.port}/command-center")
    print(f"{'='*56}\n")

    app.run(host=config.HOST, port=args.port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
else:
    # Running under WSGI (e.g. Gunicorn)
    app.secret_key = config.SECRET_KEY
    start_background_thread()

