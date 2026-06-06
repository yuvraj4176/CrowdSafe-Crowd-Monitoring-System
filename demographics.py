"""
CrowdSafe v2.0 — Demographic Estimator
Approximate age group estimation from bounding box dimensions.
No facial recognition — purely statistical, aggregate-only.
"""

import config


class DemographicEstimator:
    """Estimates crowd demographics from bounding box proportions."""

    def __init__(self, frame_height=480):
        self.frame_height = frame_height
        self.counts = {"child": 0, "adult": 0, "elderly": 0}
        self.frame_counts = {"child": 0, "adult": 0, "elderly": 0}  # current frame
        self.total_samples = 0

    def update(self, detections):
        """
        Estimate demographics for current frame detections.
        Uses bounding box height relative to frame as a proxy for age group.
        """
        if not config.DEMOGRAPHICS_ENABLED:
            return

        self.frame_counts = {"child": 0, "adult": 0, "elderly": 0}

        for det in detections:
            bbox = det.get("bbox")
            if bbox is None:
                continue

            bh = bbox[3] - bbox[1]  # bounding box height
            bw = bbox[2] - bbox[0]
            height_ratio = bh / self.frame_height

            group = self._classify(height_ratio, bw, bh)
            self.counts[group] += 1
            self.frame_counts[group] += 1
            self.total_samples += 1

    def _classify(self, height_ratio, bw, bh):
        """
        Classify a person into age group based on bounding box heuristics.
        This is a rough estimation — not meant for precision.
        """
        aspect_ratio = bw / max(bh, 1)

        # Children: smaller bounding boxes
        if height_ratio < config.DEMO_CHILD_MAX_HEIGHT_RATIO:
            return "child"

        # Elderly heuristic: shorter height + wider stance (higher aspect ratio)
        if (height_ratio < config.DEMO_ELDERLY_MIN_HEIGHT_RATIO + 0.05
                and aspect_ratio > 0.45):
            return "elderly"

        return "adult"

    def get_current(self):
        """Get current frame demographic counts."""
        return dict(self.frame_counts)

    def get_cumulative(self):
        """Get cumulative demographic distribution."""
        total = sum(self.counts.values())
        if total == 0:
            return {"child": 0, "adult": 0, "elderly": 0,
                    "child_pct": 0, "adult_pct": 0, "elderly_pct": 0, "total": 0}

        return {
            "child": self.counts["child"],
            "adult": self.counts["adult"],
            "elderly": self.counts["elderly"],
            "child_pct": round(self.counts["child"] / total * 100, 1),
            "adult_pct": round(self.counts["adult"] / total * 100, 1),
            "elderly_pct": round(self.counts["elderly"] / total * 100, 1),
            "total": total
        }

    def reset(self):
        """Reset cumulative counts."""
        self.counts = {"child": 0, "adult": 0, "elderly": 0}
        self.total_samples = 0
