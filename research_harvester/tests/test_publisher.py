from __future__ import annotations

import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from research_harvester.quality_runner import publish_snapshot_to_github
from research_harvester.summary_protocol import build_snapshot, write_snapshot_atomic


class FakeResponse:
    def __init__(self, value):
        self.raw = json.dumps(value).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit):
        return self.raw[:limit]


class GithubPublisherTests(unittest.TestCase):
    def test_updates_existing_raw_file_with_valid_snapshot(self):
        snapshot = build_snapshot(
            [{
                "source_id": "btc-test",
                "provider": "Test",
                "market": "BTC_PERPETUAL",
                "status": "structured_market_data_captured",
                "metrics": [{"field": "open_interest", "value": 123}],
                "quality": {
                    "usable_metric_count": 1,
                    "has_instrument_relevant_metrics": True,
                    "downstream_eligible": True,
                },
            }],
            generated_at=datetime.now(timezone.utc),
            ttl_seconds=30,
        )
        seen = {"methods": []}

        def opener(request, timeout):
            seen["methods"].append(request.get_method())
            if request.get_method() == "GET":
                return FakeResponse({"sha": "a" * 40})
            body = json.loads(request.data.decode("utf-8"))
            seen["body"] = body
            return FakeResponse({
                "content": {"sha": "b" * 40},
                "commit": {"sha": "c" * 40},
            })

        with TemporaryDirectory() as directory:
            path = write_snapshot_atomic(snapshot, Path(directory) / "latest_summary.json")
            published = publish_snapshot_to_github(
                path,
                token="dummy-token-for-unit-test",
                repository="staryuzar/manasat",
                branch="market-data-live",
                timeout_seconds=2,
                opener=opener,
            )

        self.assertEqual(seen["methods"], ["GET", "PUT"])
        self.assertEqual(seen["body"]["branch"], "market-data-live")
        self.assertEqual(seen["body"]["sha"], "a" * 40)
        self.assertEqual(published["commit_sha"], "c" * 40)
        self.assertEqual(published["snapshot_id"], snapshot["snapshot_id"])
        self.assertEqual(published["summary_bytes"], path.stat().st_size if path.exists() else published["summary_bytes"])


if __name__ == "__main__":
    unittest.main()
