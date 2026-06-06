# 🛡 CrowdSafe v3.0 — Rapid Crisis Response Platform

> **AI-Powered Real-Time Crowd Monitoring & Emergency Response System**
> 
> Event Solution Challenge 2026 — *[Rapid Crisis Response] Open Innovation*

---

## 🎯 Problem Statement

Hospitality venues and large events face unpredictable, high-stakes emergencies that demand **instantaneous, coordinated reactions** to protect lives and property. During a crisis, critical information is often siloed — fracturing communication between distressed guests, on-site staff, and first responders.

**CrowdSafe** bridges this gap by combining **computer vision-based threat detection** with a **unified crisis communication platform** that connects all stakeholders in real time.

---

## 💡 Solution Overview

CrowdSafe is an end-to-end **Rapid Crisis Response Platform** that uses AI to **detect**, **assess**, and **coordinate** emergency response across venues:

| Layer | What It Does | Technologies |
|-------|-------------|--------------|
| 🧠 **AI Detection** | Real-time person detection, tracking, and behavioral analysis | YOLOv8, OpenCV, ONNX Runtime |
| 📊 **Threat Intelligence** | Composite threat scoring (0-100) fusing 5 signal sources | Custom multi-signal fusion engine |
| 🎯 **Command Center** | Single-screen situation room for security operators | Flask, SSE, Real-time dashboards |
| 🆘 **Guest SOS Portal** | Anonymous mobile emergency reporting by guests | Mobile-first responsive web UI |
| 🚨 **Alert Engine** | Multi-level escalation with hysteresis (WARNING → CRITICAL → EMERGENCY) | State machine with cooldown logic |
| 🚪 **Evacuation System** | One-click evacuation with optimized exit route recommendations | Density-aware route prioritization |

---

## ✨ Key Features

### 🧠 Threat Intelligence Engine
- **Composite Threat Score (0-100)** — Fuses 5 independent signals:
  - Occupancy pressure (zone density)
  - Active alert levels
  - Behavioral anomalies (running, fallen person, crowd scatter)
  - Surge/stampede indicators (optical flow)
  - Unattended/abandoned objects
- **4-Level Threat Classification**: LEVEL 1 (Green) → LEVEL 4 (Red/Crisis)
- **Real-time signal breakdown** with visual bars for each input source

### 🎯 Command Center (Situation Room)
- **Unified single-screen view** — video feed, threat gauge, zone status, live events
- **DEFCON-style threat ring** with animated SVG gauge
- **Signal breakdown panel** — see exactly what's driving the threat score
- **Guest SOS feed** — incoming emergency reports from guests in real time
- **Emergency action buttons** — Evacuation, Lockdown, PA Announcement

### 🆘 Guest SOS Portal (`/sos`)
- **Mobile-optimized** — guests access via QR code or short URL
- **6 emergency types**: Medical, Fire, Security, Crowd Crush, Suspicious Activity, Other
- **4 severity levels**: Low → Critical
- **Anonymous** — no personal data collected
- **Instant delivery** — reports appear in Command Center within 1 second via SSE

### 📹 AI-Powered Detection Pipeline
- **YOLOv8 person detection** with ONNX Runtime inference
- **Multi-object tracking** with IoU-based association
- **Line-crossing counter** with directional normal vectors
- **Polygon zone occupancy** — point-in-polygon testing per zone
- **Behavioral anomaly detection** — running, fallen person, crowd scatter
- **Surge/stampede detection** — density rate-of-change + optical flow analysis
- **Abandoned object detection** — static object persistence tracking
- **Crowd density heatmaps** — spatial heat accumulation over time

### 📊 Analytics & Intelligence
- **Real-time zone occupancy** with trend indicators
- **Dwell time tracking** per zone with loitering alerts
- **Trajectory recording** with flow vectors and bottleneck detection
- **Crowd forecasting** using historical pattern analysis
- **Demographic estimation** (child/adult/elderly)
- **Timelapse replay** with key moment markers
- **Hourly crossing charts** and daily statistics

### 🔐 Security & Operations
- **RBAC** — Role-based access control (Admin, Operator, Viewer)
- **Staff management** — Assign personnel to zones
- **Multi-camera support** — Database-driven camera registry
- **Capacity scheduling** — Time-based capacity rules per zone
- **Email alerts** — SMTP integration for critical/emergency notifications
- **Browser notifications** — Web Push API for instant desktop alerts
- **Audio alerts** — Synthesized alarm sounds (chime, alarm, siren)

---

## 🏗 Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    CrowdSafe v3.0 Architecture                  │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  ┌──────────┐    ┌──────────────┐    ┌────────────────┐         │
│  │  Camera   │───▶│  YOLOv8      │───▶│  Tracker       │         │
│  │  (Video)  │    │  Detection   │    │  (IoU-based)   │         │
│  └──────────┘    └──────────────┘    └───────┬────────┘         │
│                                              │                  │
│                    ┌─────────────────────────┼──────────────┐   │
│                    │     Analytics Layer      │              │   │
│                    │  ┌──────────┐  ┌────────▼──────────┐   │   │
│                    │  │ Crossing │  │ Polygon Occupancy │   │   │
│                    │  │ Counter  │  │ (Point-in-Poly)   │   │   │
│                    │  └──────────┘  └───────────────────┘   │   │
│                    │  ┌──────────┐  ┌───────────────────┐   │   │
│                    │  │ Anomaly  │  │  Surge/Stampede   │   │   │
│                    │  │ Detector │  │  (Optical Flow)   │   │   │
│                    │  └──────────┘  └───────────────────┘   │   │
│                    │  ┌──────────┐  ┌───────────────────┐   │   │
│                    │  │ Dwell    │  │  Abandoned Obj    │   │   │
│                    │  │ Tracker  │  │  Detector         │   │   │
│                    │  └──────────┘  └───────────────────┘   │   │
│                    └────────────────────┬───────────────────┘   │
│                                        │                        │
│                    ┌───────────────────▼───────────────────┐    │
│                    │     🧠 Threat Intelligence Engine      │    │
│                    │  ┌─────────────────────────────────┐  │    │
│                    │  │  Signal Fusion (5 sources)      │  │    │
│                    │  │  ──────────────────────────────  │  │    │
│                    │  │  Occupancy ████████░░  30%       │  │    │
│                    │  │  Alerts    ██████░░░░  25%       │  │    │
│                    │  │  Anomalies ████░░░░░░  20%       │  │    │
│                    │  │  Surge     ███░░░░░░░  15%       │  │    │
│                    │  │  Abandoned ██░░░░░░░░  10%       │  │    │
│                    │  └─────────────────────────────────┘  │    │
│                    │  Composite Score: 0-100 → LEVEL 1-4   │    │
│                    └───────────────────┬───────────────────┘    │
│                                       │                         │
│              ┌────────────────────────┼────────────────────┐    │
│              ▼                        ▼                    ▼    │
│  ┌───────────────┐    ┌──────────────────┐   ┌────────────┐    │
│  │ 🎯 Command    │    │ 🆘 Guest SOS     │   │ 📊 Dashboard│   │
│  │    Center     │    │    Portal        │   │ & Analytics │   │
│  │ (Operators)   │    │ (Public/Guests)  │   │ (Staff)     │   │
│  └───────────────┘    └──────────────────┘   └────────────┘    │
│                                                                 │
│  ┌───────────────────────────────────────────────────────────┐  │
│  │  SSE (Server-Sent Events) — Real-time Push to All Pages  │  │
│  └───────────────────────────────────────────────────────────┘  │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

---

## 🚀 Quick Start

### Prerequisites
- Python 3.9+
- Webcam (optional — supports video file analysis)

### Installation

```bash
# Clone the repository
git clone https://github.com/your-team/crowdsafe.git
cd crowdsafe

# Install dependencies
pip install -r requirements.txt

# Run CrowdSafe
python app.py
```

### Access Points

| URL | Purpose |
|-----|---------|
| `http://localhost:5000` | Main Dashboard |
| `http://localhost:5000/command-center` | 🎯 Command Center (Operators) |
| `http://localhost:5000/sos` | 🆘 Guest SOS Portal |
| `http://localhost:5000/analytics` | 📈 Analytics & Trends |
| `http://localhost:5000/incidents` | 📝 Incident Management |
| `http://localhost:5000/evacuation` | 🚪 Evacuation Controls |
| `http://localhost:5000/settings` | ⚙ System Configuration |

### Usage Modes

```bash
# Live webcam monitoring
python app.py --source 0

# Video file analysis
python app.py --source path/to/crowd_video.mp4

# RTSP camera stream
python app.py --source rtsp://camera-ip:554/stream

# Custom port
python app.py --port 8080 --no-browser
```

---

## ☁️ Production Deployment (Google Cloud)

CrowdSafe is containerized and ready to be deployed to Google Cloud Platform (GCP).

### Important Cloud Limitations
- **No Local Webcams**: Cloud environments do not have physical webcams. You **must** configure an RTSP stream (e.g. `rtsp://admin:password@192.168.1.100/stream`) or use a sample video file as your `VIDEO_SOURCE`.
- **Single Worker Constraint**: The background video processing and intelligence threads maintain state. You must run the application with **1 Gunicorn worker** (multiple threads are fine).

### Deploying to Google Cloud Run

1. **Set up GCP**: Ensure you have the `gcloud` CLI installed and authenticated.
2. **Configure Environment Variables**: Rename `.env.example` to `.env` and set your `VIDEO_SOURCE`, `SECRET_KEY`, etc.
3. **Build & Deploy**:
   ```bash
   # Submit the build to Cloud Build
   gcloud builds submit --tag gcr.io/[PROJECT_ID]/crowdsafe

   # Deploy to Cloud Run (Memory/CPU limits raised due to OpenCV inference)
   gcloud run deploy crowdsafe \
       --image gcr.io/[PROJECT_ID]/crowdsafe \
       --platform managed \
       --memory 2Gi \
       --cpu 2 \
       --port 8080 \
       --allow-unauthenticated
   ```

### Deploying to Compute Engine (VM)
For hackathons, deploying to a VM is often easier because it provides a persistent file system for SQLite databases and video files without configuring Cloud Storage.

1. **Create a Debian/Ubuntu VM** in GCP (e-2 standard or better recommended).
2. **SSH into the VM** and install Docker.
3. **Clone the repo** and run:
   ```bash
   docker build -t crowdsafe .
   docker run -d -p 80:8080 --env-file .env crowdsafe
   ```

---

## 📁 Project Structure

```
crowdsafe/
├── app.py                  # Main Flask application + API routes
├── config.py               # Global configuration and thresholds
├── database.py             # SQLite database layer (schema + DAO)
├── detector.py             # YOLOv8 person detection + IoU tracker
├── counter.py              # Line-crossing direction detection
├── occupancy.py            # Zone occupancy engine with drift correction
├── alerts.py               # Multi-level alert state machine
├── threat_intel.py         # 🆕 v3.0 Threat Intelligence Engine
├── surge_detector.py       # Density surge + optical flow stampede detection
├── anomaly_detector.py     # Behavioral anomaly detection (running, fallen)
├── abandoned_detector.py   # Unattended object persistence tracking
├── dwell_tracker.py        # Zone dwell time + loitering detection
├── trajectory.py           # Movement path recording + bottlenecks
├── demographics.py         # Age group estimation
├── forecaster.py           # Crowd trend prediction
├── heatmap.py              # Spatial density heatmap generation
├── evacuation.py           # Evacuation mode manager
├── timelapse.py            # Timelapse capture + key moments
├── analysis_engine.py      # Offline video analysis engine
├── staff.py                # Staff roster + zone assignment
├── auth.py                 # RBAC authentication
├── email_alerts.py         # SMTP email notification
├── templates/
│   ├── base.html           # Shared layout + SSE connection
│   ├── dashboard.html      # Main monitoring dashboard
│   ├── command_center.html # 🆕 v3.0 Unified Command Center
│   ├── sos.html            # 🆕 v3.0 Guest SOS Portal
│   ├── alerts.html         # Alert management
│   ├── analytics.html      # Charts + statistics
│   ├── incidents.html      # Incident lifecycle management
│   ├── evacuation.html     # Evacuation controls
│   ├── settings.html       # System configuration
│   └── ...
├── static/
│   └── css/
│       ├── themes.css      # Dark/Light theme variables
│       └── style.css       # Full design system
├── models/                 # YOLOv8 ONNX model files
├── uploads/                # Uploaded video files
└── requirements.txt        # Python dependencies
```

---

## 🔧 Tech Stack

| Component | Technology |
|-----------|-----------|
| **Backend** | Python 3.9+, Flask |
| **AI/ML** | YOLOv8 (Ultralytics), ONNX Runtime |
| **Computer Vision** | OpenCV, NumPy, SciPy |
| **Database** | SQLite3 |
| **Real-time** | Server-Sent Events (SSE) |
| **Frontend** | Vanilla JS, CSS3 (Custom Design System) |
| **Typography** | Inter, Space Grotesk, JetBrains Mono |

---

## 👥 Team

Built for **Event Solution Challenge 2026** — *Rapid Crisis Response* track.

---

## 📜 License

This project is developed for the Event Solution Challenge 2026 hackathon.
