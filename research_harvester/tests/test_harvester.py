import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

from research_harvester.harvest import (
    _candle_metrics,
    _parse_binance_klines,
    _parse_xaus_chart,
    describe_payload,
    extract_metrics,
    safe_url,
)


class HarvesterTests(unittest.TestCase):
    def test_extracts_known_fields_with_json_paths(self):
        payload = {
            "data": {
                "open_interest_usd": 123456.0,
                "fundingRate": "0.012%",
                "marketMood": "Bullish",
                "unrelated": 7
            }
        }
        metrics = extract_metrics(payload)
        by_field = {item["field"]: item for item in metrics}
        self.assertEqual(by_field["open_interest"]["value"], 123456.0)
        self.assertEqual(by_field["funding_rate"]["value"], "0.012%")
        self.assertEqual(by_field["sentiment_label"]["value"], "Bullish")
        self.assertTrue(by_field["open_interest"]["json_path"].endswith("open_interest_usd"))

    def test_safe_url_removes_query_and_fragment(self):
        self.assertEqual(
            safe_url("https://example.com/data?token=secret&x=1#tab"),
            "https://example.com/data"
        )

    def test_extracts_only_explicit_5m_15m_and_1h_context(self):
        payload = {
            "indicators": {
                "5m": {"direction": "buy", "rsi": 62},
                "15m": {"timeframe": "15m", "direction": "neutral"},
                "hourly": {"direction": "sell"},
                "macro": {"timeframe": "1h", "direction": "buy"},
            }
        }
        metrics = extract_metrics(payload)
        actual = {(item["field"], item.get("timeframe")) for item in metrics}
        self.assertIn(("direction", "5m"), actual)
        self.assertIn(("rsi", "5m"), actual)
        self.assertIn(("direction", "15m"), actual)
        self.assertIn(("direction", "1h"), actual)
        self.assertIn(("direction", None), actual)  # "hourly" is not assumed to mean the 1h timeframe

    def test_payload_summary_does_not_copy_payload_values(self):
        summary = describe_payload({"secret_value": "should not be copied", "price": 42})
        self.assertEqual(summary["shape"], "object")
        self.assertEqual(summary["top_level_keys"], ["secret_value", "price"])
        self.assertNotIn("should not be copied", json.dumps(summary))

    def test_catalog_contains_twelve_unique_sources_and_two_markets(self):
        catalog_path = Path(__file__).resolve().parents[1] / "sources.json"
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        sources = catalog["sources"]
        self.assertEqual(len(sources), 14)
        self.assertEqual(len({item["id"] for item in sources}), 14)
        markets = {item["market"] for item in sources}
        self.assertTrue(any("BTC" in market for market in markets))
        self.assertTrue(any("XAUUSD" in market for market in markets))

    def test_newhedge_is_paid_api_only(self):
        catalog_path = Path(__file__).resolve().parents[1] / "sources.json"
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        newhedge = next(item for item in catalog["sources"] if item["id"] == "newhedge")
        self.assertEqual(newhedge["collector"], "newhedge_api")
        self.assertEqual(newhedge["access"], "paid_api_token_required")
        self.assertEqual(newhedge["capture_urls"], [])


    def test_binance_parser_excludes_open_candle_and_labels_source_timeframe(self):
        now = datetime(2026, 12, 26, 1, 7, tzinfo=timezone.utc)
        payload = [
            [1798246500000, "100", "102", "99", "101", "12", 1798246799999, "1200", 88, "5", "500", "0"],
            [1798246800000, "101", "104", "100", "103", "14", 1798247099999, "1442", 92, "7", "720", "0"],
            [1798247100000, "103", "105", "102", "104", "3", 1798247399999, "312", 12, "1", "104", "0"],
        ]
        bars = _parse_binance_klines(payload, "5m", now=now)
        self.assertEqual(len(bars), 2)
        metrics = _candle_metrics(bars, "5m", path="$.klines")
        self.assertTrue(metrics)
        self.assertTrue(all(item["timeframe"] == "5m" for item in metrics))
        self.assertEqual(next(item for item in metrics if item["field"] == "latest_close")["value"], 103.0)
        self.assertIn("ohlc_bars", {item["field"] for item in metrics})

    def test_xaus_requires_fresh_upstream_chart_and_explicit_interval(self):
        now = datetime(2026, 12, 26, 1, 10, tzinfo=timezone.utc)
        payload = {
            "interval": "5m",
            "updated_at": "2026-12-26T01:09:00Z",
            "data_state": {"status": "fresh", "source": "upstream", "age_seconds": 60},
            "points": [
                {"t": 1798246800, "o": 4200, "h": 4202, "l": 4199, "c": 4201, "v": 10},
                {"t": 1798247100, "o": 4201, "h": 4204, "l": 4200, "c": 4203, "v": 12},
                {"t": 1798247400, "o": 4203, "h": 4205, "l": 4201, "c": 4204, "v": 13},
            ],
        }
        bars = _parse_xaus_chart(payload, "5m", now=now)
        self.assertEqual(len(bars), 2)
        payload["data_state"]["status"] = "stale"
        with self.assertRaises(ValueError):
            _parse_xaus_chart(payload, "5m", now=now)


if __name__ == "__main__":
    unittest.main()
