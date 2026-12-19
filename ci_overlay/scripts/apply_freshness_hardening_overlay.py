from __future__ import annotations

import math
import re
from pathlib import Path

ROOT = Path.cwd()
SRC = ROOT / "_ci_source"

freshness_source = '''from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def source_timestamp_age_seconds(value: Any, *, now: datetime | None = None) -> float | None:
    """Return source age in seconds; invalid or timezone-naive timestamps fail closed."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        stamp = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if stamp.tzinfo is None:
        return None
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return (current.astimezone(timezone.utc) - stamp.astimezone(timezone.utc)).total_seconds()


def source_timestamp_is_fresh(
    value: Any,
    max_age_seconds: float,
    *,
    now: datetime | None = None,
    future_tolerance_seconds: float = 2.0,
) -> tuple[bool, float | None, str]:
    """Check the source clock independently of a persisted FRESH flag."""
    try:
        limit = float(max_age_seconds)
        tolerance = float(future_tolerance_seconds)
    except (TypeError, ValueError):
        return False, None, "Invalid freshness configuration."
    if limit <= 0 or tolerance < 0:
        return False, None, "Invalid freshness configuration."
    age = source_timestamp_age_seconds(value, now=now)
    if age is None:
        return False, None, "Source timestamp is missing, invalid, or lacks a timezone."
    if age < -tolerance:
        return False, age, "Source timestamp is in the future beyond clock-skew tolerance."
    if age > limit:
        return False, age, f"Source reading is stale ({age:.1f}s > {limit:.1f}s)."
    return True, max(0.0, age), "Source reading is fresh."
'''
(SRC / "platforms" / "freshness.py").write_text(freshness_source, encoding="utf-8")

def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f"Expected one {label} anchor, found {count}")
    return text.replace(old, new, 1)

# E8 source-age and rating/value consistency checks.
e8_path = SRC / "platforms" / "e8.py"
e8 = e8_path.read_text(encoding="utf-8")
e8 = replace_once(e8, "from platforms.db import PlatformsDB\n",
                  "from platforms.db import PlatformsDB\nfrom platforms.freshness import source_timestamp_is_fresh\n",
                  "E8 freshness import")
e8 = replace_once(
    e8,
    "    def __init__(self, db: PlatformsDB, enabled: bool = False):\n        self.db = db\n        self.enabled = enabled\n",
    "    def __init__(self, db: PlatformsDB, enabled: bool = False, max_reading_age_seconds: float = 12.0):\n        self.db = db\n        self.enabled = enabled\n        self.max_reading_age_seconds = float(max_reading_age_seconds)\n",
    "E8 max age",
)
e8 = replace_once(
    e8,
    "    def _reading_is_valid(reading: dict[str, Any] | None) -> tuple[bool, str]:\n",
    "    def _reading_is_valid(reading: dict[str, Any] | None, max_reading_age_seconds: float = 12.0) -> tuple[bool, str]:\n",
    "E8 validation signature",
)
e8 = replace_once(
    e8,
    '''        if reading.get("freshness_status") != "FRESH":
            return False, "Reading is stale or freshness is unknown."
''',
    '''        if reading.get("freshness_status") != "FRESH":
            return False, "Reading is stale or freshness is unknown."
        source_fresh, _source_age, source_reason = source_timestamp_is_fresh(
            reading.get("source_timestamp"), max_reading_age_seconds
        )
        if not source_fresh:
            return False, source_reason
''',
    "E8 source clock check",
)
e8 = replace_once(
    e8,
    '''        try:
            value = float(reading["value"])
        except (TypeError, ValueError):
            return False, "Needle value is not numeric."
        if not -1.0 <= value <= 1.0:
''',
    '''        try:
            value = float(reading["value"])
        except (TypeError, ValueError):
            return False, "Needle value is not numeric."
        if not math.isfinite(value):
            return False, "Needle value is not finite."
        if not -1.0 <= value <= 1.0:
''',
    "E8 finite value",
)
e8 = replace_once(
    e8,
    '''            if payload.get("rating_status") != "STABLE":
                return False, "The five-sector color classification is unavailable or unstable."
''',
    '''            if payload.get("rating_status") != "STABLE":
                return False, "The five-sector color classification is unavailable or unstable."
            try:
                fraction = float(payload["rating_sector_fraction"])
                boundaries = [float(item) for item in payload["rating_boundary_fractions"]]
            except (KeyError, TypeError, ValueError):
                return False, "The visual sector position or boundary metadata is missing."
            if not math.isfinite(fraction) or not 0.0 <= fraction <= 1.0:
                return False, "The visual sector position is outside the normalized gauge arc."
            expected_boundaries = [0.25, 0.45, 0.55, 0.75]
            if len(boundaries) != 4 or any(
                not math.isfinite(actual) or abs(actual - expected) > 1e-6
                for actual, expected in zip(boundaries, expected_boundaries)
            ):
                return False, "The visual rating boundaries do not match the approved five-sector dial."
            if min(abs(fraction - boundary) for boundary in boundaries) <= 0.0125:
                return False, "The needle is inside the ambiguous rating-boundary guard."
            expected_index = sum(fraction >= boundary for boundary in boundaries)
            expected_rating = ("STRONG_SELL", "SELL", "NEUTRAL", "BUY", "STRONG_BUY")[expected_index]
            if reading.get("rating") != expected_rating:
                return False, "The stored rating conflicts with the needle's calibrated sector."
            if abs(value - (-1.0 + 2.0 * fraction)) > 0.03:
                return False, "The numeric needle value conflicts with the calibrated sector position."
''',
    "E8 rating/value cross-check",
)
e8 = replace_once(
    e8,
    "        valid, reason = self._reading_is_valid(reading)\n",
    "        valid, reason = self._reading_is_valid(reading, self.max_reading_age_seconds)\n",
    "E8 configured age",
)
e8 = replace_once(
    e8,
    '''        if not valid:
            return {"status": "WAIT", "reason": reason}
''',
    '''        if not valid:
            # Preserve a strong-zone latch over an unknown/stale gap. Re-arm only
            # after a fresh non-strong reading, avoiding duplicate re-entry signals.
            return {"status": "WAIT", "reason": reason}
''',
    "E8 safe rearm behavior",
)
e8_path.write_text(e8, encoding="utf-8")

print("Applied source-time validation and five-sector/value consistency to E8.")
