from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any


FRESHNESS = {
    "newhedge": "paid API; refresh cadence depends on selected dataset",
    "fmchart": "site states 5-minute updates; parsed publication timestamp retained",
    "sentideck": "endpoint-specific; source timestamps retained when exposed",
    "cfgi": "15-minute index publication; source update cadence is separate from measurement timeframe",
    "cryptosignalapp": "site states hourly updates; broad crypto basket, not BTC-only",
    "gt3ai": "not established from public capture",
    "blockscholes": "public page only; structured streaming requires separate access",
    "akorderflow": "signal/profile cadence varies; preserve each record timestamp if present",
    "gofxai": "public transparency page only; no signal history observed in this capture",
    "xauusdglobal": "mixed cadence; quote timestamp retained, institutional context may be daily/weekly/monthly",
    "icc_terminal": "public product page/stats only; live chart setups not exposed in this public capture",
    "levelengine": "D1/H4/H1 levels; only explicitly labelled H1 measurements enter the 1h view",
}


def _metric(field: str, value: Any, *, raw_key: str, path: str,
            evidence: str = "regex_visible_text", unit: str | None = None,
            timeframe: str | None = None) -> dict[str, Any]:
    item: dict[str, Any] = {
        "field": field,
        "raw_key": raw_key,
        "value": value,
        "json_path": path,
        "evidence": evidence,
    }
    if unit:
        item["unit"] = unit
    if timeframe:
        item["timeframe"] = timeframe
    return item


def _scaled_amount(number: str, suffix: str | None) -> float:
    value = float(number.replace(",", ""))
    scale = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000, "T": 1_000_000_000_000}
    return value * scale.get((suffix or "").upper(), 1)


def _parse_fmchart(text: str) -> tuple[list[dict[str, Any]], str | None]:
    metrics: list[dict[str, Any]] = []
    oi = re.search(
        r"open interest across\s+(\d+)\s+exchanges.*?is\s*\$([\d,.]+)\s*([KMBT])?,\s*up\s*([\d,.]+)%\s+in\s+24\s+hours",
        text, re.I | re.S
    )
    if oi:
        metrics.extend([
            _metric("open_interest", _scaled_amount(oi.group(2), oi.group(3)),
                    raw_key="BTC perpetual open interest", path="visible_text.open_interest", unit="USD"),
            _metric("open_interest_change", float(oi.group(4)), raw_key="24h change",
                    path="visible_text.open_interest_change", unit="percent_24h"),
            _metric("tracked_exchanges", int(oi.group(1)), raw_key="tracked exchanges",
                    path="visible_text.tracked_exchanges", unit="count"),
        ])
    volume = re.search(r"24h volume.*?\$([\d,.]+)\s*([KMBT])?", text, re.I | re.S)
    if volume:
        metrics.append(_metric("futures_volume", _scaled_amount(volume.group(1), volume.group(2)),
                               raw_key="24h futures volume", path="visible_text.futures_volume", unit="USD_24h"))
    funding = re.search(r"(?:8-hour|8 hour)\s+funding rate.*?\bis\s*([\d,.]+)%", text, re.I | re.S)
    if not funding:
        funding = re.search(r"funding rate.*?\bis\s*([\d,.]+)%", text, re.I | re.S)
    if funding:
        metrics.append(_metric("funding_rate", float(funding.group(1)), raw_key="OI-weighted funding rate",
                               path="visible_text.funding_rate", unit="percent_per_8h"))
    ratio = re.search(r"(?:account\s+)?long/short ratio\s+is\s*([\d,]+(?:\.\d+)?)[.]?(?=\s|$)", text, re.I)
    if ratio:
        metrics.append(_metric("long_short_ratio", float(ratio.group(1)), raw_key="Binance account long/short ratio",
                               path="visible_text.long_short_ratio", unit="ratio"))
    as_of = None
    stamp = re.search(r"figures as of\s+(\d{1,2}:\d{2})\s+UTC on\s+(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})", text, re.I)
    if stamp:
        try:
            parsed = datetime.strptime(f"{stamp.group(1)} {stamp.group(2)}", "%H:%M %d %b %Y")
            as_of = parsed.replace(tzinfo=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        except ValueError:
            as_of = f"{stamp.group(1)} UTC on {stamp.group(2)}"
    return metrics, as_of


def _parse_cfgi(text: str) -> tuple[list[dict[str, Any]], str | None]:
    metrics: list[dict[str, Any]] = []
    mapping = {"5-minute": "5m", "15-minute": "15m", "1-hour": "1h"}
    pattern = re.compile(
        r"\b(5-minute|15-minute|1-hour)\s+Bitcoin Fear and Greed Index:\s*"
        r"(\d{1,3})/100,\s*showing\s*(Extreme Fear|Fear|Neutral|Greed|Extreme Greed)",
        re.I
    )
    for match in pattern.finditer(text):
        timeframe = mapping[match.group(1).lower()]
        metrics.extend([
            _metric("sentiment_score", int(match.group(2)), raw_key="CFGI Bitcoin Fear & Greed score",
                    path=f"visible_text.{timeframe}.score", unit="0_to_100", timeframe=timeframe),
            _metric("sentiment_label", match.group(3).title(), raw_key="CFGI Bitcoin Fear & Greed label",
                    path=f"visible_text.{timeframe}.label", timeframe=timeframe),
        ])
    as_of = None
    stamp = re.search(r"LAST UPDATED\s+(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}),\s*(\d{1,2}:\d{2})\s+UTC", text, re.I)
    if stamp:
        try:
            parsed = datetime.strptime(f"{stamp.group(1)} {stamp.group(2)}", "%d %b %Y %H:%M").replace(tzinfo=timezone.utc)
            as_of = parsed.isoformat(timespec="seconds").replace("+00:00", "Z")
        except ValueError:
            as_of = f"{stamp.group(1)}, {stamp.group(2)} UTC"
    return metrics, as_of



def _parse_cryptosignalapp(text: str) -> tuple[list[dict[str, Any]], str | None]:
    metrics: list[dict[str, Any]] = []
    total = re.search(r"Across\s+([\d,]+)\s+coins?\s*[·•]\s*average score\s+([\d.]+)/100", text, re.I)
    if total:
        metrics.extend([
            _metric("crypto_assets_analysed", int(total.group(1).replace(",", "")),
                    raw_key="coins analysed", path="visible_text.market_breadth.assets", unit="count"),
            _metric("crypto_market_average_score", float(total.group(2)),
                    raw_key="average score", path="visible_text.market_breadth.average_score", unit="0_to_100"),
        ])
    label = re.search(r"Market sentiment\s+([A-Za-z][A-Za-z ]{0,20}?)\s+Across\s+[\d,]+\s+coins?", text, re.I)
    if label:
        metrics.append(_metric("crypto_market_sentiment", label.group(1).strip(),
                               raw_key="market sentiment", path="visible_text.market_breadth.sentiment"))
    for canonical, pattern in (
        ("crypto_bullish_share", r"(\d+)%\s+bullish"),
        ("crypto_bearish_share", r"(\d+)%\s+bearish"),
    ):
        match = re.search(pattern, text, re.I)
        if match:
            metrics.append(_metric(canonical, int(match.group(1)), raw_key=canonical,
                                   path=f"visible_text.market_breadth.{canonical}", unit="percent"))
    for name in ("BUY", "NEUTRAL", "SELL"):
        match = re.search(rf"{name}\s+readings\s+([\d,]+)", text, re.I)
        if match:
            metrics.append(_metric(f"{name.lower()}_readings", int(match.group(1).replace(",", "")),
                                   raw_key=f"{name} readings", path=f"visible_text.market_breadth.{name.lower()}_readings",
                                   unit="count"))
    as_of = None
    stamp = re.search(r"Last updated\s+([A-Za-z]{3,9}\s+\d{1,2},\s+\d{4},?\s+\d{1,2}:\d{2}\s+[AP]M\s+UTC)", text, re.I)
    if stamp:
        try:
            parsed = datetime.strptime(stamp.group(1).replace(",", "", 1), "%b %d %Y, %I:%M %p UTC")
            as_of = parsed.replace(tzinfo=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        except ValueError:
            as_of = stamp.group(1)
    return metrics, as_of



def _cryptosignalapp_frame_metrics(metrics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep explicitly framed technical readings only when their record is BTC-specific."""
    btc_roots: list[str] = []
    accepted_symbols = {"BTC", "BTCUSD", "BTCUSDT", "BTC-USD", "BTC/USD", "XBTUSD", "XBTUSDT"}
    for item in metrics:
        if item.get("field") == "symbol" and str(item.get("value", "")).upper() in accepted_symbols:
            btc_roots.append(str(item.get("json_path", "")).rsplit(".", 1)[0])

    allowed_fields = {
        "symbol", "timeframe", "timeframe_reading", "direction", "score",
        "sentiment_score", "sentiment_label", "price", "support", "resistance",
        "support_levels", "resistance_levels", "buy_above", "sell_below",
        "rsi", "macd", "ema", "sma", "atr", "adx", "stochastic",
        "bollinger_upper", "bollinger_lower",
    }
    output: list[dict[str, Any]] = []
    for item in metrics:
        timeframe = str(item.get("timeframe", ""))
        if timeframe not in {"5m", "15m", "1h"} or item.get("field") not in allowed_fields:
            continue
        path = str(item.get("json_path", ""))
        if any(path == root or path.startswith(root + ".") or path.startswith(root + "[") for root in btc_roots):
            output.append(item)
    return output


def _sentideck_metrics(metrics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    symbols_by_parent: dict[str, str] = {}
    for item in metrics:
        if item.get("field") == "symbol":
            parent = str(item.get("json_path", "")).rsplit(".", 1)[0]
            symbols_by_parent[parent] = str(item.get("value", "")).upper()
    output = []
    for item in metrics:
        field = item.get("field")
        path = str(item.get("json_path", ""))
        key = str(item.get("raw_key", "")).lower()
        keep = False
        if field == "symbol" and str(item.get("value", "")).upper() == "BTC":
            keep = True
        elif field == "price":
            parent = path.rsplit(".", 1)[0]
            keep = symbols_by_parent.get(parent) == "BTC"
        elif field in {"implied_volatility", "volatility_skew"}:
            keep = path.startswith("$.optionsSkew.")
        elif field == "basis":
            keep = key in {"basispct", "basis_pct"}
        elif field == "as_of":
            keep = path.startswith("$.v3.")
        elif field == "direction":
            keep = path == "$.bias"
        if keep:
            output.append(item)
    return output


def _akorderflow_metrics(metrics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    output = []
    for item in metrics:
        field = item.get("field")
        key = str(item.get("raw_key", "")).lower()
        path = str(item.get("json_path", ""))
        if field not in {"basis", "symbol", "entry", "stop_loss", "outcome", "side", "target", "poc", "vah", "val", "vwap", "support", "resistance"}:
            continue
        if key == "tp" or (field == "stop_loss" and path == "$.summary.sl"):
            continue
        if field in {"entry", "stop_loss", "target"} and not (path.startswith("$.rows[") or path.startswith("$.closed[")):
            continue
        output.append(item)
        if field == "side" and item.get("value") in (-1, 1):
            output.append(_metric("direction", "long" if item["value"] == 1 else "short",
                                  raw_key="side", path=path, evidence=item.get("evidence", "json_key_match")))
    return output


def normalize_source(source: dict[str, Any]) -> dict[str, Any]:
    """Separate transport success from the presence of instrument-relevant market data."""
    result = dict(source)
    source_id = str(result.get("source_id", ""))
    transport = str(result.get("status", "unknown"))
    result["transport_status"] = transport

    original_metrics = list(result.get("metrics") or [])
    result["observed_metrics"] = original_metrics
    text = str(result.get("page_text_excerpt") or "")
    if source_id == "fmchart":
        metrics, as_of = _parse_fmchart(text)
        result["metrics"] = metrics
        result["source_as_of_hint"] = as_of or result.get("source_as_of_hint")
        result["instrument_scope"] = "BTC perpetual; aggregates across the provider's tracked exchanges"
    elif source_id == "cfgi":
        metrics, as_of = _parse_cfgi(text)
        result["metrics"] = metrics
        result["source_as_of_hint"] = as_of or result.get("source_as_of_hint")
        result["instrument_scope"] = "Bitcoin sentiment readings only for explicitly published 5m/15m/1h periods"
    elif source_id == "cryptosignalapp":
        metrics, as_of = _parse_cryptosignalapp(text)
        framed_btc_metrics = _cryptosignalapp_frame_metrics(original_metrics)
        result["metrics"] = framed_btc_metrics + metrics
        result["source_as_of_hint"] = as_of or result.get("source_as_of_hint")
        result["instrument_scope"] = "Explicit 5m/15m/1h BTC technical readings when a BTC-specific row is exposed; broad crypto breadth remains contextual"
    elif source_id == "sentideck":
        result["metrics"] = _sentideck_metrics(original_metrics)
        result["instrument_scope"] = "BTC-specific price/bias and BTC options context where exposed"
    elif source_id == "akorderflow":
        result["metrics"] = _akorderflow_metrics(original_metrics)
        result["instrument_scope"] = "XAUUSD signal/profile fields; do not equate COMEX GC flow with global spot XAUUSD"
    elif source_id == "xauusdglobal":
        result["metrics"] = [
            item for item in original_metrics
            if (
                (item.get("field") == "price" and str(item.get("json_path", "")) == "$.last.price")
                or (item.get("field") == "symbol" and str(item.get("value", "")).upper() in {"XAU", "XAUUSD"})
                or (item.get("field") == "as_of" and str(item.get("json_path", "")).endswith("updatedAt"))
            )
        ]
        result["instrument_scope"] = "XAU quote only; silver quote excluded; institutional context cadence is slower"
    elif source_id == "levelengine":
        result["metrics"] = [
            item for item in original_metrics
            if item.get("field") in {"symbol", "timeframe", "buy_above", "sell_below", "support_levels", "resistance_levels", "support", "resistance"}
        ]
        result["instrument_scope"] = "XAUUSD directional levels; H1 may enter the 1h view, D1/H4 stay higher-timeframe context"
    elif source_id == "newhedge":
        result["metrics"] = original_metrics
        result["instrument_scope"] = "BTC perpetual/options; paid API opt-in only"
    elif source_id in {"binance_btc_spot", "xaus_gold_spot"}:
        result["metrics"] = original_metrics
        result["instrument_scope"] = result.get("instrument_scope") or (
            "BTCUSDT spot exchange candles; not perpetual/futures data"
            if source_id == "binance_btc_spot"
            else "XAU/USD spot chart; not COMEX GC/MGC futures or a broker-specific CFD"
        )
    else:
        # Public product pages may expose navigation, pricing or marketing APIs.
        # Those are not market measurements and must not be passed downstream.
        result["metrics"] = []

    if result.get("status") not in {
        "paid_api_disabled", "requires_NEWHEDGE_API_TOKEN_secret", "api_access_denied_check_plan_or_token",
        "api_request_failed", "api_returned_non_json", "invalid_dataset_configuration",
        "blocked_or_account_gated", "capture_failed", "no_public_page_configured",
    }:
        if result["metrics"]:
            evidence = {m.get("evidence") for m in result["metrics"]}
            if "regex_visible_text" in evidence:
                result["status"] = "public_text_metrics_captured"
            else:
                result["status"] = "structured_market_data_captured"
        elif text:
            result["status"] = "public_page_text_only_no_usable_metrics"
        else:
            result["status"] = "public_page_opened_no_usable_metrics"

    result["freshness_class"] = FRESHNESS.get(source_id, "not established")
    result["quality"] = {
        "usable_metric_count": len(result.get("metrics", [])),
        "has_instrument_relevant_metrics": bool(result.get("metrics")),
        "downstream_eligible": bool(result.get("metrics")) and result.get("status") in {
            "structured_market_data_captured", "public_text_metrics_captured"
        },
    }
    if not result.get("metrics") and result.get("status") == "public_page_text_only_no_usable_metrics":
        result.setdefault("notes", "")
        result["notes"] = (str(result["notes"]) + " Public page opened, but this capture contained no validated market fields; ignore as a signal input.").strip()
    return result


def normalize_results(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [normalize_source(source) for source in sources]
