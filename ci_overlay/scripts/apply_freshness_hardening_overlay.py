from __future__ import annotations

import math
from pathlib import Path

ROOT = Path.cwd()
SRC = ROOT / "_ci_source"

# Shared freshness and visual-rating validation helpers.
freshness_path = SRC / "platforms" / "freshness.py"
if not freshness_path.exists():
    freshness_path.write_text("from __future__ import annotations\n\nfrom datetime import datetime, timezone\nfrom typing import Any\n\n\ndef source_timestamp_age_seconds(value: Any, *, now: datetime | None = None) -> float | None:\n    \"\"\"Return UTC source age in seconds; invalid or naive timestamps fail closed.\"\"\"\n    if not isinstance(value, str) or not value.strip():\n        return None\n    try:\n        stamp = datetime.fromisoformat(value.strip().replace(\"Z\", \"+00:00\"))\n    except (TypeError, ValueError):\n        return None\n    if stamp.tzinfo is None:\n        return None\n    current = now or datetime.now(timezone.utc)\n    if current.tzinfo is None:\n        raise ValueError(\"now must be timezone-aware\")\n    return (current.astimezone(timezone.utc) - stamp.astimezone(timezone.utc)).total_seconds()\n\n\ndef source_timestamp_is_fresh(\n    value: Any,\n    max_age_seconds: float,\n    *,\n    now: datetime | None = None,\n    future_tolerance_seconds: float = 2.0,\n) -> tuple[bool, float | None, str]:\n    \"\"\"Check source age independently of any persisted freshness flag.\"\"\"\n    try:\n        limit = float(max_age_seconds)\n        tolerance = float(future_tolerance_seconds)\n    except (TypeError, ValueError):\n        return False, None, \"Invalid freshness configuration.\"\n    if not math.isfinite(limit) or not math.isfinite(tolerance) or limit <= 0 or tolerance < 0:\n        return False, None, \"Invalid freshness configuration.\"\n    age = source_timestamp_age_seconds(value, now=now)\n    if age is None or not math.isfinite(age):\n        return False, None, \"Source timestamp is missing, invalid, or lacks a timezone.\"\n    if age < -tolerance:\n        return False, age, \"Source timestamp is in the future beyond clock-skew tolerance.\"\n    if age > limit:\n        return False, age, f\"Source reading is stale ({age:.1f}s > {limit:.1f}s).\"\n    return True, max(0.0, age), \"Source reading is fresh.\"\n", encoding="utf-8")
freshness = freshness_path.read_text(encoding="utf-8")
freshness = freshness.replace("from datetime import datetime, timezone", "import math\nfrom datetime import datetime, timezone", 1)
freshness_path.write_text(freshness, encoding="utf-8")
if "def validate_visual_rating_consistency(" not in freshness:
    freshness += '''

def validate_visual_rating_consistency(
    value: float,
    rating: str | None,
    payload: dict[str, Any],
    *,
    boundary_guard_fraction: float = 0.0125,
    value_tolerance: float = 0.03,
) -> tuple[bool, str]:
    """Verify that the normalized needle position, sector and rating agree."""
    import math

    try:
        fraction = float(payload["rating_sector_fraction"])
        boundaries = [float(item) for item in payload["rating_boundary_fractions"]]
        numeric_value = float(value)
    except (KeyError, TypeError, ValueError):
        return False, "Visual sector position or boundaries are missing or invalid."
    expected_boundaries = [0.25, 0.45, 0.55, 0.75]
    if (
        not math.isfinite(fraction) or not 0.0 <= fraction <= 1.0
        or not math.isfinite(numeric_value)
        or len(boundaries) != 4
        or any(not math.isfinite(actual) or abs(actual - expected) > 1e-6
               for actual, expected in zip(boundaries, expected_boundaries))
    ):
        return False, "Visual sector geometry is invalid or differs from the approved five-sector dial."
    if min(abs(fraction - boundary) for boundary in boundaries) <= boundary_guard_fraction:
        return False, "Needle is inside the ambiguous rating-boundary guard."
    expected_index = sum(fraction >= boundary for boundary in boundaries)
    expected_rating = ("STRONG_SELL", "SELL", "NEUTRAL", "BUY", "STRONG_BUY")[expected_index]
    if rating != expected_rating:
        return False, "Stored rating conflicts with the calibrated visual sector."
    if abs(numeric_value - (-1.0 + 2.0 * fraction)) > value_tolerance:
        return False, "Numeric value conflicts with the calibrated visual sector position."
    return True, "Visual rating and numeric value are consistent."
'''
    freshness_path.write_text(freshness, encoding="utf-8")

if "def load_calibration_state(" not in freshness:
    freshness += '''

def load_calibration_state(path: Any) -> dict[str, Any]:
    """Reload numeric calibration JSON on demand; fail closed on invalid files."""
    import json
    from pathlib import Path

    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}
'''
    freshness_path.write_text(freshness, encoding="utf-8")

# E8 and the dashboard call the same visual-sector contract.
e8_path = SRC / "platforms" / "e8.py"
e8 = e8_path.read_text(encoding="utf-8")
if "import math" not in e8:
    e8 = e8.replace("import json\n", "import json\nimport math\n", 1)
if "from platforms.freshness import" not in e8:
    e8 = e8.replace(
        "from platforms.db import PlatformsDB\n",
        "from platforms.db import PlatformsDB\nfrom platforms.freshness import source_timestamp_is_fresh, validate_visual_rating_consistency\n",
        1,
    )
old = '''            if payload.get("rating_status") != "STABLE":
                return False, "The five-sector color classification is unavailable or unstable."
'''
new = '''            if payload.get("rating_status") != "STABLE":
                return False, "The five-sector color classification is unavailable or unstable."
            sector_ok, sector_reason = validate_visual_rating_consistency(
                value, reading.get("rating"), payload
            )
            if not sector_ok:
                return False, sector_reason
'''
if e8.count(old) != 1:
    raise RuntimeError(f"Expected one E8 sector consistency block, found {e8.count(old)}")
e8 = e8.replace(old, new, 1)
# Wire source age into the generated E8 constructor and its validation method.
old_constructor = '''    def __init__(self, db: PlatformsDB, enabled: bool = False):
        self.db = db
        self.enabled = enabled
'''
new_constructor = '''    def __init__(
        self,
        db: PlatformsDB,
        enabled: bool = False,
        max_reading_age_seconds: float = 12.0,
    ):
        self.db = db
        self.enabled = enabled
        self.max_reading_age_seconds = float(max_reading_age_seconds)
'''
if e8.count(old_constructor) != 1:
    raise RuntimeError(f"E8 constructor anchor mismatch: {e8.count(old_constructor)}")
e8 = e8.replace(old_constructor, new_constructor, 1)

old_signature = '''    @staticmethod
    def _reading_is_valid(reading: dict[str, Any] | None) -> tuple[bool, str]:
'''
new_signature = '''    @staticmethod
    def _reading_is_valid(
        reading: dict[str, Any] | None,
        max_reading_age_seconds: float = 12.0,
    ) -> tuple[bool, str]:
'''
if e8.count(old_signature) != 1:
    raise RuntimeError(f"E8 validation signature anchor mismatch: {e8.count(old_signature)}")
e8 = e8.replace(old_signature, new_signature, 1)

old_freshness_check = '''        if reading.get("freshness_status") != "FRESH":
            return False, "Reading is stale or freshness is unknown."
'''
new_freshness_check = '''        if reading.get("freshness_status") != "FRESH":
            return False, "Reading is stale or freshness is unknown."
        source_fresh, _source_age, source_reason = source_timestamp_is_fresh(
            reading.get("source_timestamp"), max_reading_age_seconds
        )
        if not source_fresh:
            return False, source_reason
'''
if e8.count(old_freshness_check) != 1:
    raise RuntimeError(f"E8 source timestamp guard anchor mismatch: {e8.count(old_freshness_check)}")
e8 = e8.replace(old_freshness_check, new_freshness_check, 1)

old_value_check = '''        try:
            value = float(reading["value"])
        except (TypeError, ValueError):
            return False, "Needle value is not numeric."
        if not -1.0 <= value <= 1.0:
'''
new_value_check = '''        try:
            value = float(reading["value"])
        except (TypeError, ValueError):
            return False, "Needle value is not numeric."
        if not math.isfinite(value):
            return False, "Needle value is not finite."
        if not -1.0 <= value <= 1.0:
'''
if e8.count(old_value_check) != 1:
    raise RuntimeError(f"E8 finite-value guard anchor mismatch: {e8.count(old_value_check)}")
e8 = e8.replace(old_value_check, new_value_check, 1)

old_validation_call = '        valid, reason = self._reading_is_valid(reading)\n'
new_validation_call = '        valid, reason = self._reading_is_valid(reading, self.max_reading_age_seconds)\n'
if e8.count(old_validation_call) != 1:
    raise RuntimeError(f"E8 validation call anchor mismatch: {e8.count(old_validation_call)}")
e8 = e8.replace(old_validation_call, new_validation_call, 1)

e8_path.write_text(e8, encoding="utf-8")

# Runtime computes freshness from the source timestamp on every cycle.
runtime_path = SRC / "platforms" / "runtime.py"
runtime = runtime_path.read_text(encoding="utf-8")
if "source_timestamp_is_fresh" not in runtime:
    runtime = runtime.replace(
        "from platforms.e8 import E8DecisionEngine\n",
        "from platforms.e8 import E8DecisionEngine\nfrom platforms.freshness import source_timestamp_is_fresh\n",
        1,
    )
runtime = runtime.replace(
    "    e8 = E8DecisionEngine(db, enabled=bool(cfg.get(\"e8\", {}).get(\"enabled\", False)))\n",
    "    max_reading_age = float(cfg.get(\"visual_reader\", {}).get(\"max_capture_age_seconds\", 12.0))\n"
    "    e8 = E8DecisionEngine(db, enabled=bool(cfg.get(\"e8\", {}).get(\"enabled\", False)), "
    "max_reading_age_seconds=max_reading_age)\n",
    1,
)
old_valid = '''            valid_visual_frames = [
                timeframe for timeframe, reading in current.items()
                if reading
                and reading.get("provider") == "PlatformsVisualNeedleReader"
                and reading.get("verification_status") == "VISUAL_VALIDATED"
                and reading.get("freshness_status") == "FRESH"
            ]
'''
new_valid = '''            source_health = {}
            for timeframe, reading in current.items():
                fresh, age, age_reason = source_timestamp_is_fresh(
                    reading.get("source_timestamp") if reading else None,
                    max_reading_age,
                )
                valid = bool(
                    reading
                    and reading.get("provider") == "PlatformsVisualNeedleReader"
                    and reading.get("verification_status") == "VISUAL_VALIDATED"
                    and reading.get("freshness_status") == "FRESH"
                    and fresh
                )
                source_health[timeframe] = {
                    "current": valid,
                    "source_age_seconds": round(age, 3) if age is not None else None,
                    "freshness_reason": age_reason,
                }
            valid_visual_frames = [
                timeframe for timeframe in frame_keys if source_health[timeframe]["current"]
            ]
'''
if runtime.count(old_valid) != 1:
    raise RuntimeError(f"Runtime current-frame anchor mismatch: {runtime.count(old_valid)}")
runtime = runtime.replace(old_valid, new_valid, 1)
runtime = runtime.replace(
    '''                        "freshness_status": reading.get("freshness_status"),
                    } if reading else {"status": "MISSING"}
''',
    '''                        "freshness_status": reading.get("freshness_status"),
                        **source_health[timeframe],
                    } if reading else {"status": "MISSING", **source_health[timeframe]}
''',
    1,
)
runtime_path.write_text(runtime, encoding="utf-8")

# Identify the exact current DB record in the UI status JSON.
reader_path = SRC / "platforms" / "visual_reader.py"
reader = reader_path.read_text(encoding="utf-8")
if "source_timestamp_is_fresh" not in reader:
    reader = reader.replace(
        "from platforms.db import PlatformsDB\n",
        "from platforms.db import PlatformsDB\nfrom platforms.freshness import source_timestamp_is_fresh\n",
        1,
    )
old_reader_age = '''                            source_age = timestamp_age_seconds(source_stamp)
                            freshness = "FRESH" if source_age is not None and source_age <= max_age else "STALE"
'''
new_reader_age = '''                            source_fresh, source_age, freshness_reason = source_timestamp_is_fresh(
                                source_stamp, max_age
                            )
                            freshness = "FRESH" if source_fresh else "STALE"
                            frame_status[key]["source_timestamp_fresh"] = source_fresh
                            frame_status[key]["source_age_seconds"] = source_age
                            frame_status[key]["freshness_reason"] = freshness_reason
'''
if reader.count(old_reader_age) != 1:
    raise RuntimeError(f"Reader source timestamp validation anchor mismatch: {reader.count(old_reader_age)}")
reader = reader.replace(old_reader_age, new_reader_age, 1)
needle = "                            db.publish_reading(reading, history_min_value_delta=min_delta)\n"
if "frame_status[key][\"reading_id\"] = reading[\"reading_id\"]" not in reader:
    if reader.count(needle) != 1:
        raise RuntimeError("Reader publication identity anchor mismatch")
    reader = reader.replace(
        needle,
        needle
        + "                            frame_status[key][\"reading_id\"] = reading[\"reading_id\"]\n"
        + "                            frame_status[key][\"verification_status\"] = reading[\"verification_status\"]\n"
        + "                            frame_status[key][\"rating\"] = reading[\"rating\"]\n",
        1,
    )
reader_path.write_text(reader, encoding="utf-8")

# Dashboard refuses stale, uncalibrated or mismatched readings in every tab.
dashboard_path = SRC / "ui" / "dashboard.py"
dashboard = dashboard_path.read_text(encoding="utf-8")
root_anchor = 'ROOT = Path(CFG["_root"])\n'
root_replacement = (
    root_anchor
    + 'calibration_path = resolve_path(CFG, CFG["visual_reader"]["calibration_path"])\n'
    + 'heartbeat_path = resolve_path(CFG, CFG["storage"]["heartbeat_path"])\n'
    + 'visual_status_path = resolve_path(CFG, CFG["visual_reader"]["status_path"])\n'
)
if dashboard.count(root_anchor) != 1:
    raise RuntimeError("Dashboard calibration/status path insertion anchor mismatch")
dashboard = dashboard.replace(root_anchor, root_replacement, 1)
if "import math" not in dashboard:
    dashboard = dashboard.replace("import json\n", "import json\nimport math\n", 1)

if "source_timestamp_is_fresh" not in dashboard:
    dashboard = dashboard.replace(
        "from platforms.db import PlatformsDB\n",
        "from platforms.db import PlatformsDB\nfrom platforms.freshness import source_timestamp_age_seconds, source_timestamp_is_fresh, validate_visual_rating_consistency, load_calibration_state\n",
        1,
    )

start = dashboard.index("def calibration_is_ready(item: Any) -> bool:\n")
end = dashboard.index("\n\ndef timestamp_age_seconds", start)
new_calibration = '''def calibration_is_ready(item: Any) -> bool:
    required = {
        "center_x_ratio", "center_y_ratio", "arc_start_deg", "arc_end_deg",
        "radius_min_ratio", "radius_max_ratio", "scale_min", "scale_max",
        "calibration_image_size", "min_confidence", "min_parallel_candidates",
    }
    if not isinstance(item, dict) or not required.issubset(item):
        return False
    try:
        values = [float(item[key]) for key in (
            "center_x_ratio", "center_y_ratio", "arc_start_deg", "arc_end_deg",
            "radius_min_ratio", "radius_max_ratio", "scale_min", "scale_max",
            "min_confidence",
        )]
        width, height = (int(value) for value in item["calibration_image_size"])
        min_parallel = int(item["min_parallel_candidates"])
    except (TypeError, ValueError, KeyError):
        return False
    if not all(math.isfinite(value) for value in values):
        return False
    cx, cy, start, end, r_min, r_max, scale_min, scale_max, confidence = values
    return bool(
        0.0 <= cx <= 1.0 and 0.0 <= cy <= 1.0
        and 35.0 <= abs(end - start) <= 300.0
        and 0.0 < r_min < r_max
        and -1.0 <= scale_min < scale_max <= 1.0
        and 0.0 < confidence <= 1.0
        and width >= 220 and height >= 140
        and min_parallel >= 1
    )
'''
dashboard = dashboard[:start] + new_calibration + dashboard[end:]

timestamp_anchor = '''def timestamp_age_seconds(value: str | None) -> float | None:
    if not value:
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - stamp.astimezone(timezone.utc)).total_seconds())
    except (TypeError, ValueError):
        return None


'''
timestamp_replacement = timestamp_anchor + '''MAX_READING_AGE_SECONDS = float(CFG.get("visual_reader", {}).get("max_capture_age_seconds", 12.0))

# Initial status snapshots required by the first render of all dashboard tabs.
heartbeat = read_json(heartbeat_path)
visual_status = read_json(visual_status_path)
visual_frames = visual_status.get("frames", {}) if isinstance(visual_status.get("frames", {}), dict) else {}
runtime_status = heartbeat.get("status", "لم يبدأ")
reader_status = visual_status.get("status", "لم يبدأ")
reader_updated = visual_status.get("updated_at") or visual_status.get("captured_at")
reader_age = timestamp_age(reader_updated)


def current_calibration_state() -> dict[str, Any]:
    """Reload numeric calibration on every fragment refresh; never cache image data."""
    return load_calibration_state(calibration_path)


@st.fragment(run_every=max(1.0, float(CFG.get("visual_reader", {}).get("capture_interval_seconds", 2.0))))
def render_calibration_health() -> None:
    active = current_calibration_state()
    count = sum(calibration_is_ready(active.get(key)) for key in FRAME_KEYS)
    st.metric("معايرة الإطارات", f"{count} / 4")


def frame_state_is_accepted(frame_key: str, state: dict[str, Any]) -> bool:
    active_calibrations = current_calibration_state()
    frame_calibration = active_calibrations.get(frame_key)
    if not calibration_is_ready(frame_calibration):
        return False
    fresh, _age, _reason = source_timestamp_is_fresh(
        state.get("source_timestamp"), MAX_READING_AGE_SECONDS
    )
    try:
        value = float(state.get("value"))
        confidence = float(state.get("confidence", 0.0))
        samples = int(state.get("stability_samples", 0) or 0)
        required_samples = int(CFG.get("visual_reader", {}).get("stability_sample_count", 3))
        minimum_confidence = float(frame_calibration.get("min_confidence", 0.62))
    except (TypeError, ValueError):
        return False
    return bool(
        fresh
        and state.get("status") == "VISUAL_ESTIMATE"
        and state.get("stability_status") == "STABLE"
        and samples >= max(3, required_samples)
        and state.get("provider_origin_verified") is True
        and math.isfinite(value) and -1.0 <= value <= 1.0
        and math.isfinite(confidence) and confidence >= minimum_confidence
    )


def current_db_reading(frame_key: str, row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row or row.get("timeframe") != frame_key:
        return None
    active_calibrations = current_calibration_state()
    if not calibration_is_ready(active_calibrations.get(frame_key)):
        return None
    if (
        row.get("provider") != "PlatformsVisualNeedleReader"
        or row.get("freshness_status") != "FRESH"
        or row.get("verification_status") != "VISUAL_VALIDATED"
    ):
        return None
    fresh, age, _reason = source_timestamp_is_fresh(
        row.get("source_timestamp"), MAX_READING_AGE_SECONDS
    )
    if not fresh:
        return None
    try:
        payload = json.loads(row.get("payload_json") or "{}")
        value = float(row.get("value"))
        samples = int(payload.get("stability_samples", 0) or 0)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    if (
        payload.get("reading_kind") != "CALIBRATED_VISUAL_NEEDLE_POSITION"
        or payload.get("provider_origin_verified") is not True
        or payload.get("stability_status") != "STABLE"
        or samples < 3
        or not math.isfinite(value)
        or not -1.0 <= value <= 1.0
    ):
        return None
    rating = row.get("rating")
    sector_ok, _sector_reason = validate_visual_rating_consistency(value, rating, payload)
    if payload.get("rating_status") != "STABLE" or not sector_ok:
        return None
    return {
        "value": value, "rating": rating,
        "age_seconds": age, "reading_id": row.get("reading_id"),
    }


'''
if dashboard.count(timestamp_anchor) != 1:
    raise RuntimeError(f"Dashboard timestamp helper anchor mismatch: {dashboard.count(timestamp_anchor)}")
dashboard = dashboard.replace(timestamp_anchor, timestamp_replacement, 1)

dashboard = dashboard.replace(
    '''runtime_status = heartbeat.get("status", "لم يبدأ")
reader_status = visual_status.get("status", "لم يبدأ")
reader_updated = visual_status.get("updated_at") or visual_status.get("captured_at")
reader_age = timestamp_age(reader_updated)
ready_calibrations = sum(calibration_is_ready(calibration.get(key)) for key in FRAME_KEYS)
''',
    '''runtime_status = heartbeat.get("status", "لم يبدأ")
reader_status = visual_status.get("status", "لم يبدأ")
reader_updated = visual_status.get("updated_at") or visual_status.get("captured_at")
reader_age = timestamp_age(reader_updated)
reader_fresh, _reader_age_seconds, _reader_reason = source_timestamp_is_fresh(
    reader_updated, MAX_READING_AGE_SECONDS
)
heartbeat_fresh, _heartbeat_age_seconds, _heartbeat_reason = source_timestamp_is_fresh(
    heartbeat.get("heartbeat_at"), 5.0
)
if not reader_fresh:
    reader_status = "متأخر — لا توجد دورة التقاط حديثة"
if not heartbeat_fresh:
    runtime_status = "متوقف أو متأخر — النبضة قديمة"
ready_calibrations = sum(calibration_is_ready(calibration.get(key)) for key in FRAME_KEYS)
''',
    1,
)

frag_start = dashboard.index("@st.fragment(")
frag_end = dashboard.index("\n\n# The compact health strip", frag_start)
new_fragment = '''def render_calibration_health() -> None:
    active = current_calibration_state()
    count = sum(calibration_is_ready(active.get(key)) for key in FRAME_KEYS)
    st.metric("معايرة الإطارات", f"{count} / 4")


def frame_state_is_accepted(frame_key: str, state: dict[str, Any]) -> bool:
    active_calibrations = current_calibration_state()
    frame_calibration = active_calibrations.get(frame_key)
    if not calibration_is_ready(frame_calibration):
        return False
    fresh, _age, _reason = source_timestamp_is_fresh(
        state.get("source_timestamp"), MAX_READING_AGE_SECONDS
    )
    try:
        value = float(state.get("value"))
        confidence = float(state.get("confidence", 0.0))
        samples = int(state.get("stability_samples", 0) or 0)
        required_samples = int(CFG.get("visual_reader", {}).get("stability_sample_count", 3))
        minimum_confidence = float(frame_calibration.get("min_confidence", 0.62))
    except (TypeError, ValueError):
        return False
    return bool(
        fresh
        and state.get("status") == "VISUAL_ESTIMATE"
        and state.get("stability_status") == "STABLE"
        and samples >= max(3, required_samples)
        and state.get("provider_origin_verified") is True
        and math.isfinite(value) and -1.0 <= value <= 1.0
        and math.isfinite(confidence) and confidence >= minimum_confidence
    )


def current_db_reading(frame_key: str, row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row or row.get("timeframe") != frame_key:
        return None
    if not calibration_is_ready(current_calibration_state().get(frame_key)):
        return None
    if (
        row.get("provider") != "PlatformsVisualNeedleReader"
        or row.get("freshness_status") != "FRESH"
        or row.get("verification_status") != "VISUAL_VALIDATED"
    ):
        return None
    fresh, age, _reason = source_timestamp_is_fresh(
        row.get("source_timestamp"), MAX_READING_AGE_SECONDS
    )
    if not fresh:
        return None
    try:
        payload = json.loads(row.get("payload_json") or "{}")
        value = float(row.get("value"))
        samples = int(payload.get("stability_samples", 0) or 0)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    if (
        payload.get("reading_kind") != "CALIBRATED_VISUAL_NEEDLE_POSITION"
        or payload.get("provider_origin_verified") is not True
        or payload.get("stability_status") != "STABLE"
        or samples < 3
        or not math.isfinite(value)
        or not -1.0 <= value <= 1.0
    ):
        return None
    rating = row.get("rating")
    sector_ok, _sector_reason = validate_visual_rating_consistency(value, rating, payload)
    if payload.get("rating_status") != "STABLE" or not sector_ok:
        return None
    return {
        "value": value, "rating": rating,
        "age_seconds": age, "reading_id": row.get("reading_id"),
    }


@st.fragment(run_every=max(1.0, float(CFG.get("visual_reader", {}).get("capture_interval_seconds", 2.0))))
def render_frame_reading_table(frame_key: str, frame_label: str) -> None:
    """Render only a source-fresh SQLite record and never leave stale ratings visible."""
    latest_status = read_json(visual_status_path)
    frames = latest_status.get("frames", {})
    state = frames.get(frame_key, {}) if isinstance(frames, dict) else {}
    live_accepted = frame_state_is_accepted(frame_key, state)
    stored = current_db_reading(frame_key, DB.latest_reading(frame_key))
    matching_current = bool(
        live_accepted and stored
        and state.get("reading_id")
        and state.get("reading_id") == stored.get("reading_id")
    )
    if stored:
        value_text = f"{stored['value']:+.4f}"
        labels = {
            "STRONG_SELL": "بيع قوي", "SELL": "بيع", "NEUTRAL": "حياد",
            "BUY": "شراء", "STRONG_BUY": "شراء قوي",
        }
        rating_text = labels.get(stored.get("rating"), "غير متاح")
        age_text = f"{int(stored['age_seconds'])} ثانية"
        if matching_current:
            status_text = "مستقرة — معرّف القراءة مطابق للسجل الحالي في SQLite"
            try:
                position = state.get("position_percent")
                position_text = f"{float(position):.2f}%" if position is not None else "—"
                confidence = f"{float(state.get('confidence', 0.0)):.1%}"
            except (TypeError, ValueError):
                position_text, confidence = "—", "—"
        else:
            status_text = "آخر قراءة ثابتة حديثة — العينة الجديدة قيد التحقق"
            position_text, confidence = "—", "—"
    else:
        value_text, rating_text = "غير متاح", "غير متاح"
        position_text, confidence, age_text = "—", "—", "—"
        status_text = str(state.get("status", "بانتظار قراءة موثوقة"))
        fresh, age, reason = source_timestamp_is_fresh(
            state.get("source_timestamp"), MAX_READING_AGE_SECONDS
        )
        if not fresh:
            status_text = "قراءة قديمة أو وقت مصدر غير صالح — أُخفي الرقم والتصنيف"
            if age is not None:
                age_text = f"{int(max(0.0, age))} ثانية"
        elif not calibration_is_ready(current_calibration_state().get(frame_key)):
            status_text = "المعايرة غير صالحة أو غير مكتملة"
        elif state.get("provider_origin_verified") is not True:
            status_text = "مصدر TradingView غير مؤكد"
    st.table([{
        "الإطار": frame_key, "رقم الشوكة": value_text, "التصنيف": rating_text,
        "الموضع": position_text, "الثقة": confidence, "عمر آخر قراءة": age_text,
        "حالة القراءة": status_text,
    }])
    st.caption(f"آخر معرّف قراءة صالح: {stored.get('reading_id') if stored else 'لا توجد قراءة حديثة'}")
    st.caption("تُحلّل صورة الملخص في الذاكرة فقط ثم تُحرّر؛ لا يُحتفظ بملفات PNG على القرص.")
    if not matching_current:
        st.caption("تُعرض آخر قراءة ثابتة فقط داخل نافذة الحداثة؛ وعند انتهائها يُحجب الرقم والتصنيف معًا.")
'''
dashboard = dashboard[:frag_start] + new_fragment + dashboard[frag_end:]

health_start = dashboard.index("# The compact health strip")
health_end = dashboard.index("\n\nif st.button", health_start)
dynamic_health = '''# The compact health strip refreshes independently of the selected tab.
@st.fragment(run_every=max(1.0, float(CFG.get("visual_reader", {}).get("capture_interval_seconds", 2.0))))
def render_compact_health_strip() -> None:
    current_heartbeat = read_json(heartbeat_path)
    current_reader = read_json(visual_status_path)
    current_runtime_status = current_heartbeat.get("status", "لم يبدأ")
    current_reader_status = current_reader.get("status", "لم يبدأ")
    current_reader_updated = current_reader.get("updated_at") or current_reader.get("captured_at")
    heartbeat_fresh, _heartbeat_age, _heartbeat_reason = source_timestamp_is_fresh(
        current_heartbeat.get("heartbeat_at"), 5.0
    )
    reader_fresh, _reader_age, _reader_reason = source_timestamp_is_fresh(
        current_reader_updated, MAX_READING_AGE_SECONDS
    )
    if not heartbeat_fresh:
        current_runtime_status = "متوقف أو متأخر — النبضة قديمة"
    if not reader_fresh:
        current_reader_status = "متأخر — لا توجد دورة التقاط حديثة"
    current_calibrations = current_calibration_state()
    calibration_count = sum(calibration_is_ready(current_calibrations.get(key)) for key in FRAME_KEYS)
    health = st.columns(4, gap="medium")
    health[0].metric("حالة Runtime", current_runtime_status)
    health[1].metric("قارئ الشوكة", current_reader_status)
    health[2].metric("معايرة الإطارات", f"{calibration_count} / 4")
    health[3].metric("آخر دورة التقاط", timestamp_age(current_reader_updated))


render_compact_health_strip()
'''
dashboard = dashboard[:health_start] + dynamic_health + dashboard[health_end:]

old_overview = '''        status = frame_status.get("status", "WAITING_FOR_CAPTURE")
        is_ready = status == "VISUAL_ESTIMATE" and frame_status.get("value") is not None
        value_text = f"{float(frame_status['value']):+.4f}" if is_ready else "غير متاح"
'''
new_overview = '''        status = frame_status.get("status", "WAITING_FOR_CAPTURE")
        live_accepted = frame_state_is_accepted(key, frame_status)
        db_current = current_db_reading(key, latest)
        matching_current = bool(
            live_accepted and db_current and frame_status.get("reading_id")
            and frame_status.get("reading_id") == db_current.get("reading_id")
        )
        is_ready = db_current is not None
        value_text = f"{db_current['value']:+.4f}" if db_current else "غير متاح"
        if db_current and not matching_current:
            status = "آخر قراءة ثابتة حديثة — الالتقاط الحالي قيد التحقق"
'''
if dashboard.count(old_overview) != 1:
    raise RuntimeError("Overview status block anchor mismatch")
dashboard = dashboard.replace(old_overview, new_overview, 1)

old_overview_caption = '''            if is_ready:
                st.metric("موضع الشوكة التقديري", value_text)
                st.caption(f"الثقة: {frame_status.get('confidence', '—')} · {timestamp_age(frame_status.get('source_timestamp'))}")
'''
new_overview_caption = '''            if is_ready:
                st.metric("موضع الشوكة التقديري", value_text)
                st.caption(
                    f"ثقة {float(frame_status.get('confidence', 0.0)):.1%} · عمر المصدر {int(db_current['age_seconds'])} ثانية"
                    if matching_current else f"آخر قراءة ثابتة · عمرها {int(db_current['age_seconds'])} ثانية"
                )
'''
if dashboard.count(old_overview_caption) != 1:
    raise RuntimeError("Overview age caption anchor mismatch")
dashboard = dashboard.replace(old_overview_caption, new_overview_caption, 1)

old_capture = '''                status = frame_state.get("status", "WAITING_FOR_CAPTURE")
                if (
                    status == "VISUAL_ESTIMATE"
                    and frame_state.get("stability_status") == "STABLE"
                    and frame_state.get("value") is not None
                ):
                    st.metric("موضع الشوكة التقديري", f"{float(frame_state['value']):+.4f}")
                    st.caption(
                        f"الثقة {float(frame_state.get('confidence', 0.0)):.1%} · "
                        f"{timestamp_age(frame_state.get('source_timestamp'))}"
                    )
                else:
                    st.info(f"حالة القارئ: {status}")
'''
new_capture = '''                status = frame_state.get("status", "WAITING_FOR_CAPTURE")
                stored_frame = current_db_reading(key, DB.latest_reading(key))
                live_frame_ok = frame_state_is_accepted(key, frame_state)
                if stored_frame:
                    st.metric("آخر موضع شوكة ثابت وحديث", f"{stored_frame['value']:+.4f}")
                    st.caption(f"عمر المصدر {int(stored_frame['age_seconds'])} ثانية")
                    if not live_frame_ok:
                        st.caption("العينة الحية الجديدة لم تجتز شروط القبول؛ المعروض هو آخر قراءة صالحة.")
                else:
                    st.info(f"حالة القارئ: {status} — لا توجد قراءة حديثة معتمدة.")
'''
if dashboard.count(old_capture) != 1:
    raise RuntimeError("Capture tab live display anchor mismatch")
dashboard = dashboard.replace(old_capture, new_capture, 1)

dashboard = dashboard.replace(
    "التقاط التشغيل اليومي يعمل في الذاكرة فقط ولا ينشئ أرشيف PNG.",
    "التقاط التشغيل اليومي يعمل في الذاكرة فقط ولا ينشئ أرشيف PNG. تُحجب القراءة تلقائيًا عند انتهاء نافذة الحداثة."
)
capture_metric_old = 'status_cols[2].metric("معايرات مكتملة", f"{ready_calibrations}/4")'
capture_metric_new = "with status_cols[2]:\n        render_calibration_health()"
if dashboard.count(capture_metric_old) != 1:
    raise RuntimeError("Capture tab calibration metric anchor mismatch")
dashboard = dashboard.replace(capture_metric_old, capture_metric_new, 1)

dashboard = dashboard.replace(
    "calibration_is_ready(calibration.get(key))",
    "calibration_is_ready(current_calibration_state().get(key))",
)
required_dashboard_symbols = (
    "heartbeat_path = resolve_path(",
    "visual_status_path = resolve_path(",
    "calibration_path = resolve_path(",
    "heartbeat = read_json(heartbeat_path)",
    "visual_status = read_json(visual_status_path)",
    "runtime_status = heartbeat.get(",
    "reader_status = visual_status.get(",
    "def render_calibration_health()",
    "def frame_state_is_accepted(",
    "def current_db_reading(",
    "def render_frame_reading_table(",
    "def render_compact_health_strip()",
)
missing_symbols = [item for item in required_dashboard_symbols if item not in dashboard]
if missing_symbols:
    raise RuntimeError(f"Generated dashboard is missing required live status setup: {missing_symbols}")
compile(dashboard, str(dashboard_path), "exec")
dashboard_path.write_text(dashboard, encoding="utf-8")


# Make all packaged release metadata agree on 0.1.15-alpha.
cfg_path = SRC / "config" / "platforms.toml"
cfg_text = cfg_path.read_text(encoding="utf-8")
config_version_old = 'version = "0.1.14-alpha"'
if cfg_text.count(config_version_old) != 1:
    raise RuntimeError("Expected exactly one 0.1.14 config version.")
cfg_path.write_text(cfg_text.replace(config_version_old, 'version = "0.1.15-alpha"', 1), encoding="utf-8")
(SRC / "VERSION").write_text("0.1.15-alpha\n", encoding="utf-8")

packager_path = ROOT / "ci_overlay" / "scripts" / "package_release.py"
packager = packager_path.read_text(encoding="utf-8")
packager_old = 'VERSION = "0.1.14-alpha"'
if packager.count(packager_old) != 1:
    raise RuntimeError("Expected exactly one 0.1.14 packager version.")
packager = packager.replace(packager_old, 'VERSION = "0.1.15-alpha"', 1)
required_anchor = '        "platforms/visual_reader.py",\n        "platforms/visual_calibrator.py",\n'
if packager.count(required_anchor) == 1 and '"platforms/freshness.py"' not in packager:
    packager = packager.replace(required_anchor, required_anchor + '        "platforms/freshness.py",\n', 1)
compile(packager, str(packager_path), "exec")
packager_path.write_text(packager, encoding="utf-8")
meta_anchor = '                "max_capture_age_seconds": 12.0,'
if packager.count(meta_anchor) != 1:
    raise RuntimeError(f"Packager freshness manifest anchor mismatch: {packager.count(meta_anchor)}")
packager = packager.replace(
    meta_anchor,
    meta_anchor + '\n                "source_timestamp_enforced_by": ["VisualReader", "E8", "Runtime", "Dashboard"],'
        + '\n                "future_timestamp_tolerance_seconds": 2.0,'
        + '\n                "display_requires_sqlite_reading_id_match": True,',
    1,
)
compile(packager, str(packager_path), "exec")
packager_path.write_text(packager, encoding="utf-8")

readme_path = SRC / "README_AR.md"
readme = readme_path.read_text(encoding="utf-8").replace("0.1.14-alpha", "0.1.15-alpha").replace("0.1.12-alpha", "0.1.15-alpha")
readme_path.write_text(readme, encoding="utf-8")
changelog_path = SRC / "CHANGELOG.md"
changelog = changelog_path.read_text(encoding="utf-8")
entry = """## 0.1.15-alpha — حماية حداثة المصدر واتساق تصنيف E8

- التحقق من عمر source_timestamp داخل E8 مستقلًا عن freshness_status المخزن، مع رفض الأوقات المفقودة أو غير الصالحة أو المستقبلية أو القديمة.
- جعل Runtime واللوحة يحسبان عمر المصدر الفعلي ويخفيان القراءات والتصنيفات المنتهية الصلاحية.
- ربط كل حالة مرئية بمعرّف القراءة الحالي في SQLite لمنع عرض سجل مختلف على أنه مطابق.
- التحقق من تطابق التصنيف اللوني مع النسبة الرقمية للقوس والحدود الخمسة المعتمدة.
- الاحتفاظ بحالة المنطقة القوية خلال فجوة مصدر مجهولة لمنع إعادة الإشارة عند عودة نفس المنطقة قبل رصد خروج موثوق.
- إضافة اختبارات مستقلة للحداثة المستقبلية والقديمة واتساق التصنيف وإعادة الدخول واتجاه طرفَي معايرة القوس.

"""
if "## 0.1.15-alpha" not in changelog:
    changelog_path.write_text(entry + changelog, encoding="utf-8")
limits_path = SRC / "docs" / "KNOWN_LIMITATIONS_AR.md"
limits = limits_path.read_text(encoding="utf-8").replace("0.1.14-alpha", "0.1.15-alpha")
limits += """

## 14. صلاحية القراءة بعد توقف المصدر

علامة FRESH في قاعدة البيانات ليست مؤقتًا ذاتيًا. يحسب E8 وRuntime واللوحة عمر source_timestamp الحالي، ويخفون أي قيمة/تصنيف تجاوز 12 ثانية أو ذات طابع زمني غير صالح أو مستقبلي بأكثر من ثانيتين. عند فجوة مجهولة أثناء منطقة قوية، لا يعاد إصدار إشارة تلقائيًا عند عودة نفس المنطقة؛ يلزم رصد خروج حديث ثم دخول جديد.
"""
limits_path.write_text(limits, encoding="utf-8")
verification_path = SRC / "docs" / "BUILD_VERIFICATION.txt"
verify = verification_path.read_text(encoding="utf-8").replace("0.1.14-alpha", "0.1.15-alpha")
verify += "\nCalibration geometry: the -1 scale endpoint must be left of the pivot and the +1 endpoint right of the pivot, both on the upper gauge arc; reverse/lower-arc selections fail closed. Freshness: E8, Runtime and UI independently enforce max_capture_age_seconds using UTC source_timestamp; missing/naive/malformed, far-future and stale readings fail closed. Dashboard display also requires the same reading_id in reader status and SQLite.\n"
verification_path.write_text(verify, encoding="utf-8")

# Reject reversed or lower-half calibration clicks for the fixed upper semicircle dial.
calibrator_path = SRC / "platforms" / "visual_calibrator.py"
calibrator = calibrator_path.read_text(encoding="utf-8")
old_calibration = '''    start_angle = _angle(center, min_endpoint)
    end_angle = _angle(center, max_endpoint)
    angle_span = (end_angle - start_angle + 540.0) % 360.0 - 180.0
    if abs(angle_span) < 35.0 or abs(angle_span) > 300.0:
        raise ValueError("The selected scale endpoints do not define a plausible gauge arc.")
'''
new_calibration = '''    # This application uses the upper semicircle dial: -1 is left of the pivot
    # and +1 is right. Reject reversed clicks rather than silently mirroring values.
    if not (min_endpoint[0] < center[0] < max_endpoint[0]):
        raise ValueError("For this gauge, select the -1 endpoint to the left of the pivot and +1 to the right.")
    upper_arc_tolerance = basis * 0.06
    if (
        min_endpoint[1] > center[1] + upper_arc_tolerance
        or max_endpoint[1] > center[1] + upper_arc_tolerance
    ):
        raise ValueError("Both scale endpoints must lie on the upper half of the gauge arc.")
    start_angle = _angle(center, min_endpoint)
    end_angle = _angle(center, max_endpoint)
    angle_span = (end_angle - start_angle + 540.0) % 360.0 - 180.0
    if angle_span >= -35.0 or abs(angle_span) > 300.0:
        raise ValueError("The -1-to-+1 endpoints must define a left-to-right upper gauge arc.")
'''
if calibrator.count(old_calibration) != 1:
    raise RuntimeError(f"Calibration direction anchor mismatch: {calibrator.count(old_calibration)}")
calibrator_path.write_text(calibrator.replace(old_calibration, new_calibration, 1), encoding="utf-8")

checklist_path = SRC / "docs" / "CALIBRATION_ACCEPTANCE_CHECKLIST_AR.md"
checklist = checklist_path.read_text(encoding="utf-8")
checklist_old = "2. لكل إطار على حدة، حدد مركز محور الشوكة ثم طرف التدريج -1.0 ثم +1.0."
checklist_new = "2. لكل إطار على حدة، حدد مركز محور الشوكة، ثم الطرف الأيسر للتدريج (-1.0)، ثم الطرف الأيمن (+1.0) على القوس العلوي. لا تعكس الترتيب."
if checklist.count(checklist_old) != 1:
    raise RuntimeError("Calibration checklist endpoint-order anchor mismatch.")
checklist_path.write_text(checklist.replace(checklist_old, checklist_new, 1), encoding="utf-8")

print("Applied source-time validation to E8/Runtime, record identity to UI, and stale-data suppression in every dashboard view.")
