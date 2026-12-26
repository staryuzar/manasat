from __future__ import annotations

import argparse
import asyncio
import csv
import json
import math
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import requests
from playwright.async_api import async_playwright

from .summary_protocol import DEFAULT_TTL_SECONDS, build_snapshot


ROOT = Path(__file__).resolve().parent
CATALOG_PATH = ROOT / "sources.json"
MAX_TEXT_CHARS = 9000
MAX_METRICS_PER_PAYLOAD = 60
MAX_NETWORK_EVENTS = 24
NAVIGATION_TIMEOUT_MS = 35_000
PAGE_SETTLE_MS = 2_500
USER_AGENT = "PlatformsAppResearchHarvester/1.0 (+public market-data research)"

ALIASES: dict[str, tuple[str, ...]] = {
    "price": ("price", "lastprice", "last_price", "currentprice", "current_price", "markprice", "mark_price", "indexprice", "index_price", "spotprice", "spot_price", "midprice", "mid_price"),
    "exchange": ("exchange", "venue", "exchange_name"),
    "contract": ("contract", "contract_id", "market_id", "instrument_id"),
    "symbol": ("symbol", "instrument", "pair", "ticker"),
    "side": ("side", "option_type", "position_side"),
    "instrument_type": ("instrument_type", "market_type", "asset_type"),
    "event_time": ("occurred_at_ms", "signal_time", "timestamp_ms", "event_time"),
    "bid": ("bid", "bestbid", "best_bid", "bidprice", "bid_price"),
    "ask": ("ask", "bestask", "best_ask", "askprice", "ask_price"),
    "open_interest": ("openinterest", "open_interest", "oi", "totaloi", "total_oi", "openinterestusd", "open_interest_usd"),
    "open_interest_change": ("openinterestchange", "open_interest_change", "oi_change", "oi24hchange", "oi_24h_change"),
    "funding_rate": ("fundingrate", "funding_rate", "currentfundingrate", "current_funding_rate"),
    "futures_volume": ("futuresvolume", "futures_volume", "volume24h", "volume_24h", "tradingvolume", "trading_volume"),
    "long_short_ratio": ("longshortratio", "long_short_ratio", "lsratio", "ls_ratio"),
    "sentiment_score": ("sentimentscore", "sentiment_score", "feargreed", "fear_greed", "fearandgreed", "fear_and_greed", "feargreedscore", "fear_greed_score", "score"),
    "sentiment_label": ("sentimentlabel", "sentiment_label", "mood", "marketmood", "market_mood", "label"),
    "direction": ("direction", "signal", "overallreading", "overall_reading", "bias", "trend"),
    "rsi": ("rsi", "relative_strength_index"),
    "macd": ("macd", "macd_line", "macd_signal", "macd_histogram"),
    "ema": ("ema", "exponential_moving_average"),
    "sma": ("sma", "simple_moving_average"),
    "atr": ("atr", "average_true_range"),
    "adx": ("adx", "average_directional_index"),
    "stochastic": ("stochastic", "stoch", "stochastic_oscillator"),
    "bollinger_upper": ("bollinger_upper", "bb_upper", "upper_bollinger_band"),
    "bollinger_lower": ("bollinger_lower", "bb_lower", "lower_bollinger_band"),
    "timeframe_reading": ("timeframe_reading", "timeframereading"),
    "entry": ("entry", "entryprice", "entry_price", "entrylevel", "entry_level"),
    "stop_loss": ("stoploss", "stop_loss", "sl", "stop"),
    "target": ("target", "takeprofit", "take_profit", "tp", "targetprice", "target_price", "pricetarget", "price_target"),
    "buy_above": ("buyabove", "buy_above"),
    "sell_below": ("sellbelow", "sell_below"),
    "support_levels": ("supportlevels", "support_levels"),
    "resistance_levels": ("resistancelevels", "resistance_levels"),
    "support": ("support", "supportlevel", "support_level", "supportprice", "support_price"),
    "resistance": ("resistance", "resistancelevel", "resistance_level", "resistanceprice", "resistance_price"),
    "implied_volatility": ("impliedvolatility", "implied_volatility", "atmiv", "atm_iv", "iv"),
    "volatility_skew": ("volatilityskew", "volatility_skew", "skew", "25dskew", "25d_skew"),
    "risk_reversal": ("riskreversal", "risk_reversal", "25driskreversal", "25d_risk_reversal"),
    "basis": ("basis", "basisbps", "basis_bps", "futuresbasis", "futures_basis", "basis_pct", "annualized_basis_pct"),
    "liquidation_amount": ("amountusd", "amount_usd", "liquidationamount", "liquidation_amount"),
    "gross_long": ("grosslong", "gross_long", "longcontracts", "long_contracts"),
    "gross_short": ("grossshort", "gross_short", "shortcontracts", "short_contracts"),
    "call_oi": ("calloi", "call_oi"),
    "put_oi": ("putoi", "put_oi"),
    "poc": ("poc", "pointofcontrol", "point_of_control"),
    "vah": ("vah", "valueareahigh", "value_area_high"),
    "val": ("val", "valuearealow", "value_area_low"),
    "vwap": ("vwap", "volumeweightedaverageprice", "volume_weighted_average_price"),
    "as_of": ("asof", "as_of", "as_of_ms", "timestamp", "updatedat", "updated_at", "lastupdated", "last_updated", "createdat", "created_at"),
    "timeframe": ("timeframe", "time_frame", "interval", "period", "tf", "resolution", "res"),
    "forecast_horizon": ("forecasthorizon", "forecast_horizon", "horizon"),
    "confidence_level": ("confidence", "confidencelevel", "confidence_level", "probability"),
    "lower_bound": ("lowerbound", "lower_bound", "lowertarget", "lower_target"),
    "upper_bound": ("upperbound", "upper_bound", "uppertarget", "upper_target"),
    "cot_net_position": ("netposition", "net_position", "cotnet", "cot_net"),
    "cot_index": ("cotindex", "cot_index"),
    "etf_flows": ("etfflows", "etf_flows", "etfholdings", "etf_holdings"),
    "outcome": ("outcome", "result", "status"),
    "wins": ("wins", "win_count"),
    "losses": ("losses", "loss_count"),
    "closed_count": ("closedcount", "closed_count", "signalsclosed", "signals_closed"),
}

ALIAS_TO_CANONICAL = {
    re.sub(r"[^a-z0-9]", "", alias.lower()): canonical
    for canonical, aliases in ALIASES.items()
    for alias in aliases
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def safe_url(url: str) -> str:
    """Drop query strings and fragments so tokens/session identifiers never enter artifacts."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def scalar_value(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def normalize_timeframe(value: Any) -> str | None:
    """Normalize only explicit timeframe values from a source response."""
    if value is None:
        return None
    compact = "".join(ch for ch in str(value).strip().lower() if ch.isalnum())
    aliases = {
        "5m": "5m", "5min": "5m", "5mins": "5m", "5minute": "5m",
        "5minutes": "5m", "300s": "5m", "300sec": "5m",
        "15m": "15m", "15min": "15m", "15mins": "15m", "15minute": "15m",
        "15minutes": "15m", "900s": "15m", "900sec": "15m",
        "1h": "1h", "1hr": "1h", "1hour": "1h", "60m": "1h",
        "60min": "1h", "60minute": "1h", "60minutes": "1h", "3600s": "1h",
    }
    return aliases.get(compact)


def _timeframe_from_path(path: str) -> str | None:
    for segment in re.split(r"[.\[\]]+", path):
        timeframe = normalize_timeframe(segment.strip(" '\""))
        if timeframe:
            return timeframe
    return None


def extract_metrics(payload: Any, max_items: int = MAX_METRICS_PER_PAYLOAD) -> list[dict[str, Any]]:
    """Extract known scalar fields and retain JSON paths and explicit timeframe context."""
    metrics: list[dict[str, Any]] = []

    def walk(value: Any, path: str, depth: int, inherited_timeframe: str | None = None) -> None:
        if len(metrics) >= max_items or depth > 9:
            return
        if isinstance(value, dict):
            contextual_timeframe = inherited_timeframe or _timeframe_from_path(path)
            for key, child in value.items():
                normalized_key = re.sub(r"[^a-z0-9]", "", str(key).lower())
                canonical_key = ALIAS_TO_CANONICAL.get(normalized_key)
                if canonical_key == "timeframe" and scalar_value(child):
                    contextual_timeframe = normalize_timeframe(child) or contextual_timeframe
                    break

            for key, child in value.items():
                normalized = re.sub(r"[^a-z0-9]", "", str(key).lower())
                canonical = ALIAS_TO_CANONICAL.get(normalized)
                child_path = f"{path}.{key}" if path else str(key)
                if canonical and scalar_value(child) and child is not None:
                    item = {
                        "field": canonical,
                        "raw_key": str(key)[:100],
                        "value": child if not isinstance(child, str) else child[:300],
                        "json_path": child_path[:500],
                        "evidence": "json_key_match",
                    }
                    metric_timeframe = (
                        normalize_timeframe(child) if canonical == "timeframe"
                        else contextual_timeframe or _timeframe_from_path(child_path)
                    )
                    if metric_timeframe:
                        item["timeframe"] = metric_timeframe
                    metrics.append(item)
                if isinstance(child, (dict, list)):
                    child_timeframe = contextual_timeframe or _timeframe_from_path(child_path)
                    walk(child, child_path, depth + 1, child_timeframe)
                if len(metrics) >= max_items:
                    return
        elif isinstance(value, list):
            for index, child in enumerate(value[:250]):
                if isinstance(child, (dict, list)):
                    walk(child, f"{path}[{index}]", depth + 1, inherited_timeframe)

    walk(payload, "$", 0)
    return metrics



def describe_payload(payload: Any) -> dict[str, Any]:
    if isinstance(payload, dict):
        return {"shape": "object", "top_level_keys": [str(k)[:80] for k in list(payload.keys())[:60]]}
    if isinstance(payload, list):
        first_keys = list(payload[0].keys())[:40] if payload and isinstance(payload[0], dict) else []
        return {"shape": "array", "items_seen": len(payload), "first_item_keys": [str(k)[:80] for k in first_keys]}
    return {"shape": type(payload).__name__}




CANDLE_SECONDS = {"5m": 300, "15m": 900, "1h": 3600}


def _parse_utc_timestamp(value: Any) -> datetime:
    if isinstance(value, (int, float)):
        seconds = float(value) / 1000 if float(value) > 10_000_000_000 else float(value)
        return datetime.fromtimestamp(seconds, tz=timezone.utc)
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Missing candle timestamp")
    parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_binance_klines(payload: Any, timeframe: str, *, now: datetime | None = None) -> list[dict[str, Any]]:
    """Parse public Binance spot klines, keeping only fully closed candles."""
    if not isinstance(payload, list):
        raise ValueError("Binance kline response is not a list")
    current_ms = int(((now or datetime.now(timezone.utc)).timestamp()) * 1000)
    bars: list[dict[str, Any]] = []
    for row in payload:
        if not isinstance(row, list) or len(row) < 7:
            continue
        try:
            open_ms, close_ms = int(row[0]), int(row[6])
            if close_ms > current_ms:
                continue
            values = [float(row[index]) for index in (1, 2, 3, 4)]
            if not all(math.isfinite(value) for value in values):
                continue
            bar = {
                "open_time": datetime.fromtimestamp(open_ms / 1000, tz=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
                "close_time": datetime.fromtimestamp(close_ms / 1000, tz=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
                "open": values[0], "high": values[1], "low": values[2], "close": values[3],
            }
            if len(row) > 5:
                volume = float(row[5])
                if math.isfinite(volume):
                    bar["volume"] = volume
            if len(row) > 8:
                bar["trade_count"] = int(row[8])
            bars.append(bar)
        except (TypeError, ValueError, OverflowError, IndexError):
            continue
    return sorted(bars, key=lambda item: item["open_time"])


def _parse_xaus_chart(payload: Any, timeframe: str, *, now: datetime | None = None) -> list[dict[str, Any]]:
    """Parse XAUS XAU/USD chart data only when the API explicitly reports fresh upstream data."""
    if not isinstance(payload, dict):
        raise ValueError("XAUS chart response is not an object")
    if normalize_timeframe(payload.get("interval")) != timeframe:
        raise ValueError("XAUS returned a different timeframe than requested")
    state = payload.get("data_state") or {}
    if state.get("status") != "fresh" or state.get("source") not in {"upstream", "cache"}:
        raise ValueError(f"XAUS chart data is not fresh upstream data: {state.get('status')}/{state.get('source')}")
    updated_at = payload.get("updated_at")
    if not updated_at:
        raise ValueError("XAUS chart response has no updated_at timestamp")
    updated = _parse_utc_timestamp(updated_at)
    current = now or datetime.now(timezone.utc)
    age_seconds = (current.astimezone(timezone.utc) - updated).total_seconds()
    if age_seconds < -60 or age_seconds > 900:
        raise ValueError(f"XAUS chart response is too old: {int(age_seconds)} seconds")
    points = payload.get("points")
    if not isinstance(points, list):
        raise ValueError("XAUS chart response has no points array")
    interval_seconds = CANDLE_SECONDS[timeframe]
    bars: list[dict[str, Any]] = []
    for point in points:
        if not isinstance(point, dict):
            continue
        try:
            open_time = _parse_utc_timestamp(point.get("t"))
            close_time = open_time.timestamp() + interval_seconds - 1
            if close_time > current.timestamp():
                continue
            values = [float(point[key]) for key in ("o", "h", "l", "c")]
            if not all(math.isfinite(value) for value in values):
                continue
            bar = {
                "open_time": open_time.isoformat(timespec="seconds").replace("+00:00", "Z"),
                "close_time": datetime.fromtimestamp(close_time, tz=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
                "open": values[0], "high": values[1], "low": values[2], "close": values[3],
            }
            if point.get("v") is not None:
                volume = float(point["v"])
                if math.isfinite(volume):
                    bar["volume"] = volume
            bars.append(bar)
        except (TypeError, ValueError, OverflowError, KeyError):
            continue
    return sorted(bars, key=lambda item: item["open_time"])


def _ema(values: list[float], period: int) -> float:
    alpha = 2.0 / (period + 1.0)
    current = values[0]
    for value in values[1:]:
        current = alpha * value + (1.0 - alpha) * current
    return current


def _candle_metrics(bars: list[dict[str, Any]], timeframe: str, *, path: str) -> list[dict[str, Any]]:
    """Build compact technical context from closed OHLC candles; this is not a forecast."""
    if timeframe not in CANDLE_SECONDS or not bars:
        return []
    recent = bars[-40:]
    closes = [float(bar["close"]) for bar in recent]
    last = recent[-1]

    def metric(field: str, value: Any, suffix: str) -> dict[str, Any]:
        return {
            "field": field,
            "raw_key": suffix,
            "value": value,
            "json_path": f"{path}.{suffix}",
            "evidence": "derived_from_closed_public_ohlc",
            "timeframe": timeframe,
        }

    metrics: list[dict[str, Any]] = [
        metric("ohlc_bars", recent, "recent_closed_bars"),
        metric("latest_close", closes[-1], "latest_close"),
        metric("closed_bar_time", last["close_time"], "latest_closed_bar_time"),
        metric("closed_bar_count", len(recent), "closed_bar_count"),
    ]
    if len(closes) >= 2 and closes[-2] != 0:
        metrics.append(metric("change_pct_1bar", round((closes[-1] / closes[-2] - 1) * 100, 6), "change_pct_1bar"))
    if len(closes) >= 4 and closes[-4] != 0:
        metrics.append(metric("change_pct_3bars", round((closes[-1] / closes[-4] - 1) * 100, 6), "change_pct_3bars"))
    if len(closes) >= 9:
        metrics.append(metric("ema_9", round(_ema(closes[-min(len(closes), 36):], 9), 8), "ema_9"))
    if len(closes) >= 21:
        ema9 = _ema(closes[-min(len(closes), 60):], 9)
        ema21 = _ema(closes[-min(len(closes), 60):], 21)
        metrics.extend([
            metric("ema_21", round(ema21, 8), "ema_21"),
            metric("technical_bias", "BULLISH" if closes[-1] > ema9 > ema21 else "BEARISH" if closes[-1] < ema9 < ema21 else "NEUTRAL", "technical_bias"),
        ])
    if len(closes) >= 15:
        changes = [closes[index] - closes[index - 1] for index in range(len(closes) - 14, len(closes))]
        gains = [max(change, 0.0) for change in changes]
        losses = [max(-change, 0.0) for change in changes]
        average_gain = sum(gains) / 14
        average_loss = sum(losses) / 14
        rsi = 100.0 if average_loss == 0 and average_gain > 0 else 50.0 if average_gain == average_loss == 0 else 100.0 - (100.0 / (1.0 + average_gain / average_loss))
        metrics.append(metric("rsi_14", round(rsi, 4), "rsi_14"))
        true_ranges = []
        start = max(1, len(recent) - 14)
        for index in range(start, len(recent)):
            current_bar, previous = recent[index], recent[index - 1]
            true_ranges.append(max(
                float(current_bar["high"]) - float(current_bar["low"]),
                abs(float(current_bar["high"]) - float(previous["close"])),
                abs(float(current_bar["low"]) - float(previous["close"])),
            ))
        if true_ranges:
            metrics.append(metric("atr_14", round(sum(true_ranges) / len(true_ranges), 8), "atr_14"))
    return metrics


def capture_public_candle_api(source: dict[str, Any]) -> dict[str, Any]:
    """Collect source-declared public OHLC intervals from keyless JSON APIs."""
    result: dict[str, Any] = {
        "source_id": source["id"], "provider": source["name"], "market": source["market"],
        "role": source["role"], "tier": source["tier"], "status": "not_started",
        "captured_at_utc": utc_now(), "pages": [], "network_events": [], "metrics": [],
        "source_as_of_hint": None, "instrument_scope": source.get("instrument_scope", ""),
        "notes": source.get("caution", ""), "capture_mode": "public_rest_ohlc_api",
    }
    requests_config = source.get("api_requests", [])
    if not requests_config:
        result["status"] = "no_api_requests_configured"
        return result
    all_metrics: list[dict[str, Any]] = []
    latest_bar_time: str | None = None
    successful = 0
    failures: list[str] = []
    for request_config in requests_config:
        url = str(request_config.get("url", ""))
        timeframe = normalize_timeframe(request_config.get("timeframe"))
        page = {
            "requested_url": safe_url(url), "http_status": None,
            "title": f"Public {request_config.get('format', 'OHLC')} {timeframe or 'unlabelled'}",
            "timeframe": timeframe,
        }
        try:
            if not url.startswith("https://") or not timeframe:
                raise ValueError("Invalid public candle request configuration")
            response = requests.get(
                url, headers={"Accept": "application/json", "User-Agent": USER_AGENT}, timeout=25
            )
            page["http_status"] = response.status_code
            response.raise_for_status()
            payload = response.json()
            request_format = request_config.get("format")
            if request_format == "binance_klines":
                bars = _parse_binance_klines(payload, timeframe)
                provider_timestamp = None
                if not bars:
                    raise ValueError("Binance returned no fully closed candles")
                path = "$.klines"
            elif request_format == "xaus_chart":
                bars = _parse_xaus_chart(payload, timeframe)
                provider_timestamp = payload.get("updated_at")
                page["data_state_status"] = (payload.get("data_state") or {}).get("status")
                page["data_state_source"] = (payload.get("data_state") or {}).get("source")
                if not bars:
                    raise ValueError("XAUS returned no fully closed candles")
                path = "$.points"
            else:
                raise ValueError(f"Unsupported public candle format: {request_format}")
            all_metrics.extend(_candle_metrics(bars, timeframe, path=path))
            latest = bars[-1]["close_time"]
            if latest_bar_time is None or latest > latest_bar_time:
                latest_bar_time = latest
            page["bar_count"] = len(bars)
            page["source_as_of_hint"] = latest
            if provider_timestamp:
                page["api_updated_at"] = provider_timestamp
            successful += 1
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            page["error_type"] = type(exc).__name__
            page["error"] = str(exc)[:240]
            failures.append(f"{timeframe or 'unknown'}: {type(exc).__name__}")
        result["pages"].append(page)
    result["metrics"] = all_metrics[:120]
    result["source_as_of_hint"] = latest_bar_time
    result["status"] = "structured_market_data_captured" if all_metrics else "public_api_no_fresh_candles"
    result["request_success_count"] = successful
    result["request_count"] = len(requests_config)
    if failures:
        result["notes"] = (str(result["notes"]) + " Partial API capture: " + "; ".join(failures)).strip()
    result["quality_hint"] = {
        "timeframes_requested": len(requests_config),
        "timeframes_captured": successful,
    }
    return result


def text_excerpt(text: str) -> str:
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    lines = [line for line in lines if line]
    return "\n".join(lines)[:MAX_TEXT_CHARS]


def find_as_of_hint(text: str) -> str | None:
    pattern = re.compile(
        r"(?i)\b(?:data\s+as\s+of|as\s+of|last\s+updated|updated)\b\s*[:\-]?\s*"
        r"([A-Z][a-z]{2,8}\s+\d{1,2},?\s+\d{4}(?:[,\s]+\d{1,2}:\d{2}\s*(?:AM|PM)?\s*UTC?)?"
        r"|\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?(?:\s*UTC|Z)?)?)"
    )
    match = pattern.search(text[:MAX_TEXT_CHARS])
    return match.group(1).strip() if match else None


async def capture_public_page(browser: Any, source: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {
        "source_id": source["id"],
        "provider": source["name"],
        "market": source["market"],
        "role": source["role"],
        "tier": source["tier"],
        "status": "not_started",
        "captured_at_utc": utc_now(),
        "pages": [],
        "network_events": [],
        "metrics": [],
        "page_text_excerpt": "",
        "source_as_of_hint": None,
        "notes": source.get("caution", "")
    }
    urls = source.get("capture_urls", [])
    if not urls:
        result["status"] = "no_public_page_configured"
        return result

    text_parts: list[str] = []
    all_metrics: list[dict[str, Any]] = []
    pages_ok = 0
    pages_blocked = 0

    for url in urls:
        page_record: dict[str, Any] = {"requested_url": safe_url(url), "http_status": None, "final_url": None, "title": None}
        events: list[dict[str, Any]] = []
        tasks: set[asyncio.Task] = set()
        context = await browser.new_context(
            locale="en-US",
            timezone_id="UTC",
            user_agent=USER_AGENT,
            viewport={"width": 1440, "height": 1000},
            java_script_enabled=True
        )
        page = await context.new_page()

        async def on_response(response: Any) -> None:
            request_type = response.request.resource_type
            if request_type not in ("xhr", "fetch") or len(events) >= MAX_NETWORK_EVENTS:
                return
            item: dict[str, Any] = {
                "url": safe_url(response.url),
                "resource_type": request_type,
                "status": response.status,
                "content_type": "",
                "payload": None
            }
            try:
                headers = await response.all_headers()
                content_type = headers.get("content-type", "")
                item["content_type"] = content_type[:120]
                if "json" in content_type.lower():
                    body = await response.json()
                    item["payload"] = describe_payload(body)
                    item["metrics"] = extract_metrics(body, max_items=25)
                    all_metrics.extend(item["metrics"])
            except Exception:
                item["payload"] = {"shape": "unavailable_or_non_json"}
            events.append(item)

        def response_callback(response: Any) -> None:
            task = asyncio.create_task(on_response(response))
            tasks.add(task)
            task.add_done_callback(tasks.discard)

        page.on("response", response_callback)

        try:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=NAVIGATION_TIMEOUT_MS)
            if response is not None:
                page_record["http_status"] = response.status
            page_record["final_url"] = safe_url(page.url)
            page_record["title"] = (await page.title())[:200]
            await page.wait_for_timeout(PAGE_SETTLE_MS)
            try:
                body_text = await page.locator("body").inner_text(timeout=8_000)
            except Exception:
                body_text = ""
            body_text = text_excerpt(body_text)
            if body_text:
                text_parts.append(f"[{safe_url(url)}]\n{body_text}")
            page_record["text_chars"] = len(body_text)
            page_record["source_as_of_hint"] = find_as_of_hint(body_text)
            if response is not None and response.status in (401, 403, 407, 429, 503):
                pages_blocked += 1
            elif response is not None and response.status >= 400:
                page_record["http_error"] = True
            else:
                pages_ok += 1
            combined = (page_record["title"] or "") + "\n" + body_text[:3000]
            if re.search(r"(?i)\b(captcha|verify you are human|access denied|cloudflare challenge)\b", combined):
                pages_blocked += 1
                page_record["challenge_detected"] = True
            if re.search(r"(?i)\b(sign in to continue|log in to view|members only|subscribe to unlock)\b", combined) and len(body_text) < 2500:
                page_record["possible_login_gate"] = True
                pages_blocked += 1
        except Exception as exc:
            page_record["error_type"] = type(exc).__name__
            page_record["error"] = str(exc)[:300]
        finally:
            if tasks:
                await asyncio.gather(*list(tasks), return_exceptions=True)
            result["network_events"].extend(events)
            result["pages"].append(page_record)
            await context.close()

    result["network_events"] = result["network_events"][:MAX_NETWORK_EVENTS]
    result["metrics"] = all_metrics[:120]
    result["page_text_excerpt"] = "\n\n".join(text_parts)[:MAX_TEXT_CHARS]
    result["source_as_of_hint"] = next((p.get("source_as_of_hint") for p in result["pages"] if p.get("source_as_of_hint")), None)
    if pages_ok and pages_blocked:
        result["status"] = "partial_access"
    elif pages_blocked:
        result["status"] = "blocked_or_account_gated"
    elif pages_ok:
        result["status"] = "captured_public_page"
    else:
        result["status"] = "capture_failed"
    result["capture_mode"] = "dom_text_plus_public_xhr_fetch_json"
    return result


def capture_newhedge_api(source: dict[str, Any], enabled: bool) -> dict[str, Any]:
    token = os.environ.get(source.get("secret_env", ""), "").strip()
    base = {
        "source_id": source["id"],
        "provider": source["name"],
        "market": source["market"],
        "role": source["role"],
        "tier": source["tier"],
        "captured_at_utc": utc_now(),
        "pages": [],
        "network_events": [],
        "metrics": [],
        "notes": source.get("caution", "")
    }
    if not enabled:
        return {**base, "status": "paid_api_disabled", "capture_mode": "not_requested"}
    if not token:
        return {**base, "status": "requires_NEWHEDGE_API_TOKEN_secret", "capture_mode": "not_requested"}

    dataset = os.environ.get("NEWHEDGE_DATASET", source.get("default_dataset", "funding-contracts")).strip()
    allowed = {
        "funding-contracts", "liquidation-events", "futures-term-structure",
        "basis-by-exchange", "funding-heatmap", "options-gex"
    }
    if dataset not in allowed:
        return {**base, "status": "invalid_dataset_configuration", "capture_mode": "not_requested"}

    endpoint = f"https://newhedge.io/api/v2/derivatives/{dataset}"
    try:
        response = requests.get(
            endpoint,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json", "User-Agent": USER_AGENT},
            timeout=25
        )
        if response.status_code in (401, 403):
            return {**base, "status": "api_access_denied_check_plan_or_token", "http_status": response.status_code, "capture_mode": "authenticated_json_api"}
        response.raise_for_status()
        payload = response.json()
        base["metrics"] = extract_metrics(payload, max_items=MAX_METRICS_PER_PAYLOAD)
        base["payload_summary"] = describe_payload(payload)
        base["dataset"] = dataset
        base["request_url"] = safe_url(endpoint)
        base["http_status"] = response.status_code
        base["status"] = "api_data_captured"
        base["capture_mode"] = "authenticated_json_api"
        return base
    except requests.RequestException as exc:
        return {**base, "status": "api_request_failed", "error_type": type(exc).__name__, "error": str(exc)[:300], "capture_mode": "authenticated_json_api"}
    except ValueError:
        return {**base, "status": "api_returned_non_json", "capture_mode": "authenticated_json_api"}


async def run_harvest(include_paid_api: bool) -> list[dict[str, Any]]:
    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    sources = catalog["sources"]
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        semaphore = asyncio.Semaphore(3)

        async def bounded_capture(source: dict[str, Any]) -> dict[str, Any]:
            if source.get("collector") == "newhedge_api":
                return await asyncio.to_thread(capture_newhedge_api, source, include_paid_api)
            if source.get("collector") == "public_candle_api":
                return await asyncio.to_thread(capture_public_candle_api, source)
            async with semaphore:
                return await capture_public_page(browser, source)

        try:
            results = await asyncio.gather(*(bounded_capture(source) for source in sources))
        finally:
            await browser.close()
    return results


def write_outputs(results: list[dict[str, Any]], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    for result in results:
        counts[result["status"]] = counts.get(result["status"], 0) + 1
    payload = {
        "schema_version": "1.0",
        "project": "PlatformsApp",
        "generated_at_utc": utc_now(),
        "purpose": "Research ingestion only; not an execution or trade-decision feed.",
        "source_count": len(results),
        "status_counts": counts,
        "sources": results
    }
    (output_dir / "market_sources.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # The published summary follows the five-minute refresh cadence with a six-minute TTL.
    snapshot = build_snapshot(results, ttl_seconds=DEFAULT_TTL_SECONDS)
    (output_dir / "latest_summary.json").write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    with (output_dir / "market_sources.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        fields = ["source_id", "provider", "market", "role", "tier", "status", "captured_at_utc", "source_as_of_hint", "metric_count", "page_count", "network_event_count"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for result in results:
            writer.writerow({
                "source_id": result.get("source_id"),
                "provider": result.get("provider"),
                "market": result.get("market"),
                "role": result.get("role"),
                "tier": result.get("tier"),
                "status": result.get("status"),
                "captured_at_utc": result.get("captured_at_utc"),
                "source_as_of_hint": result.get("source_as_of_hint", ""),
                "metric_count": len(result.get("metrics", [])),
                "page_count": len(result.get("pages", [])),
                "network_event_count": len(result.get("network_events", []))
            })

    lines = [
        "# PlatformsApp market-source extraction",
        "",
        f"- Captured: {payload['generated_at_utc']}",
        f"- Sources configured: {payload['source_count']}",
        f"- Statuses: {json.dumps(counts, ensure_ascii=False)}",
        "",
        "| Source | Market | Status | Structured fields | Network responses |",
        "|---|---|---|---:|---:|"
    ]
    for result in results:
        lines.append(
            f"| {result.get('provider')} | {result.get('market')} | {result.get('status')} | "
            f"{len(result.get('metrics', []))} | {len(result.get('network_events', []))} |"
        )
    lines.extend([
        "",
        "## Interpretation safeguards",
        "",
        "- captured_at_utc is the harvester time; it is not the source publication time.",
        "- source_as_of_hint is a text hint only. Prefer structured source timestamps when available.",
        "- Missing fields mean not observed in this capture, not a zero value.",
        "- Preserve exchange, contract, instrument type, timeframe and horizon before combining values.",
        "- This artifact is research input only. It is not a live trading feed and must not directly trigger orders."
    ])
    (output_dir / "run_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Capture public market data exposed by the PlatformsApp source shortlist.")
    parser.add_argument("--output-dir", default="output", help="Directory for JSON, CSV and Markdown outputs.")
    parser.add_argument("--include-paid-api", action="store_true", help="Explicitly allow the single configured Newhedge paid API dataset request.")
    args = parser.parse_args()

    try:
        results = asyncio.run(run_harvest(include_paid_api=args.include_paid_api))
        write_outputs(results, Path(args.output_dir))
    except Exception as exc:
        print(f"Harvester failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    for result in results:
        print(f"{result['source_id']}: {result['status']} | metrics={len(result.get('metrics', []))} | pages={len(result.get('pages', []))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
