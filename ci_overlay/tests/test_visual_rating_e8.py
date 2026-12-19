from __future__ import annotations

import math
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from platforms.db import PlatformsDB
from platforms.e8 import E8DecisionEngine
from platforms.visual_reader import classify_gauge_rating


RATINGS = ("STRONG_SELL", "SELL", "NEUTRAL", "BUY", "STRONG_BUY")
PALETTE = (
    (45, 55, 220),   # red
    (30, 50, 245),   # bright red
    (155, 155, 155), # neutral gray
    (235, 150, 45),  # light blue
    (210, 70, 25),   # deep blue
)


def make_gauge(sector_count: int = 5) -> tuple[np.ndarray, dict]:
    height, width = 331, 329
    center_x, center_y, mean_radius = 164, 190, 100.0
    image = np.zeros((height, width, 3), dtype=np.uint8)
    image[:] = (8, 18, 30)

    yy, xx = np.indices((height, width))
    dx = xx.astype(np.float32) - center_x
    dy = center_y - yy.astype(np.float32)
    radius = np.hypot(dx, dy)
    angle = np.degrees(np.arctan2(dy, dx))
    fraction = (180.0 - angle) / 180.0
    ring = (radius >= 82.0) & (radius <= 100.0) & (angle >= 0.0) & (angle <= 180.0)

    if sector_count == 5:
        bounds = (0.0, 0.25, 0.45, 0.55, 0.75, 1.0)
        colors = PALETTE
    else:
        bounds = (0.0, 0.45, 0.55, 1.0)
        colors = (PALETTE[0], PALETTE[2], PALETTE[4])

    for index, color in enumerate(colors):
        upper = bounds[index + 1]
        mask = ring & (fraction >= bounds[index]) & (fraction <= upper)
        image[mask] = color

    # A white needle is deliberately drawn across the arc; sector sampling
    # must read the surrounding colored band rather than the pointer pixels.
    needle_angle = math.radians(162.0)
    tip = (
        round(center_x + 75 * math.cos(needle_angle)),
        round(center_y - 75 * math.sin(needle_angle)),
    )
    cv2.line(image, (center_x, center_y), tip, (245, 245, 245), 3, cv2.LINE_AA)

    basis = float(min(width, height))
    calibration = {
        "center_x_ratio": center_x / width,
        "center_y_ratio": center_y / height,
        "arc_start_deg": 180.0,
        "arc_end_deg": 0.0,
        "radius_min_ratio": (mean_radius * 0.52) / basis,
        "radius_max_ratio": (mean_radius * 1.30) / basis,
        "scale_min": -1.0,
        "scale_max": 1.0,
    }
    return image, calibration


def visual_reading(
    reading_id: str,
    timeframe: str,
    rating: str,
    value: float,
    *,
    verification_status: str = "VISUAL_VALIDATED",
    freshness_status: str = "FRESH",
) -> dict:
    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    return {
        "reading_id": reading_id,
        "provider": "PlatformsVisualNeedleReader",
        "symbol": "BINANCE:BTCUSDT",
        "timeframe": timeframe,
        "rating_type": "TRADINGVIEW_GAUGE_VISUAL_NEEDLE_POSITION",
        "value": value,
        "rating": rating,
        "source_timestamp": now,
        "received_at": now,
        "processed_at": now,
        "verification_status": verification_status,
        "freshness_status": freshness_status,
        "reading_kind": "CALIBRATED_VISUAL_NEEDLE_POSITION",
        "rating_status": "STABLE",
        "stability_status": "STABLE",
        "stability_samples": 3,
        "provider_origin_verified": True,
        "confidence": 0.84,
    }


class VisualRatingAndE8Tests(unittest.TestCase):
    def test_e8_rejects_expired_future_and_naive_timestamps(self):
        from datetime import timedelta
        for offset in (-60, 60):
            reading = visual_reading("r", "1m", "STRONG_BUY", 0.9)
            reading["source_timestamp"] = (datetime.now(timezone.utc) + timedelta(seconds=offset)).isoformat()
            self.assertFalse(E8DecisionEngine._reading_is_valid(reading)[0])
        reading["source_timestamp"] = "2026-01-01T00:00:00"
        self.assertFalse(E8DecisionEngine._reading_is_valid(reading)[0])
        reading["source_timestamp"] = "invalid"
        self.assertFalse(E8DecisionEngine._reading_is_valid(reading)[0])

    def test_five_rendered_color_sectors_map_to_five_ratings(self):
        image, calibration = make_gauge(5)
        cases = (
            (0.10, "STRONG_SELL"),
            (0.32, "SELL"),
            (0.50, "NEUTRAL"),
            (0.68, "BUY"),
            (0.90, "STRONG_BUY"),
        )
        for fraction, expected in cases:
            with self.subTest(fraction=fraction):
                angle = 180.0 - 180.0 * fraction
                result = classify_gauge_rating(image, calibration, angle)
                self.assertEqual(result["rating_status"], "CLASSIFIED", result)
                self.assertEqual(result["rating"], expected, result)

    def test_three_color_widget_uses_five_reference_sectors_with_color_sign_guard(self):
        image, calibration = make_gauge(3)
        cases = (
            (0.10, "STRONG_SELL"),
            (0.20, "STRONG_SELL"),
            (0.30, "SELL"),
            (0.40, "SELL"),
            (0.50, "NEUTRAL"),
            (0.60, "BUY"),
            (0.70, "BUY"),
            (0.80, "STRONG_BUY"),
            (0.90, "STRONG_BUY"),
        )
        for fraction, expected in cases:
            with self.subTest(fraction=fraction):
                result = classify_gauge_rating(image, calibration, 180.0 - 180.0 * fraction)
                self.assertEqual(result["rating_status"], "CLASSIFIED", result)
                self.assertEqual(result["rating"], expected, result)
                self.assertEqual(result["rating_reference"], "USER_PLATFORMS_FIVE_ZONE_GAUGE_ARTWORK")
        self.assertEqual(result["rating_boundary_fractions"], [0.25, 0.45, 0.55, 0.75])

    def test_needle_near_a_sector_boundary_is_withheld(self):
        image, calibration = make_gauge(3)
        for fraction in (0.245, 0.255, 0.445, 0.455, 0.545, 0.555, 0.745, 0.755):
            with self.subTest(fraction=fraction):
                angle = 180.0 - 180.0 * fraction
                result = classify_gauge_rating(image, calibration, angle)
                self.assertEqual(result["rating_status"], "AMBIGUOUS_RATING_BOUNDARY", result)
                self.assertIsNone(result.get("rating"), result)

    def test_current_reading_upserts_without_growing_history_for_tiny_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            db = PlatformsDB(Path(directory) / "platforms.sqlite3")
            first = visual_reading("r1", "5m", "BUY", 0.301)
            db.publish_reading(first, history_min_value_delta=0.004)
            second = visual_reading("r2", "5m", "BUY", 0.302)
            db.publish_reading(second, history_min_value_delta=0.004)

            current = db.latest_reading("5m")
            self.assertEqual(current["reading_id"], "r2")
            with db.session() as conn:
                history_count = conn.execute(
                    "SELECT COUNT(*) FROM readings WHERE timeframe='5m'"
                ).fetchone()[0]
            self.assertEqual(history_count, 1)

            third = visual_reading("r3", "5m", "STRONG_BUY", 0.303)
            db.publish_reading(third, history_min_value_delta=0.004)
            with db.session() as conn:
                history_count = conn.execute(
                    "SELECT COUNT(*) FROM readings WHERE timeframe='5m'"
                ).fetchone()[0]
            self.assertEqual(history_count, 2)
            self.assertEqual(db.latest_reading("5m")["rating"], "STRONG_BUY")

    def test_e8_accepts_calibrated_visual_reading_without_external_numeric_provider(self):
        with tempfile.TemporaryDirectory() as directory:
            db = PlatformsDB(Path(directory) / "platforms.sqlite3")
            reading = visual_reading("r-strong", "5m", "STRONG_BUY", 0.88)
            db.publish_reading(reading, history_min_value_delta=0.004)
            engine = E8DecisionEngine(db, enabled=True)

            first = engine.process(db.latest_reading("5m"))
            self.assertEqual(first["status"], "SIGNAL_ISSUED", first)
            self.assertEqual(first["direction"], "BUY")

            repeated = engine.process(db.latest_reading("5m"))
            self.assertEqual(repeated["status"], "IN_ZONE_ALREADY_ACTIVE", repeated)

    def test_e8_rejects_unvalidated_or_stale_visual_readings(self):
        with tempfile.TemporaryDirectory() as directory:
            db = PlatformsDB(Path(directory) / "platforms.sqlite3")
            engine = E8DecisionEngine(db, enabled=True)
            unvalidated = visual_reading(
                "r-unvalidated", "5m", "STRONG_BUY", 0.88,
                verification_status="UNVALIDATED_VISUAL_ESTIMATE",
            )
            db.publish_reading(unvalidated, history_min_value_delta=0.004)
            result = engine.process(db.latest_reading("5m"))
            self.assertEqual(result["status"], "WAIT")
            self.assertIn("not validated", result["reason"])

            stale = visual_reading(
                "r-stale", "5m", "STRONG_BUY", 0.88,
                freshness_status="STALE",
            )
            db.publish_reading(stale, history_min_value_delta=0.004)
            result = engine.process(db.latest_reading("5m"))
            self.assertEqual(result["status"], "WAIT")
            self.assertIn("stale", result["reason"].lower())

    def test_timeframes_issue_independent_signals_without_cross_frame_confirmation(self):
        with tempfile.TemporaryDirectory() as directory:
            db = PlatformsDB(Path(directory) / "platforms.sqlite3")
            engine = E8DecisionEngine(db, enabled=True)

            one_minute = visual_reading("r-1m", "1m", "STRONG_SELL", -0.88)
            five_minute = visual_reading("r-5m", "5m", "STRONG_BUY", 0.88)
            db.publish_reading(one_minute, history_min_value_delta=0.004)
            db.publish_reading(five_minute, history_min_value_delta=0.004)

            one_minute_result = engine.process(db.latest_reading("1m"))
            five_minute_result = engine.process(db.latest_reading("5m"))

            self.assertEqual(one_minute_result["status"], "SIGNAL_ISSUED", one_minute_result)
            self.assertEqual(one_minute_result["direction"], "SELL")
            self.assertEqual(five_minute_result["status"], "SIGNAL_ISSUED", five_minute_result)
            self.assertEqual(five_minute_result["direction"], "BUY")
            self.assertNotEqual(one_minute_result["timeframe"], five_minute_result["timeframe"])


if __name__ == "__main__":
    unittest.main()
