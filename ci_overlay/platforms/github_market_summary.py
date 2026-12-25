from __future__ import annotations

import hashlib
import hmac
import json
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any


MAX_TTL_SECONDS = 30
MAX_SUMMARY_BYTES = 2_000_000
MARKET_BUCKETS = ("BTC", "XAUUSD", "COMEX_GC_MGC", "OTHER")


class MarketSummaryError(ValueError):
    """Raised when a remote market snapshot cannot be trusted or used."""


def _parse_utc(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise MarketSummaryError(f"{field}: missing timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise MarketSummaryError(f"{field}: invalid timestamp") from exc
    if parsed.tzinfo is None:
        raise MarketSummaryError(f"{field}: timezone is required")
    return parsed.astimezone(timezone.utc)


def _canonical_payload(snapshot: dict[str, Any]) -> bytes:
    body = {key: value for key, value in snapshot.items() if key != "content_sha256"}
    return json.dumps(
        body, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def validate_snapshot(snapshot: Any, *, now: datetime | None = None) -> dict[str, Any]:
    if not isinstance(snapshot, dict):
        raise MarketSummaryError("Snapshot root must be an object")
    if snapshot.get("schema_version") != "1.0":
        raise MarketSummaryError("Unsupported market summary schema")
    if snapshot.get("project") != "PlatformsApp":
        raise MarketSummaryError("Snapshot project mismatch")
    ttl = snapshot.get("ttl_seconds")
    if isinstance(ttl, bool) or not isinstance(ttl, int) or not 1 <= ttl <= MAX_TTL_SECONDS:
        raise MarketSummaryError("Snapshot TTL must be between 1 and 30 seconds")

    generated = _parse_utc(snapshot.get("generated_at_utc"), "generated_at_utc")
    expires = _parse_utc(snapshot.get("expires_at_utc"), "expires_at_utc")
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    window = (expires - generated).total_seconds()
    if window <= 0 or window > ttl + 0.01:
        raise MarketSummaryError("Snapshot expiry window does not match its TTL")
    if generated > current + timedelta(seconds=5):
        raise MarketSummaryError("Snapshot timestamp is in the future")
    if current >= expires:
        raise MarketSummaryError("ملخص GitHub منتهي الصلاحية؛ أُهملت البيانات القديمة")

    sources = snapshot.get("sources")
    if not isinstance(sources, list) or snapshot.get("source_count") != len(sources):
        raise MarketSummaryError("Snapshot source count mismatch")
    eligible_count = 0
    source_ids: set[str] = set()
    for source in sources:
        if not isinstance(source, dict):
            raise MarketSummaryError("Invalid source record")
        source_id = source.get("source_id")
        if not isinstance(source_id, str) or not source_id or source_id in source_ids:
            raise MarketSummaryError("Missing or duplicate source id")
        source_ids.add(source_id)
        metrics = source.get("metrics", [])
        quality = source.get("quality", {})
        if not isinstance(metrics, list) or not isinstance(quality, dict):
            raise MarketSummaryError(f"Invalid metrics or quality: {source_id}")
        if quality.get("downstream_eligible"):
            if not metrics or quality.get("has_instrument_relevant_metrics") is not True:
                raise MarketSummaryError(f"Ineligible source marked as usable: {source_id}")
            eligible_count += 1
    if snapshot.get("eligible_source_count") != eligible_count:
        raise MarketSummaryError("Eligible source count mismatch")

    markets = snapshot.get("markets")
    if not isinstance(markets, dict) or set(markets) != set(MARKET_BUCKETS):
        raise MarketSummaryError("Market buckets are invalid")
    for bucket in MARKET_BUCKETS:
        entries = markets.get(bucket)
        if not isinstance(entries, list):
            raise MarketSummaryError(f"Invalid market bucket: {bucket}")
        for source in entries:
            if not isinstance(source, dict) or source.get("source_id") not in source_ids:
                raise MarketSummaryError(f"Unknown source in market bucket: {bucket}")
            if not isinstance(source.get("metrics", []), list):
                raise MarketSummaryError(f"Invalid market metrics: {bucket}")

    digest = snapshot.get("content_sha256")
    if not isinstance(digest, str) or len(digest) != 64:
        raise MarketSummaryError("Missing SHA-256 digest")
    actual = hashlib.sha256(_canonical_payload(snapshot)).hexdigest()
    if not hmac.compare_digest(digest, actual):
        raise MarketSummaryError("Market summary SHA-256 verification failed")
    return snapshot


def fetch_summary(
    url: str,
    *,
    timeout_seconds: float = 5.0,
    now: datetime | None = None,
    opener: Any = urllib.request.urlopen,
) -> dict[str, Any]:
    """Fetch only the GitHub raw summary; never visit or scrape market source sites."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != "raw.githubusercontent.com":
        raise MarketSummaryError("The summary URL must use GitHub raw HTTPS")
    query = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    query.append(("_platforms_cache_bust", str(time.time_ns())))
    request_url = urllib.parse.urlunsplit((
        parsed.scheme, parsed.netloc, parsed.path,
        urllib.parse.urlencode(query), ""
    ))
    request = urllib.request.Request(
        request_url,
        headers={
            "Accept": "application/json",
            "Cache-Control": "no-cache, no-store, max-age=0",
            "Pragma": "no-cache",
            "User-Agent": "PlatformsApp-MarketSummaryReader/1.0",
        },
        method="GET",
    )
    try:
        with opener(request, timeout=timeout_seconds) as response:
            raw = response.read(MAX_SUMMARY_BYTES + 1)
    except Exception as exc:
        raise MarketSummaryError(f"تعذر جلب ملخص GitHub: {type(exc).__name__}") from exc
    if len(raw) > MAX_SUMMARY_BYTES:
        raise MarketSummaryError("Market summary exceeds the allowed size")
    try:
        snapshot = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MarketSummaryError("GitHub summary is not valid UTF-8 JSON") from exc
    return validate_snapshot(snapshot, now=now)


def eligible_sources(snapshot: dict[str, Any], market: str) -> list[dict[str, Any]]:
    if market not in MARKET_BUCKETS:
        raise MarketSummaryError(f"Unsupported market bucket: {market}")
    return [
        source for source in snapshot["markets"][market]
        if source.get("quality", {}).get("downstream_eligible") is True
        and source.get("metrics")
    ]
