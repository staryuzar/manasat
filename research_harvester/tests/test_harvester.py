import json
import unittest
from pathlib import Path

from research_harvester.harvest import describe_payload, extract_metrics, safe_url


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
        self.assertEqual(len(sources), 12)
        self.assertEqual(len({item["id"] for item in sources}), 12)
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


if __name__ == "__main__":
    unittest.main()
