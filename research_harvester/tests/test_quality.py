import unittest

from research_harvester.quality import (
    _parse_cfgi,
    _parse_cryptosignalapp,
    _parse_fmchart,
    normalize_source,
)
from research_harvester.summary_protocol import build_snapshot, validate_snapshot


class SourceQualityTests(unittest.TestCase):
    def test_fmchart_extracts_visible_btc_perpetual_metrics_and_source_time(self):
        text = (
            "BTC perpetual futures open interest across 15 exchanges tracked by FMchart is $14.74B, "
            "up 6.30% in 24 hours; 24h volume on exchanges is $43.21B; "
            "the OI-weighted 8-hour funding rate is 0.0058%; "
            "the Binance account long/short ratio is 1.47. "
            "figures as of 23:05 UTC on 25 Dec 2026."
        )
        metrics, as_of = _parse_fmchart(text)
        fields = {item["field"]: item["value"] for item in metrics}
        self.assertAlmostEqual(fields["open_interest"], 14_740_000_000)
        self.assertAlmostEqual(fields["open_interest_change"], 6.30)
        self.assertAlmostEqual(fields["futures_volume"], 43_210_000_000)
        self.assertAlmostEqual(fields["funding_rate"], 0.0058)
        self.assertAlmostEqual(fields["long_short_ratio"], 1.47)
        self.assertEqual(as_of, "2026-12-25T23:05:00Z")

    def test_cfgi_extracts_each_timeframe_separately(self):
        text = (
            "Daily Bitcoin Fear and Greed Index: 55/100, showing Neutral. "
            "4-hour Bitcoin Fear and Greed Index: 54/100, showing Neutral. "
            "1-hour Bitcoin Fear and Greed Index: 61/100, showing Greed. "
            "15-minute Bitcoin Fear and Greed Index: 59/100, showing Greed. "
            "5-minute Bitcoin Fear and Greed Index: 62/100, showing Greed. "
            "LAST UPDATED 25 DEC 2026, 23:10 UTC"
        )
        metrics, as_of = _parse_cfgi(text)
        scores = {item["timeframe"]: item["value"] for item in metrics if item["field"] == "sentiment_score"}
        self.assertEqual(scores, {"1h": 61, "15m": 59, "5m": 62})
        self.assertEqual(as_of, "2026-12-25T23:10:00Z")

    def test_cryptosignalapp_is_explicitly_market_breadth_not_btc_signal(self):
        text = (
            "Market sentiment Mixed Across 612 coins · average score 47/100 "
            "33% bullish 39% bearish BUY readings 199 NEUTRAL readings 172 SELL readings 241 "
            "Last updated Dec 25, 2026, 10:25 PM UTC"
        )
        metrics, as_of = _parse_cryptosignalapp(text)
        fields = {item["field"]: item["value"] for item in metrics}
        self.assertEqual(fields["crypto_assets_analysed"], 612)
        self.assertEqual(fields["crypto_market_average_score"], 47.0)
        self.assertEqual(fields["crypto_market_sentiment"], "Mixed")
        self.assertEqual(fields["buy_readings"], 199)
        self.assertEqual(fields["sell_readings"], 241)
        self.assertEqual(as_of, "2026-12-25T22:25:00Z")

    def test_akorderflow_drops_count_fields_misread_as_prices(self):
        source = {
            "source_id": "akorderflow",
            "status": "captured_public_page",
            "market": "XAUUSD_AND_COMEX_GC",
            "metrics": [
                {"field": "target", "raw_key": "tp", "value": 2, "json_path": "$.summary.tp"},
                {"field": "stop_loss", "raw_key": "sl", "value": 19, "json_path": "$.summary.sl"},
                {"field": "entry", "raw_key": "entry", "value": 3707.32, "json_path": "$.rows[0].entry"},
                {"field": "stop_loss", "raw_key": "sl", "value": 3710.55, "json_path": "$.rows[0].sl"},
                {"field": "sentiment_label", "raw_key": "label", "value": "Monthly VAH", "json_path": "$.levels[0].label"},
            ],
            "page_text_excerpt": "AK Order Flow",
            "pages": [{"http_status": 200}],
        }
        result = normalize_source(source)
        values = [(m["field"], m["value"]) for m in result["metrics"]]
        self.assertNotIn(("target", 2), values)
        self.assertNotIn(("stop_loss", 19), values)
        self.assertIn(("entry", 3707.32), values)
        self.assertIn(("stop_loss", 3710.55), values)
        self.assertNotIn(("sentiment_label", "Monthly VAH"), values)
        self.assertTrue(result["quality"]["downstream_eligible"])

    def test_icc_plan_prices_are_not_market_metrics(self):
        source = {
            "source_id": "icc_terminal",
            "status": "captured_public_page",
            "market": "XAUUSD_AND_BTC",
            "metrics": [
                {"field": "price", "raw_key": "price", "value": "5.00", "json_path": "$.plans[2].price"}
            ],
            "page_text_excerpt": "ICC Charts",
            "pages": [{"http_status": 200}],
        }
        result = normalize_source(source)
        self.assertEqual(result["metrics"], [])
        self.assertFalse(result["quality"]["downstream_eligible"])
        self.assertEqual(result["status"], "public_page_text_only_no_usable_metrics")

    def test_frame_views_only_include_explicitly_tagged_metrics(self):
        snapshot = build_snapshot([
            {
                "source_id": "btc-frame-source",
                "market": "BTC",
                "status": "structured_market_data_captured",
                "metrics": [
                    {"field": "direction", "value": "buy", "timeframe": "5m"},
                    {"field": "sentiment_score", "value": 58, "timeframe": "15m"},
                    {"field": "trend", "value": "bullish", "timeframe": "1h"},
                    {"field": "funding_rate", "value": 0.01},
                ],
            }
        ])
        validate_snapshot(snapshot)
        self.assertEqual(len(snapshot["timeframes"]["5m"]["BTC"]), 1)
        self.assertEqual(len(snapshot["timeframes"]["15m"]["BTC"]), 1)
        self.assertEqual(len(snapshot["timeframes"]["1h"]["BTC"]), 1)
        frame_fields = {
            metric["field"]
            for record in snapshot["timeframes"]["5m"]["BTC"]
            for metric in record["metrics"]
        }
        self.assertNotIn("funding_rate", frame_fields)

    def test_cryptosignalapp_keeps_framed_btc_metrics_and_excludes_other_symbols(self):
        source = {
            "source_id": "cryptosignalapp",
            "status": "captured_public_page",
            "market": "BTC",
            "metrics": [
                {"field": "symbol", "value": "BTC", "json_path": "$.rows[0].symbol"},
                {"field": "direction", "value": "buy", "timeframe": "5m", "json_path": "$.rows[0].timeframes.5m.direction"},
                {"field": "rsi", "value": 63, "timeframe": "5m", "json_path": "$.rows[0].timeframes.5m.rsi"},
                {"field": "symbol", "value": "ETH", "json_path": "$.rows[1].symbol"},
                {"field": "direction", "value": "sell", "timeframe": "5m", "json_path": "$.rows[1].timeframes.5m.direction"},
            ],
            "page_text_excerpt": "CryptoSignalAPP",
            "pages": [{"http_status": 200}],
        }
        result = normalize_source(source)
        fields = {(metric["field"], metric["value"]) for metric in result["metrics"]}
        self.assertIn(("direction", "buy"), fields)
        self.assertIn(("rsi", 63), fields)
        self.assertNotIn(("direction", "sell"), fields)
        self.assertTrue(result["quality"]["downstream_eligible"])

    def test_summary_compacts_evidence_and_keeps_only_consumer_fields(self):
        source = {
            "source_id": "btc-test",
            "provider": "test",
            "market": "BTC_PERPETUAL",
            "status": "structured_market_data_captured",
            "captured_at_utc": "2026-12-25T23:00:00Z",
            "metrics": [{"field": "price", "value": 50000}],
            "page_text_excerpt": "x" * 10000,
            "network_events": [{"payload": {"very": "large"}}],
            "quality": {"downstream_eligible": True, "usable_metric_count": 1},
            "pages": [{"requested_url": "https://example.com", "http_status": 200}],
        }
        snapshot = build_snapshot([source])
        validate_snapshot(snapshot)
        compact = snapshot["sources"][0]
        self.assertNotIn("page_text_excerpt", compact)
        self.assertNotIn("network_events", compact)
        self.assertEqual(compact["metrics"][0]["value"], 50000)
        self.assertEqual(snapshot["eligible_source_count"], 1)


    def test_public_api_candle_sources_preserve_timeframe_metrics(self):
        for source_id, market in (
            ("binance_btc_spot", "BTCUSDT_SPOT"),
            ("xaus_gold_spot", "XAUUSD_SPOT"),
        ):
            source = {
                "source_id": source_id,
                "status": "structured_market_data_captured",
                "market": market,
                "instrument_scope": "explicit instrument basis",
                "metrics": [
                    {"field": "latest_close", "value": 4200.0, "timeframe": "5m"},
                    {"field": "technical_bias", "value": "BULLISH", "timeframe": "15m"},
                    {"field": "rsi_14", "value": 58.2, "timeframe": "1h"},
                ],
                "pages": [{"http_status": 200}],
            }
            result = normalize_source(source)
            self.assertEqual(len(result["metrics"]), 3)
            self.assertTrue(result["quality"]["downstream_eligible"])
            snapshot = build_snapshot([result])
            validate_snapshot(snapshot)
            bucket = "BTC" if "BTC" in market else "XAUUSD"
            self.assertEqual(len(snapshot["timeframes"]["5m"][bucket]), 1)


if __name__ == "__main__":
    unittest.main()
