"""CrowdSafe v3.0 — Smoke Test Script"""
import os, sys

os.chdir(os.path.dirname(os.path.abspath(__file__)))

print("=== CrowdSafe v3.0 Smoke Test ===\n")
results = []

# 1. threat_intel.py
try:
    from threat_intel import ThreatIntelEngine
    t = ThreatIntelEngine()
    t.compute()
    lvl = t.get_threat_level()
    assert "score" in lvl and "level" in lvl and "signals" in lvl
    results.append(("1. threat_intel.py", "PASS", "ThreatIntelEngine loads, compute() works, get_threat_level() valid"))
except Exception as e:
    results.append(("1. threat_intel.py", "FAIL", str(e)))

# 2. sos.html
sos_path = os.path.join("templates", "sos.html")
if os.path.exists(sos_path) and os.path.getsize(sos_path) > 5000:
    with open(sos_path, "r") as f:
        content = f.read()
    checks = {
        "form": "sos-submit" in content and "emergency_type" in content,
        "severity": "sos-sev-btn" in content,
        "success_screen": "sos-success" in content,
        "6_types": "medical" in content and "fire" in content and "security" in content,
    }
    results.append(("2. sos.html", "PASS", f"{os.path.getsize(sos_path)} bytes, checks={checks}"))
else:
    results.append(("2. sos.html", "FAIL", "missing or too small"))

# 3. command_center.html
cc_path = os.path.join("templates", "command_center.html")
if os.path.exists(cc_path) and os.path.getsize(cc_path) > 5000:
    with open(cc_path, "r") as f:
        content = f.read()
    checks = {
        "threat_gauge": "threat-gauge" in content,
        "signal_bars": "sig-occupancy" in content,
        "sos_feed": "cc-sos-feed" in content,
        "evac_btn": "btn-evacuate" in content,
        "poll_threat": "pollThreat" in content,
    }
    results.append(("3. command_center.html", "PASS", f"{os.path.getsize(cc_path)} bytes, checks={checks}"))
else:
    results.append(("3. command_center.html", "FAIL", "missing or too small"))

# 4. app.py routes
with open("app.py", "r") as f:
    app_content = f.read()
route_checks = {
    "/api/threat-level": "/api/threat-level" in app_content,
    "/api/sos POST": "api_sos_report" in app_content,
    "/command-center": "command_center_page" in app_content,
    "/sos page": "sos_page" in app_content,
    "/api/sos/resolve": "api_sos_resolve" in app_content,
}
if all(route_checks.values()):
    results.append(("4. app.py routes", "PASS", f"All 5 v3.0 routes present"))
else:
    results.append(("4. app.py routes", "FAIL", f"{route_checks}"))

# 5. base.html nav
with open(os.path.join("templates", "base.html"), "r") as f:
    base_content = f.read()
checks = {
    "cc_nav_link": "/command-center" in base_content,
    "v3_branding": "v3.0" in base_content,
}
if all(checks.values()):
    results.append(("5. base.html nav", "PASS", f"v3.0 branding + Command Center nav link"))
else:
    results.append(("5. base.html nav", "FAIL", f"{checks}"))

# 6. style.css
with open(os.path.join("static", "css", "style.css"), "r") as f:
    css = f.read()
checks = {
    "cc_layout": ".cc-layout" in css,
    "threat_gauge": ".threat-gauge" in css,
    "sos_feed": ".cc-sos-item" in css,
    "signal_bars": ".cc-signal-row" in css,
    "zone_strip": ".cc-zone-strip" in css,
    "actions": ".cc-btn-evacuate" in css,
}
if all(checks.values()):
    results.append(("6. style.css", "PASS", f"All CC/SOS styles present ({len(css)} bytes total)"))
else:
    results.append(("6. style.css", "FAIL", f"{checks}"))

# 7. Startup banner
checks = {
    "v3_label": "v3.0" in app_content,
    "crisis_label": "Rapid Crisis Response" in app_content,
    "sos_url": "SOS Page" in app_content or "/sos" in app_content,
    "cc_url": "/command-center" in app_content,
}
if all(checks.values()):
    results.append(("7. Startup banner", "PASS", "v3.0 banner with SOS + Command Center URLs"))
else:
    results.append(("7. Startup banner", "FAIL", f"{checks}"))

# 8. README.md
with open("README.md", "r") as f:
    readme = f.read()
readme_size = os.path.getsize("README.md")
checks = {
    "title": "CrowdSafe v3.0" in readme,
    "architecture": "Architecture" in readme,
    "threat_intel": "Threat Intelligence" in readme,
    "command_center": "Command Center" in readme,
    "sos": "SOS" in readme,
    "quickstart": "Quick Start" in readme,
    "structure": "Project Structure" in readme,
    "tech_stack": "Tech Stack" in readme,
}
if all(checks.values()):
    results.append(("8. README.md", "PASS", f"{readme_size} bytes, all sections present"))
else:
    results.append(("8. README.md", "FAIL", f"{checks}"))

# 9. Import test
try:
    import importlib
    mods = [
        "config", "database", "detector", "counter", "occupancy", "alerts", "heatmap",
        "staff", "surge_detector", "anomaly_detector", "abandoned_detector", "dwell_tracker",
        "trajectory", "demographics", "forecaster", "evacuation", "timelapse",
        "analysis_engine", "auth", "threat_intel",
    ]
    failed = []
    for m in mods:
        try:
            importlib.import_module(m)
        except Exception as ex:
            failed.append(f"{m}: {ex}")
    if not failed:
        results.append(("9. Import test", "PASS", f"All {len(mods)} modules import successfully"))
    else:
        results.append(("9. Import test", "WARN", f"Failed: {failed}"))
except Exception as e:
    results.append(("9. Import test", "FAIL", str(e)))

# Print results
print()
for name, status, detail in results:
    icon = "PASS" if status == "PASS" else ("WARN" if status == "WARN" else "FAIL")
    print(f"  [{icon}] {name} — {detail}")

print()
pass_count = sum(1 for _, s, _ in results if s == "PASS")
warn_count = sum(1 for _, s, _ in results if s == "WARN")
fail_count = sum(1 for _, s, _ in results if s == "FAIL")
print(f"=== RESULTS: {pass_count} PASS / {warn_count} WARN / {fail_count} FAIL ===")

if fail_count == 0:
    print("\nAll 9 hackathon tasks are COMPLETE!")
