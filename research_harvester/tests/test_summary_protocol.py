import unittest
from datetime import timedelta

from research_harvester.summary_protocol import (
    build_snapshot, now_utc, validate_snapshot, write_snapshot_atomic
)
from research_harvester.summary_reader import SummaryUnavailable


class SummaryProtocolTests(unittest.TestCase):
    def test_builds_a_valid_six_minute_snapshot_with_three_separate_frames(self):
        snap = build_snapshot([
            {"source_id": "btc-source", "market": "BTC_PERPETUAL", "status": "captured_public_page"},
            {"source_id": "gold-source", "market": "XAUUSD", "status": "captured_public_page"},
            {
                "source_id": "mixed-source", "market": "XAUUSD_AND_BTCUSD", "status": "captured_public_page",
                "metrics": [
                    {"field": "direction", "value": "buy", "timeframe": "5m"},
                    {"field": "sentiment_score", "value": 55, "timeframe": "15m"},
                    {"field": "trend", "value": "bullish", "timeframe": "1h"},
                ],
            },
        ])
        validate_snapshot(snap)
        self.assertEqual(snap["ttl_seconds"], 360)
        self.assertEqual(snap["refresh_interval_seconds"], 300)
        self.assertEqual(len(snap["markets"]["BTC"]), 2)
        self.assertEqual(len(snap["markets"]["XAUUSD"]), 2)
        self.assertEqual(len(snap["timeframes"]["5m"]["BTC"]), 1)
        self.assertEqual(len(snap["timeframes"]["15m"]["XAUUSD"]), 1)
        self.assertEqual(len(snap["timeframes"]["1h"]["BTC"]), 1)

    def test_rejects_expired_snapshot(self):
        created = now_utc() - timedelta(seconds=361)
        snap = build_snapshot([], generated_at=created)
        with self.assertRaises(TimeoutError):
            validate_snapshot(snap, now=now_utc())

    def test_rejects_ttl_longer_than_six_minutes(self):
        with self.assertRaises(ValueError):
            build_snapshot([], ttl_seconds=361)

    def test_rejects_tampered_payload(self):
        snap = build_snapshot([{"source_id": "a", "market": "BTC"}])
        snap["sources"][0]["status"] = "tampered"
        with self.assertRaises(ValueError):
            validate_snapshot(snap)

    def test_atomic_writer_replaces_only_after_validation(self):
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "latest_summary.json"
            first = build_snapshot([{"source_id": "a", "market": "BTC"}])
            write_snapshot_atomic(first, path)
            previous = path.read_bytes()
            with self.assertRaises(ValueError):
                write_snapshot_atomic({"schema_version": "wrong"}, path)
            self.assertEqual(path.read_bytes(), previous)


if __name__ == "__main__":
    unittest.main()
