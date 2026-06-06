"""
CrowdSafe v1.0 — Staff Management
CRUD operations for security personnel.
"""

import database as db


def get_roster():
    """Get all staff with zone assignment details."""
    staff = db.get_all_staff()
    return staff


def get_zone_staff(zone_id):
    """Get on-duty staff for a specific zone."""
    return db.get_staff_for_zone(zone_id)


def add_staff(name, role="Guard", email="", phone="", assigned_zone=None):
    """Add a new staff member to the roster."""
    return db.create_staff(name, role, email, phone, assigned_zone)


def update_staff(staff_id, **kwargs):
    """Update staff details."""
    db.update_staff(staff_id, **kwargs)


def remove_staff(staff_id):
    """Remove a staff member."""
    db.delete_staff(staff_id)


def assign_to_zone(staff_id, zone_id):
    """Assign a staff member to a zone."""
    db.update_staff(staff_id, assigned_zone=zone_id)


def toggle_duty(staff_id, on_duty):
    """Toggle on-duty status."""
    db.update_staff(staff_id, on_duty=1 if on_duty else 0)


def get_zone_coverage():
    """
    Get coverage summary: which zones have staff, which don't.

    Returns:
        list of dicts: [{"zone_id", "zone_name", "staff_count", "staff_names", "covered"}, ...]
    """
    zones = db.get_zones()
    coverage = []

    for zone in zones:
        zone_staff = db.get_staff_for_zone(zone["id"])
        coverage.append({
            "zone_id": zone["id"],
            "zone_name": zone["name"],
            "staff_count": len(zone_staff),
            "staff_names": [s["name"] for s in zone_staff],
            "covered": len(zone_staff) > 0
        })

    return coverage
