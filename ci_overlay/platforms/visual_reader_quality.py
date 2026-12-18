from __future__ import annotations

import math
import time
from typing import Any

import numpy as np


def stabilize_needle_estimate(
    history: list[dict[str, float]],
    reading: dict[str, Any],
    *,
    sample_count: int = 3,
    max_angle_spread_deg: float = 1.8,
    max_sample_gap_seconds: float = 8.0,
    now_monotonic: float | None = None,
) -> tuple[list[dict[str, float]], dict[str, Any]]:
    """Only publish a value after consecutive independent captures agree."""
    if reading.get("status") != "VISUAL_ESTIMATE":
        return [], {**reading, "value": None}
    try:
        angle = float(reading["angle_deg"])
        value = float(reading["value"])
        confidence = float(reading["confidence"])
    except (KeyError, TypeError, ValueError):
        return [], {"status": "INVALID_VISUAL_ESTIMATE", "value": None, "confidence": 0.0}
    if not all(math.isfinite(x) for x in (angle, value, confidence)):
        return [], {"status": "INVALID_VISUAL_ESTIMATE", "value": None, "confidence": 0.0}
    current = time.monotonic() if now_monotonic is None else float(now_monotonic)
    samples = list(history)
    if samples and current - float(samples[-1]["sample_time"]) > max_sample_gap_seconds:
        samples.clear()
    samples.append({"angle_deg": angle, "value": value, "confidence": confidence, "sample_time": current})
    samples = samples[-max(2, int(sample_count)):]
    spread = max(x["angle_deg"] for x in samples) - min(x["angle_deg"] for x in samples)
    if len(samples) < max(2, int(sample_count)) or spread > max_angle_spread_deg:
        return samples, {
            **reading, "status": "NEEDLE_STABILIZING", "value": None,
            "stability_samples": len(samples),
            "required_stability_samples": max(2, int(sample_count)),
            "angle_spread_deg": round(spread, 3),
        }
    return samples, {
        **reading,
        "status": "VISUAL_ESTIMATE",
        "value": round(float(np.median([x["value"] for x in samples])), 4),
        "angle_deg": round(float(np.median([x["angle_deg"] for x in samples])), 2),
        "confidence": round(min(x["confidence"] for x in samples), 3),
        "stability_samples": len(samples),
        "required_stability_samples": max(2, int(sample_count)),
        "angle_spread_deg": round(spread, 3),
        "stability_status": "STABLE",
    }


def contrast_refined_needle_angle(
    gray: np.ndarray,
    center_x: float,
    center_y: float,
    approximate_angle: float,
    expected_tip_radius: float,
) -> float | None:
    """Refine the detected pointer using contrast in its central shaft."""
    if expected_tip_radius <= 20:
        return None
    height, width = gray.shape[:2]
    yy, xx = np.indices((height, width))
    dx = xx.astype(np.float32) - float(center_x)
    dy = float(center_y) - yy.astype(np.float32)
    radial = np.hypot(dx, dy)
    pixel_angles = np.degrees(np.arctan2(dy, dx))
    delta = (pixel_angles - float(approximate_angle) + 180.0) % 360.0 - 180.0
    r_low, r_high = max(10.0, expected_tip_radius * .30), expected_tip_radius * .63
    if r_high <= r_low + 8.0:
        return None
    background = gray[(radial >= r_low) & (radial <= r_high) & (np.abs(delta) >= 10.0) & (np.abs(delta) <= 18.0)]
    if background.size < 20:
        return None
    level = float(np.median(background))
    shaft = (radial >= r_low) & (radial <= r_high) & (np.abs(delta) <= 9.0)
    if level < 127:
        shaft &= gray >= max(130.0, level + 55.0)
    else:
        shaft &= gray <= min(125.0, level - 55.0)
    bands = ((.30,.39),(.39,.48),(.48,.56),(.56,.63))
    angles = []
    for lo, hi in bands:
        selected = (radial >= expected_tip_radius*lo) & (radial < expected_tip_radius*hi) & shaft
        if int(np.count_nonzero(selected)) < 4:
            continue
        d = (pixel_angles[selected] - approximate_angle + 180.0) % 360.0 - 180.0
        vals = approximate_angle + d
        weights = np.abs(gray[selected].astype(np.float32) - level)
        order = np.argsort(vals)
        vals, weights = vals[order], weights[order]
        cumulative = np.cumsum(weights)
        if cumulative.size and cumulative[-1] > 0:
            idx = int(np.searchsorted(cumulative, cumulative[-1]/2.0, side="left"))
            angles.append(float(vals[min(idx, vals.size-1)]))
    return float(np.mean(angles)) if len(angles) >= 3 else None
