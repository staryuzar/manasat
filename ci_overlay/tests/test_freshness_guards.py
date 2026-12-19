from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from platforms.db import PlatformsDB
from platforms.e8 import E8DecisionEngine
from platforms.freshness import source_timestamp_age_seconds, source_timestamp_is_fresh


def visual_record(
    reading_id: str,
    timeframe: str = "5m",
    rating: str = "STRONG_BUY",
    value: float = 0.88,
    source_timestamp: str | None = None,
    freshness_status: str = "FRESH",
) -> dict:
    stamp = source_timestamp or datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    fraction = (float(value) + 1.0) / 2.0
    return {
        "reading_id": reading_id,
        "provider": "PlatformsVisualNeedleReader",
        "symbol": "BINANCE:BTCUSDT",
        "timeframe": timeframe,
        "rating_type": "TRADINGVIEW_GAUGE_VISUAL_NEEDLE_POSITION",
        "value": value,
        "rating": rating,
        "rating_sector_fraction": fraction,
        "rating_boundary_fractions": [0.25, 0.45, 0.55, 0.75],
        "source_timestamp": stamp,
        "received_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "processed_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "verification_status": "VISUAL_VALIDATED",
        "freshness_status": freshness_status,
        "reading_kind": "CALIBRATED_VISUAL_NEEDLE_POSITION",
        "rating_status": "STABLE",
        "stability_status": "STABLE",
        "stability_samples": 3,
        "provider_origin_verified": True,
        "confidence": 0.9,
    }


class SourceTimestampFreshnessTests(unittest.TestCase):
    def test_current_utc_timestamp_is_fresh(self):
        now = datetime.now(timezone.utc)
        stamp = (now - timedelta(seconds=4)).isoformat()
        fresh, age, reason = source_timestamp_is_fresh(stamp, 12.0, now=now)
        self.assertTrue(fresh, reason)
        self.assertAlmostEqual(age, 4.0, delta=0.02)

    def test_stale_timestamp_is_rejected_even_when_stored_flag_is_fresh(self):
        now = datetime.now(timezone.utc)
        stamp = (now - timedelta(seconds=30)).isoformat()
        fresh, age, reason = source_timestamp_is_fresh(stamp, 12.0, now=now)
        self.assertFalse(fresh)
        self.assertAlmostEqual(age, 30.0, delta=0.02)
        self.assertIn("stale", reason.lower())

    def test_missing_malformed_and_timezone_naive_timestamps_fail_closed(self):
        for stamp in (None, "", "not-a-date", "2026-12-19T10:00:00"):
            with self.subTest(stamp=stamp):
                fresh, age, _ = source_timestamp_is_fresh(stamp, 12.0)
                self.assertFalse(fresh)
                self.assertIsNone(age)

    def test_far_future_is_rejected_and_small_clock_skew_is_tolerated(self):
        now = datetime.now(timezone.utc)
        far = (now + timedelta(seconds=10)).isoformat()
        fresh, _age, reason = source_timestamp_is_fresh(far, 12.0, now=now)
        self.assertFalse(fresh)
        self.assertIn("future", reason.lower())

        near = (now + timedelta(seconds=1)).isoformat()
        fresh, age, _reason = source_timestamp_is_fresh(near, 12.0, now=now)
        self.assertTrue(fresh)
        self.assertEqual(age, 0.0)

    def test_age_parser_preserves_negative_future_age_for_diagnostics(self):
        now = datetime.now(timezone.utc)
        future = (now + timedelta(seconds=5)).isoformat()
        self.assertAlmostEqual(source_timestamp_age_seconds(future, now=now), -5.0, delta=0.02)

    def test_e8_rejects_old_source_even_when_database_flag_is_fresh(self):
        with tempfile.TemporaryDirectory() as directory:
            db = PlatformsDB(Path(directory) / "platforms.sqlite3")
            engine = E8DecisionEngine(db, enabled=True, max_reading_age_seconds=12.0)
            old = (datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat()
            db.publish_reading(visual_record("stale-but-fresh-flag", source_timestamp=old), 0.0)
            result = engine.process(db.latest_reading("5m"))
            self.assertEqual(result["status"], "WAIT")
            self.assertIn("stale", result["reason"].lower())

    def test_e8_rejects_rating_and_value_sector_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            db = PlatformsDB(Path(directory) / "platforms.sqlite3")
            engine = E8DecisionEngine(db, enabled=True)
            invalid = visual_record("rating-mismatch", rating="STRONG_SELL", value=0.88)
            db.publish_reading(invalid, 0.0)
            result = engine.process(db.latest_reading("5m"))
            self.assertEqual(result["status"], "WAIT")
            self.assertIn("sector", result["reason"].lower())

    def test_e8_rejects_ambiguous_boundary_even_if_rating_claims_strong_sell(self):
        with tempfile.TemporaryDirectory() as directory:
            db = PlatformsDB(Path(directory) / "platforms.sqlite3")
            engine = E8DecisionEngine(db, enabled=True)
            invalid = visual_record("ambiguous-boundary", rating="STRONG_SELL", value=-0.5)
            invalid["rating_sector_fraction"] = 0.25
            db.publish_reading(invalid, 0.0)
            result = engine.process(db.latest_reading("5m"))
            self.assertEqual(result["status"], "WAIT")
            self.assertIn("boundary", result["reason"].lower())

    def test_unknown_source_gap_does_not_duplicate_strong_zone_signal(self):
        with tempfile.TemporaryDirectory() as directory:
            db = PlatformsDB(Path(directory) / "platforms.sqlite3")
            engine = E8DecisionEngine(db, enabled=True, max_reading_age_seconds=12.0)

            db.publish_reading(visual_record("strong-entry-1"), 0.0)
            issued = engine.process(db.latest_reading("5m"))
            self.assertEqual(issued["status"], "SIGNAL_ISSUED")

            stale_time = (datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat()
            db.publish_reading(visual_record("stale-gap", source_timestamp=stale_time), 0.0)
            waiting = engine.process(db.latest_reading("5m"))
            self.assertEqual(waiting["status"], "WAIT")

            db.publish_reading(visual_record("strong-resumed-same-zone"), 0.0)
            suppressed = engine.process(db.latest_reading("5m"))
            self.assertEqual(suppressed["status"], "IN_ZONE_ALREADY_ACTIVE")

            db.publish_reading(visual_record("fresh-exit", rating="BUY", value=0.30), 0.0)
            exited = engine.process(db.latest_reading("5m"))
            self.assertEqual(exited["status"], "NO_SIGNAL")

            db.publish_reading(visual_record("strong-entry-2"), 0.0)
            reissued = engine.process(db.latest_reading("5m"))
            self.assertEqual(reissued["status"], "SIGNAL_ISSUED")

            with db.session() as conn:
                count = conn.execute("SELECT COUNT(*) FROM signals WHERE timeframe='5m'").fetchone()[0]
            self.assertEqual(count, 2)


if __name__ == "__main__":
    unittest.main()
