"""
CrowdSafe v2.0 — Configuration
Default settings, thresholds, and zone definitions.
"""

import os
from dotenv import load_dotenv

# Load environment variables from .env if present
load_dotenv()

# ─── Application Mode ───────────────────────────────────────
# "live" = real-time monitoring from camera/RTSP
# "analysis" = batch processing of a video file
APP_MODE = "live"  # auto-detected from source type at startup

# ─── Video Source ────────────────────────────────────────────
VIDEO_SOURCE = os.environ.get("VIDEO_SOURCE", r"C:\Users\yuvra\OneDrive\Desktop\Projects\crowd monitoring system\uploads\videoplayback.mp4")
if isinstance(VIDEO_SOURCE, str) and VIDEO_SOURCE.isdigit():
    VIDEO_SOURCE = int(VIDEO_SOURCE)
FRAME_WIDTH = 1280
FRAME_HEIGHT = 720
TARGET_FPS = 20
MAX_CAMERAS = 4  # Maximum concurrent camera sources

# ─── Detection ───────────────────────────────────────────────
YOLO_MODEL = "yolov8n.pt"  # nano model — fastest inference (~6.5 MB)
YOLO_IMGSZ = 640           # inference resolution (640 = optimal for yolov8n; higher = slower)
CONFIDENCE_THRESHOLD = 0.35
IOU_THRESHOLD = 0.45
PERSON_CLASS_ID = 0  # COCO class 0 = person

# ─── Performance Tuning ─────────────────────────────────────
PROCESS_EVERY_N = 1         # process every Nth frame (2 = skip half, for very slow CPUs)
SKIP_OPTICAL_FLOW_N = 5     # run optical flow every Nth frame (expensive)
SKIP_ABANDONED_N = 10       # run abandoned object detection every Nth frame

# ─── Alert Thresholds (defaults, overridable per zone) ───────
DEFAULT_WARNING_PCT = 80
DEFAULT_CRITICAL_PCT = 95
EMERGENCY_PCT = 100

# Hysteresis gaps (clear thresholds are lower than trigger)
WARNING_CLEAR_PCT = 75
CRITICAL_CLEAR_PCT = 90
EMERGENCY_CLEAR_PCT = 95

# ─── Alert Timing ────────────────────────────────────────────
ALERT_COOLDOWN_WARNING = 60     # seconds between repeated warnings
ALERT_COOLDOWN_CRITICAL = 30    # seconds between repeated critical
ESCALATION_EMAIL_DELAY = 120    # seconds before escalation email
ESCALATION_SECOND_EMAIL = 300   # seconds before second escalation
MISSED_ALERT_TIMEOUT = 600      # seconds before logging as missed

# ─── Surge Detection ────────────────────────────────────────
SURGE_THRESHOLD_PCT = 30        # density increase % to trigger surge
SURGE_WINDOW_SECONDS = 10       # time window for surge detection
SURGE_OPTICAL_FLOW_MAG = 5.0    # optical flow magnitude threshold

# ─── Anomaly Detection ──────────────────────────────────────
ANOMALY_SPEED_THRESHOLD = 30.0  # pixels/frame — person running (scaled for HD)
ANOMALY_FALLEN_RATIO = 2.0      # width/height ratio indicating fallen person
ANOMALY_SCATTER_COUNT = 3       # min people moving fast to trigger scatter
ANOMALY_SCATTER_SPEED = 20.0    # speed threshold for scatter detection
ANOMALY_STATIONARY_SECONDS = 60 # seconds before flagging loitering

# ─── Abandoned Object Detection ─────────────────────────────
ABANDONED_MIN_AREA = 500        # minimum blob area (pixels²)
ABANDONED_TIMEOUT = 30          # seconds stationary to flag as abandoned
ABANDONED_LEARNING_RATE = 0.005 # background subtractor learning rate

# ─── Dwell Time ──────────────────────────────────────────────
DWELL_TIME_ALERT_SECONDS = 300  # 5 minutes — flag as loitering
DWELL_TIME_ENABLED = True

# ─── Trajectory ──────────────────────────────────────────────
TRAJECTORY_HISTORY_LENGTH = 50  # positions to keep per track
TRAJECTORY_FLOW_GRID_SIZE = 8   # NxN grid for flow vector computation

# ─── Demographics ────────────────────────────────────────────
DEMOGRAPHICS_ENABLED = True
# Height thresholds (in pixels, relative to frame height)
DEMO_CHILD_MAX_HEIGHT_RATIO = 0.25   # bounding box height < 25% of frame = child
DEMO_ELDERLY_MIN_HEIGHT_RATIO = 0.20 # combined with aspect ratio heuristic

# ─── Drift Correction ───────────────────────────────────────
DRIFT_CORRECTION_INTERVAL = 120  # seconds (2 minutes)
DRIFT_CORRECTION_THRESHOLD = 0.10  # correct if >10% difference

# ─── Heatmap ─────────────────────────────────────────────────
HEATMAP_DECAY = 0.95       # old heat fades by 5% per frame
HEATMAP_RADIUS = 30        # Gaussian blob radius in pixels
HEATMAP_OPACITY = 0.4      # overlay transparency
HEATMAP_SNAPSHOT_INTERVAL = 120  # save snapshot every 2 min

# ─── Database ────────────────────────────────────────────────
DATABASE_PATH = os.environ.get("DATABASE_PATH", os.path.join(os.path.dirname(__file__), "crowdsafe.db"))

# ─── Snapshot Interval ───────────────────────────────────────
SNAPSHOT_INTERVAL = 120  # save occupancy snapshot every 2 min

# ─── Timelapse ───────────────────────────────────────────────
TIMELAPSE_ENABLED = True
TIMELAPSE_CAPTURE_INTERVAL = 5  # seconds between keyframe captures
TIMELAPSE_FPS = 2               # playback speed
TIMELAPSE_MAX_FRAMES = 3600     # max stored frames (~5 hours at 5s interval)

# ─── Forecasting ─────────────────────────────────────────────
FORECAST_HOURS_AHEAD = 2        # predict this many hours into the future
FORECAST_HISTORY_DAYS = 7       # use this many past days for prediction
FORECAST_INTERVAL_MINUTES = 15  # prediction granularity

# ─── Evacuation ──────────────────────────────────────────────
EVACUATION_MODE = False         # runtime flag — toggled via API
EVACUATION_EST_PERSONS_PER_SEC = 2  # estimated throughput per exit

# ─── Dynamic Capacity ───────────────────────────────────────
DYNAMIC_CAPACITY_ENABLED = True

# ─── Web Server ──────────────────────────────────────────────
HOST = "0.0.0.0"
PORT = int(os.environ.get("PORT", 5000))
DEBUG = False
SECRET_KEY = os.environ.get("SECRET_KEY", "crowdsafe-v2-secret-key-change-in-production")

# ─── RBAC ────────────────────────────────────────────────────
RBAC_ENABLED = True
DEFAULT_ADMIN_PIN = "1234"      # default admin PIN, should be changed
ROLES = {
    "admin": {"level": 3, "label": "Administrator"},
    "operator": {"level": 2, "label": "Operator"},
    "viewer": {"level": 1, "label": "Viewer"},
}

# ─── Email (SMTP) ───────────────────────────────────────────
EMAIL_ENABLED = os.environ.get("EMAIL_ENABLED", "False").lower() in ('true', '1', 't')
SMTP_SERVER = os.environ.get("SMTP_SERVER", "smtp.gmail.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", 587))
SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "")
SENDER_PASSWORD = os.environ.get("SENDER_PASSWORD", "")  # Gmail App Password
RECIPIENT_EMAILS = []
EMAIL_ON_WARNING = False
EMAIL_ON_CRITICAL = True
EMAIL_ON_EMERGENCY = True
