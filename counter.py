"""
CrowdSafe v1.0 — Line-Crossing Counter
Detects when a tracked person crosses a virtual boundary line.
Determines ENTRY vs EXIT using the dot product with the line's normal vector.
"""

import math


def check_crossing(prev_foot, curr_foot, line_start, line_end, normal):
    """
    Check if a person crossed the boundary line between two frames.

    Args:
        prev_foot: (x, y) — person's foot position in previous frame
        curr_foot: (x, y) — person's foot position in current frame
        line_start: (x, y) — one end of the boundary line
        line_end: (x, y) — other end of the boundary line
        normal: (nx, ny) — unit vector pointing "inward" (toward ENTRY side)

    Returns:
        "ENTRY" if person crossed inward
        "EXIT" if person crossed outward
        None if no crossing occurred
    """
    # Which side of the line was the person on in each frame?
    d1 = _side_of_line(prev_foot, line_start, line_end)
    d2 = _side_of_line(curr_foot, line_start, line_end)

    # If signs differ, person crossed the line
    if d1 * d2 < 0:
        # Determine direction using dot product with the normal
        movement = (curr_foot[0] - prev_foot[0], curr_foot[1] - prev_foot[1])
        dot = movement[0] * normal[0] + movement[1] * normal[1]

        if dot > 0:
            return "ENTRY"
        else:
            return "EXIT"

    return None


def _side_of_line(point, line_start, line_end):
    """
    Determine which side of a line a point is on.
    Returns positive if on one side, negative if on the other, 0 if on the line.
    Uses the cross product of the line direction and the point vector.
    """
    return (
        (line_end[0] - line_start[0]) * (point[1] - line_start[1]) -
        (line_end[1] - line_start[1]) * (point[0] - line_start[0])
    )


def process_crossings(tracked_detections, zones):
    """
    Check all tracked people against all zone boundary lines.

    Args:
        tracked_detections: list of detection dicts from detector.py
            Each has: track_id, foot, prev_foot, confidence
        zones: list of zone dicts from database
            Each has: id, line_x1, line_y1, line_x2, line_y2, normal_x, normal_y

    Returns:
        list of crossing events:
            [{"zone_id": str, "direction": str, "confidence": float, "track_id": int}, ...]
    """
    events = []

    for det in tracked_detections:
        prev_foot = det.get("prev_foot")
        curr_foot = det.get("foot")

        if prev_foot is None or curr_foot is None:
            continue

        # Skip if person hasn't moved (new track, same position)
        if prev_foot[0] == curr_foot[0] and prev_foot[1] == curr_foot[1]:
            continue

        for zone in zones:
            line_start = (zone["line_x1"], zone["line_y1"])
            line_end = (zone["line_x2"], zone["line_y2"])
            normal = (zone["normal_x"], zone["normal_y"])

            direction = check_crossing(prev_foot, curr_foot, line_start, line_end, normal)

            if direction is not None:
                events.append({
                    "zone_id": zone["id"],
                    "direction": direction,
                    "confidence": det.get("confidence", 0.0),
                    "track_id": det.get("track_id", -1)
                })

    return events


def compute_normal(line_start, line_end, inside_point):
    """
    Compute the inward-facing normal vector for a boundary line,
    given a point that is on the "inside" (ENTRY side).

    Used during zone setup when the user clicks to indicate which side is inside.

    Args:
        line_start: (x, y)
        line_end: (x, y)
        inside_point: (x, y) — a point on the ENTRY side

    Returns:
        (nx, ny) — unit normal vector pointing toward the inside
    """
    # Line direction
    dx = line_end[0] - line_start[0]
    dy = line_end[1] - line_start[1]

    # Two possible normals (perpendicular to the line)
    n1 = (-dy, dx)
    n2 = (dy, -dx)

    # Normalize
    len1 = math.sqrt(n1[0]**2 + n1[1]**2)
    if len1 > 0:
        n1 = (n1[0] / len1, n1[1] / len1)
        n2 = (n2[0] / len1, n2[1] / len1)

    # Pick the normal that points toward the inside_point
    mid = ((line_start[0] + line_end[0]) / 2, (line_start[1] + line_end[1]) / 2)
    toward_inside = (inside_point[0] - mid[0], inside_point[1] - mid[1])

    dot1 = n1[0] * toward_inside[0] + n1[1] * toward_inside[1]
    dot2 = n2[0] * toward_inside[0] + n2[1] * toward_inside[1]

    return n1 if dot1 > dot2 else n2
