"""
CrowdSafe v2.0 — PIN-Based Authentication (RBAC)
Simple role-based access: Admin, Operator, Viewer.
"""

import hashlib
import time
from functools import wraps
from flask import session, redirect, url_for, jsonify, request

import config
import database as db


def hash_pin(pin):
    """Hash a PIN for storage."""
    return hashlib.sha256(str(pin).encode()).hexdigest()


def init_default_users():
    """Create default admin user if no users exist."""
    try:
        users = db.get_all_users()
        if not users:
            db.create_user("Admin", "admin", hash_pin(config.DEFAULT_ADMIN_PIN))
            print("[Auth] Created default admin user (PIN: " + config.DEFAULT_ADMIN_PIN + ")")
    except Exception as e:
        print(f"[Auth] Could not init users: {e}")


def login(name, pin):
    """
    Authenticate a user by name and PIN.
    Returns user dict or None.
    """
    users = db.get_all_users()
    pin_hash = hash_pin(pin)
    for user in users:
        if user["name"].lower() == name.lower() and user["pin_hash"] == pin_hash:
            return user
    return None


def get_current_user():
    """Get the currently logged-in user from session."""
    if not config.RBAC_ENABLED:
        return {"name": "Admin", "role": "admin", "level": 3}
    return session.get("user")


def require_role(min_role="viewer"):
    """
    Decorator to require a minimum role level for a route.
    Roles: viewer (1) < operator (2) < admin (3)
    """
    role_levels = {"viewer": 1, "operator": 2, "admin": 3}
    required_level = role_levels.get(min_role, 1)

    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            if not config.RBAC_ENABLED:
                return f(*args, **kwargs)

            user = get_current_user()
            if not user:
                # API routes return 401, page routes redirect to login
                if request.path.startswith("/api/"):
                    return jsonify({"error": "Authentication required"}), 401
                return redirect("/login")

            user_level = role_levels.get(user.get("role", "viewer"), 1)
            if user_level < required_level:
                if request.path.startswith("/api/"):
                    return jsonify({"error": "Insufficient permissions"}), 403
                return redirect("/")

            return f(*args, **kwargs)
        return decorated
    return decorator


def is_admin():
    """Check if current user is admin."""
    user = get_current_user()
    return user and user.get("role") == "admin"


def is_operator_or_above():
    """Check if current user is operator or admin."""
    user = get_current_user()
    if not user:
        return False
    return user.get("role") in ("admin", "operator")
