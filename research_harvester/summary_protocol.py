from __future__ import annotations

import hashlib
import hmac
import json
import os
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


SCHEMA_VERSION = "1.0"
DEFAULT_TTL_SECONDS = 30
MARKET_BUCKETS = ("BTC", "XAUUSD", "COMEX_GC_MGC", "OTHER")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_utc(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Missing UTC timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def _compact_source(source: dict[str, Any]) -> dict[str, Any]:
    """Keep only fields needed by the local consumer; detailed evidence stays in the run artifact."""
    compact: dict[str, Any] = {}
    for key in (
        "source_id", "provider", "market", "role", "tier", "status",
        "transport_status", "captured_at_utc", "source_as_of_hint",
        "freshness_class", "instrument_scope", "capture_mode"
    ):
        if key in source:
            compact[key] = source[key]

    compact["metrics"] = list(source.get("metrics") or [])[:50]
    compact["quality"] = source.get("quality") or {
        "usable_metric_count": len(compact["metrics"]),
        "has_instrument_relevant_metrics": bool(compact["metrics"]),
        "downstream_eligible": bool(compact["metrics"]),
    }
    pages = []
    for page in (source.get("pages") or [])[:3]:
        pages.append({
            key: page.get(key)
            for key in ("requested_url", "final_url", "http_status", "title", "source_as_of_hint")
            if page.get(key) is not None
        })
    compact["pages"] = pages
    notes = source.get("notes", "")
    if notes:
        compact["notes"] = str(notes)[:700]
    return compact


def _market_buckets(sources: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    btc, gold, comex, other = [], [], [], []
    for source in sources:
        market = str(source.get("market", "")).upper()
        if "BTC" in market:
            btc.append(source)
        if "XAUUSD" in market or "GOLD" in market:
            gold.append(source)
        if "COMEX" in market or "GC" in market or "MGC" in market:
            comex.append(source)
        if not any(token in market for token in ("BTC", "XAUUSD", "GOLD", "COMEX", "GC", "MGC")):
            other.append(source)
    return {"BTC": btc, "XAUUSD": gold, "COMEX_GC_MGC": comex, "OTHER": other}


def build_snapshot(
    sources: list[dict[str, Any]],
    *,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    if ttl_seconds < 1 or ttl_seconds > 30:
        raise ValueError("Snapshot TTL must be between 1 and 30 seconds")
    created = (generated_at or now_utc()).astimezone(timezone.utc)
    compact_sources = [_compact_source(source) for source in sources]
    market_buckets = _market_buckets(compact_sources)
    status_counts: dict[str, int] = {}
    eligible_count = 0
    for source in compact_sources:
        status = str(source.get("status", "unknown"))
        status_counts[status] = status_counts.get(status, 0) + 1
        if source.get("quality", {}).get("downstream_eligible"):
            eligible_count += 1
    body: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "snapshot_id": str(uuid.uuid4()),
        "project": "PlatformsApp",
        "generated_at_utc": iso_utc(created),
        "expires_at_utc": iso_utc(created + timedelta(seconds=ttl_seconds)),
        "ttl_seconds": ttl_seconds,
        "purpose": "Research summary only. Not a trade execution instruction.",
        "source_count": len(compact_sources),
        "eligible_source_count": eligible_count,
        "status_counts": status_counts,
        "markets": market_buckets,
        "sources": compact_sources,
    }
    canonical = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    body["content_sha256"] = hashlib.sha256(canonical).hexdigest()
    return body


def validate_snapshot(snapshot: dict[str, Any], *, now: datetime | None = None) -> dict[str, Any]:
    if not isinstance(snapshot, dict):
        raise ValueError("Snapshot root must be an object")
    if snapshot.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("Unsupported snapshot schema")
    if snapshot.get("project") != "PlatformsApp":
        raise ValueError("Snapshot project mismatch")
    ttl = snapshot.get("ttl_seconds")
    if not isinstance(ttl, int) or ttl < 1 or ttl > DEFAULT_TTL_SECONDS:
        raise ValueError("Invalid snapshot TTL")
    generated = parse_utc(snapshot.get("generated_at_utc"))
    expires = parse_utc(snapshot.get("expires_at_utc"))
    current = (now or now_utc()).astimezone(timezone.utc)
    if expires <= generated or (expires - generated).total_seconds() > ttl + 0.01:
        raise ValueError("Snapshot expiry window is invalid")
    if generated > current + timedelta(seconds=5):
        raise ValueError("Snapshot timestamp is in the future")
    if current >= expires:
        raise TimeoutError("Snapshot expired; do not use stale market data")
    if not isinstance(snapshot.get("sources"), list):
        raise ValueError("Snapshot sources must be a list")
    if snapshot.get("source_count") != len(snapshot["sources"]):
        raise ValueError("Snapshot source count mismatch")
    if not isinstance(snapshot.get("markets"), dict) or set(snapshot["markets"]) != set(MARKET_BUCKETS):
        raise ValueError("Snapshot market buckets are invalid")
    for source in snapshot["sources"]:
        if not isinstance(source, dict) or not isinstance(source.get("metrics", []), list):
            raise ValueError("Invalid source record in summary")
        quality = source.get("quality", {})
        if quality.get("downstream_eligible") and not source.get("metrics"):
            raise ValueError("Source marked eligible without usable metrics")
    expected = snapshot.get("content_sha256")
    body = {key: value for key, value in snapshot.items() if key != "content_sha256"}
    canonical = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    actual = hashlib.sha256(canonical).hexdigest()
    if not isinstance(expected, str) or not hmac.compare_digest(expected, actual):
        raise ValueError("Snapshot integrity check failed")
    return snapshot


def write_snapshot_atomic(snapshot: dict[str, Any], destination: str | Path) -> Path:
    """Stage a complete new file, then atomically replace the current summary."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(snapshot, ensure_ascii=False, indent=2).encode("utf-8")
    fd, temp_name = tempfile.mkstemp(prefix=destination.name + ".", suffix=".next", dir=destination.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        check = json.loads(Path(temp_name).read_text(encoding="utf-8"))
        validate_snapshot(check)
        os.replace(temp_name, destination)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise
    return destination
