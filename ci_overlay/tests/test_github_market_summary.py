from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from platforms.github_market_summary import (
    MarketSummaryError,
    eligible_sources,
    fetch_summary,
    validate_snapshot,
    publish_snapshot_to_github,
)


def make_snapshot(now: datetime | None = None) -> dict:
    generated = now or datetime(2026, 12, 25, 23, 0, 0, tzinfo=timezone.utc)
    source = {
        "source_id": "btc-test",
        "provider": "Test provider",
        "market": "BTC_PERPETUAL",
        "status": "structured_market_data_captured",
        "captured_at_utc": generated.isoformat().replace("+00:00", "Z"),
        "metrics": [{"field": "price", "value": 50000, "unit": "USD"}],
        "quality": {
            "usable_metric_count": 1,
            "has_instrument_relevant_metrics": True,
            "downstream_eligible": True,
        },
    }
    body = {
        "schema_version": "1.0",
        "snapshot_id": "test-snapshot-1",
        "project": "PlatformsApp",
        "generated_at_utc": generated.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "expires_at_utc": (generated + timedelta(seconds=30)).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "ttl_seconds": 30,
        "purpose": "Research summary only. Not a trade execution instruction.",
        "source_count": 1,
        "eligible_source_count": 1,
        "status_counts": {"structured_market_data_captured": 1},
        "markets": {"BTC": [source], "XAUUSD": [], "COMEX_GC_MGC": [], "OTHER": []},
        "sources": [source],
    }
    canonical = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    body["content_sha256"] = hashlib.sha256(canonical).hexdigest()
    return body


class FakeResponse:
    def __init__(self, raw: bytes):
        self.raw = raw
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def read(self, limit: int):
        return self.raw[:limit]


class GithubMarketSummaryTests(unittest.TestCase):
    def test_accepts_valid_30_second_snapshot(self):
        now = datetime(2026, 12, 25, 23, 0, 10, tzinfo=timezone.utc)
        snapshot = validate_snapshot(make_snapshot(), now=now)
        self.assertEqual(snapshot["ttl_seconds"], 30)
        self.assertEqual(len(eligible_sources(snapshot, "BTC")), 1)

    def test_rejects_expired_summary_without_falling_back_to_old_data(self):
        now = datetime(2026, 12, 25, 23, 0, 31, tzinfo=timezone.utc)
        with self.assertRaisesRegex(MarketSummaryError, "منتهي الصلاحية"):
            validate_snapshot(make_snapshot(), now=now)

    def test_rejects_tampered_summary(self):
        snapshot = make_snapshot()
        snapshot["sources"][0]["metrics"][0]["value"] = 999999
        with self.assertRaisesRegex(MarketSummaryError, "SHA-256"):
            validate_snapshot(snapshot, now=datetime(2026, 12, 25, 23, 0, 10, tzinfo=timezone.utc))

    def test_rejects_wrong_project_and_inconsistent_eligible_count(self):
        snapshot = make_snapshot()
        snapshot["project"] = "MIRSAD BTC"
        with self.assertRaisesRegex(MarketSummaryError, "project"):
            validate_snapshot(snapshot, now=datetime(2026, 12, 25, 23, 0, 10, tzinfo=timezone.utc))
        snapshot = make_snapshot()
        snapshot["eligible_source_count"] = 0
        with self.assertRaisesRegex(MarketSummaryError, "Eligible source count"):
            validate_snapshot(snapshot, now=datetime(2026, 12, 25, 23, 0, 10, tzinfo=timezone.utc))

    def test_rejects_ttl_over_30_seconds_and_future_generation(self):
        snapshot = make_snapshot()
        snapshot["ttl_seconds"] = 31
        with self.assertRaisesRegex(MarketSummaryError, "TTL"):
            validate_snapshot(snapshot, now=datetime(2026, 12, 25, 23, 0, 10, tzinfo=timezone.utc))
        future = make_snapshot(datetime(2026, 12, 25, 23, 1, 0, tzinfo=timezone.utc))
        with self.assertRaisesRegex(MarketSummaryError, "future"):
            validate_snapshot(future, now=datetime(2026, 12, 25, 23, 0, 10, tzinfo=timezone.utc))

    def test_fetches_only_github_raw_summary_with_cache_busting(self):
        snapshot = make_snapshot()
        raw = json.dumps(snapshot).encode("utf-8")
        seen = {}
        def opener(request, timeout):
            seen["url"] = request.full_url
            seen["cache_control"] = request.get_header("Cache-control")
            return FakeResponse(raw)
        now = datetime(2026, 12, 25, 23, 0, 10, tzinfo=timezone.utc)
        result = fetch_summary(
            "https://raw.githubusercontent.com/staryuzar/manasat/market-data-live/latest_summary.json",
            now=now,
            opener=opener,
        )
        self.assertEqual(result["snapshot_id"], "test-snapshot-1")
        self.assertEqual(urlsplit(seen["url"]).hostname, "raw.githubusercontent.com")
        self.assertIn("_platforms_cache_bust=", seen["url"])
        self.assertEqual(seen["cache_control"], "no-cache, no-store, max-age=0")

    def test_publisher_updates_existing_github_raw_file_with_valid_snapshot(self):
        now = datetime.now(timezone.utc)
        snapshot = make_snapshot(now)
        seen = {"methods": []}
        def opener(request, timeout):
            seen["methods"].append(request.get_method())
            if request.get_method() == "GET":
                return FakeResponse(json.dumps({"sha": "a" * 40}).encode("utf-8"))
            body = json.loads(request.data.decode("utf-8"))
            seen["body"] = body
            return FakeResponse(json.dumps({
                "content": {"sha": "b" * 40},
                "commit": {"sha": "c" * 40},
            }).encode("utf-8"))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "latest_summary.json"
            path.write_text(json.dumps(snapshot), encoding="utf-8")
            result = publish_snapshot_to_github(
                path,
                token="test-token",
                repository="staryuzar/manasat",
                branch="market-data-live",
                timeout_seconds=2,
                opener=opener,
            )
        self.assertEqual(seen["methods"], ["GET", "PUT"])
        self.assertEqual(seen["body"]["branch"], "market-data-live")
        self.assertEqual(seen["body"]["sha"], "a" * 40)
        self.assertEqual(result["commit_sha"], "c" * 40)
        self.assertEqual(result["snapshot_id"], snapshot["snapshot_id"])

    def test_refuses_arbitrary_hosts_and_non_https_urls(self):
        for url in ("http://raw.githubusercontent.com/a/b/c.json", "https://example.com/summary.json"):
            with self.subTest(url=url):
                with self.assertRaises(MarketSummaryError):
                    fetch_summary(url)

    def test_never_marks_a_metricless_source_eligible(self):
        snapshot = make_snapshot()
        snapshot["sources"][0]["metrics"] = []
        snapshot["markets"]["BTC"][0]["metrics"] = []
        body = {key: value for key, value in snapshot.items() if key != "content_sha256"}
        canonical = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        snapshot["content_sha256"] = hashlib.sha256(canonical).hexdigest()
        with self.assertRaisesRegex(MarketSummaryError, "marked as usable"):
            validate_snapshot(snapshot, now=datetime(2026, 12, 25, 23, 0, 10, tzinfo=timezone.utc))


if __name__ == "__main__":
    unittest.main()
