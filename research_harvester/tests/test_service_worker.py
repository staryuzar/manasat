import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from research_harvester.service_worker import (
    compute_delay_seconds,
    health_check,
)


class ServiceWorkerTests(unittest.TestCase):
    def test_successful_cycle_waits_to_keep_30_second_start_cadence(self):
        self.assertEqual(compute_delay_seconds(30, 18, 0), 12)

    def test_slow_cycle_does_not_overlap_or_add_extra_wait(self):
        self.assertEqual(compute_delay_seconds(30, 37, 0), 0)

    def test_failure_uses_bounded_exponential_backoff(self):
        self.assertEqual(compute_delay_seconds(30, 3, 1), 15)
        self.assertEqual(compute_delay_seconds(30, 3, 2), 30)
        self.assertEqual(compute_delay_seconds(30, 3, 3), 60)
        self.assertEqual(compute_delay_seconds(30, 3, 4), 120)
        self.assertEqual(compute_delay_seconds(30, 3, 5), 120)

    def test_health_check_accepts_recent_worker_heartbeat(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "health.json"
            payload = {
                "heartbeat_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "status": "healthy",
            }
            path.write_text(json.dumps(payload), encoding="utf-8")
            self.assertEqual(health_check(path), 0)

    def test_health_check_rejects_stale_worker_heartbeat(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "health.json"
            old = (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat().replace("+00:00", "Z")
            payload = {"heartbeat_at_utc": old, "status": "healthy"}
            path.write_text(json.dumps(payload), encoding="utf-8")
            self.assertEqual(health_check(path), 1)


if __name__ == "__main__":
    unittest.main()
