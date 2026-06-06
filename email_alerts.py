"""
CrowdSafe v1.0 — Email Alerts
Send alert notifications via free SMTP (Gmail, Outlook, etc.)
"""

import smtplib
import time
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime

import config
import database as db


def send_alert_email(zone_state, level):
    """
    Send an alert email to configured recipients.

    Args:
        zone_state: dict with zone info (name, occupancy, capacity, density_pct)
        level: alert level string ("WARNING", "CRITICAL", "EMERGENCY")
    """
    if not config.EMAIL_ENABLED:
        return

    if not config.SENDER_EMAIL or not config.RECIPIENT_EMAILS:
        print("[Email] Skipped — no sender or recipients configured")
        return

    # Check if we should email for this level
    if level == "WARNING" and not config.EMAIL_ON_WARNING:
        return
    if level == "CRITICAL" and not config.EMAIL_ON_CRITICAL:
        return
    if level == "EMERGENCY" and not config.EMAIL_ON_EMERGENCY:
        return

    zone_name = zone_state.get("name", "Unknown Zone")
    occupancy = zone_state.get("occupancy", 0)
    capacity = zone_state.get("capacity", 0)
    density = zone_state.get("density_pct", 0)

    # Get assigned staff for this zone
    staff = db.get_staff_for_zone(zone_state.get("id", ""))
    staff_names = ", ".join(s["name"] for s in staff) if staff else "None assigned"

    # Determine recipients — zone staff first, then all
    recipients = config.RECIPIENT_EMAILS.copy()
    for s in staff:
        if s.get("email") and s["email"] not in recipients:
            recipients.insert(0, s["email"])

    # Build email
    subject = f"[CrowdSafe {level}] {zone_name} at {density}% capacity"

    emoji = {"WARNING": "⚠️", "CRITICAL": "🚨", "EMERGENCY": "🔴"}.get(level, "ℹ️")

    body = f"""
{emoji} CrowdSafe Alert — {level}

Zone:       {zone_name}
Occupancy:  {occupancy}/{capacity} ({density}%)
Level:      {level}
Time:       {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
Staff:      {staff_names}

{"⚠️ IMMEDIATE ACTION REQUIRED" if level == "EMERGENCY" else "Please monitor the situation."}

— CrowdSafe Monitoring System
    """.strip()

    msg = MIMEMultipart()
    msg["Subject"] = subject
    msg["From"] = config.SENDER_EMAIL
    msg["To"] = ", ".join(recipients)
    msg.attach(MIMEText(body, "plain"))

    try:
        with smtplib.SMTP(config.SMTP_SERVER, config.SMTP_PORT) as server:
            server.starttls()
            server.login(config.SENDER_EMAIL, config.SENDER_PASSWORD)
            server.send_message(msg)
        print(f"[Email] Sent {level} alert for {zone_name} to {len(recipients)} recipients")
    except Exception as e:
        print(f"[Email] Failed to send: {e}")


def send_escalation_email(zone_state, level, minutes_unacked):
    """Send escalation email when alert remains unacknowledged."""
    if not config.EMAIL_ENABLED:
        return

    zone_name = zone_state.get("name", "Unknown Zone")
    occupancy = zone_state.get("occupancy", 0)
    capacity = zone_state.get("capacity", 0)
    density = zone_state.get("density_pct", 0)

    subject = f"[UNACKNOWLEDGED — {minutes_unacked}min] {zone_name} {level} Alert"

    body = f"""
🔴 ESCALATION — Alert has been unacknowledged for {minutes_unacked} minutes!

Zone:       {zone_name}
Occupancy:  {occupancy}/{capacity} ({density}%)
Level:      {level}
Time:       {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

This alert has not been acknowledged. Please take immediate action.

— CrowdSafe Monitoring System
    """.strip()

    msg = MIMEText(body, "plain")
    msg["Subject"] = subject
    msg["From"] = config.SENDER_EMAIL
    msg["To"] = ", ".join(config.RECIPIENT_EMAILS)

    try:
        with smtplib.SMTP(config.SMTP_SERVER, config.SMTP_PORT) as server:
            server.starttls()
            server.login(config.SENDER_EMAIL, config.SENDER_PASSWORD)
            server.send_message(msg)
        print(f"[Email] Sent escalation for {zone_name} ({minutes_unacked}min unacked)")
    except Exception as e:
        print(f"[Email] Escalation email failed: {e}")
