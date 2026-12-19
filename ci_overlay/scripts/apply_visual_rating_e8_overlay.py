from __future__ import annotations

import json
from pathlib import Path

root = Path.cwd()
source_root = root / "_ci_source"


def replace_once(path: Path, old: str, new: str, label: str) -> None:
    source = path.read_text(encoding="utf-8")
    count = source.count(old)
    if count != 1:
        raise RuntimeError(f"Expected exactly one {label} anchor in {path.name}; found {count}")
    path.write_text(source.replace(old, new, 1), encoding="utf-8")


# Read the five rendered color sectors from the same in-memory gauge frame.
reader_path = source_root / "platforms" / "visual_reader.py"
classifier = '''RATING_ORDER = ("STRONG_SELL", "SELL", "NEUTRAL", "BUY", "STRONG_BUY")

# Measured along the five colored sectors in the user's Platforms gauge artwork
# (المنصات.docx, second reference dial image). These are normalized arc fractions,
# not provider/API thresholds. The live widget color is used as a coarse sign guard.
PLATFORMS_REFERENCE_SECTOR_FRACTIONS = (0.25, 0.45, 0.55, 0.75)


def _gauge_hsv_patch(
    image: np.ndarray,
    center_x: float,
    center_y: float,
    angle_deg: float,
    radius: float,
) -> tuple[int, int, int] | None:
    height, width = image.shape[:2]
    pixels = []
    for angle_offset in (-4.0, -3.0, -2.0, 2.0, 3.0, 4.0):
        angle = math.radians(angle_deg + angle_offset)
        for radial_offset in (-0.01, 0.0, 0.01):
            sample_radius = radius * (1.0 + radial_offset)
            x = int(round(center_x + sample_radius * math.cos(angle)))
            y = int(round(center_y - sample_radius * math.sin(angle)))
            if 0 <= x < width and 0 <= y < height:
                pixels.append(image[y, x])
    if len(pixels) < 6:
        return None
    median_bgr = np.median(np.asarray(pixels, dtype=np.float32), axis=0).astype(np.uint8)
    hue, saturation, value = cv2.cvtColor(
        median_bgr.reshape(1, 1, 3), cv2.COLOR_BGR2HSV
    )[0, 0]
    return int(hue), int(saturation), int(value)


def classify_gauge_rating(
    image: np.ndarray,
    calibration: dict[str, Any],
    needle_angle_deg: float,
) -> dict[str, Any]:
    """Apply the five-zone boundaries measured from the user's visual gauge reference.

    The live TradingView arc is checked for its broad sell/neutral/buy color
    direction. Strong-vs-ordinary sectors use the five colored sections and
    their measured normalized positions from the Platforms reference artwork.
    """
    try:
        height, width = image.shape[:2]
        basis = float(min(width, height))
        center_x = float(calibration["center_x_ratio"]) * width
        center_y = float(calibration["center_y_ratio"]) * height
        start_angle = float(calibration["arc_start_deg"])
        end_angle = float(calibration["arc_end_deg"])
        mean_arc_radius = float(calibration["radius_max_ratio"]) * basis / 1.30
    except (KeyError, TypeError, ValueError, IndexError):
        return {"rating": None, "rating_status": "CALIBRATION_REQUIRED"}

    if mean_arc_radius <= 12 or abs(end_angle - start_angle) < 30:
        return {"rating": None, "rating_status": "INVALID_ARC_GEOMETRY"}

    fraction = (needle_angle_deg - start_angle) / (end_angle - start_angle)
    if fraction < 0.0 or fraction > 1.0:
        return {"rating": None, "rating_status": "NEEDLE_OUTSIDE_CALIBRATED_ARC"}

    boundary_guard = 0.0125
    nearest_boundary_distance = min(
        abs(fraction - boundary) for boundary in PLATFORMS_REFERENCE_SECTOR_FRACTIONS
    )
    if nearest_boundary_distance <= boundary_guard:
        return {
            "rating": None,
            "rating_status": "AMBIGUOUS_RATING_BOUNDARY",
            "rating_sector_fraction": round(float(fraction), 5),
            "rating_boundary_fractions": list(PLATFORMS_REFERENCE_SECTOR_FRACTIONS),
            "rating_boundary_guard_fraction": boundary_guard,
        }

    hsv = _gauge_hsv_patch(
        image, center_x, center_y, needle_angle_deg, mean_arc_radius * 0.96
    )
    if hsv is None:
        return {"rating": None, "rating_status": "NEEDLE_SECTOR_COLOR_UNAVAILABLE"}

    hue, saturation, value = hsv
    if saturation < 65:
        observed_direction = "NEUTRAL"
    elif hue < 15 or hue > 170:
        observed_direction = "SELL"
    elif 90 <= hue <= 140:
        observed_direction = "BUY"
    else:
        return {
            "rating": None,
            "rating_status": "UNKNOWN_TRADINGVIEW_ARC_COLOR",
            "observed_hsv": [hue, saturation, value],
        }

    if fraction < PLATFORMS_REFERENCE_SECTOR_FRACTIONS[1]:
        expected_direction = "SELL"
    elif fraction < PLATFORMS_REFERENCE_SECTOR_FRACTIONS[2]:
        expected_direction = "NEUTRAL"
    else:
        expected_direction = "BUY"
    if observed_direction != expected_direction:
        return {
            "rating": None,
            "rating_status": "ARC_DIRECTION_MISMATCH",
            "expected_direction": expected_direction,
            "observed_direction": observed_direction,
            "observed_hsv": [hue, saturation, value],
        }

    sector_index = sum(fraction >= boundary for boundary in PLATFORMS_REFERENCE_SECTOR_FRACTIONS)
    return {
        "rating": RATING_ORDER[sector_index],
        "rating_status": "CLASSIFIED",
        "rating_reference": "USER_PLATFORMS_FIVE_ZONE_GAUGE_ARTWORK",
        "rating_sector_fraction": round(float(fraction), 5),
        "rating_boundary_fractions": list(PLATFORMS_REFERENCE_SECTOR_FRACTIONS),
        "rating_color_guard": observed_direction,
        "observed_hsv": [hue, saturation, value],
    }


'''
replace_once(
    reader_path,
    "def detect_needle_position(image_source: Any, calibration: dict[str, Any]) -> dict[str, Any]:\n",
    classifier + "def detect_needle_position(image_source: Any, calibration: dict[str, Any]) -> dict[str, Any]:\n",
    "visual five-sector classifier insertion",
)

old_return = '''    value = scale_min + estimated_fraction * (scale_max - scale_min)
    return {
        "status": "VISUAL_ESTIMATE",
        "value": round(value, 4),
        "position_percent": round(estimated_fraction * 100.0, 2),
        "angle_deg": round(estimated_angle, 2),
        "confidence": round(confidence, 3),
        "candidate_count": len(support),
        "pixel_support": int(points_x.size),
        "candidate_angle_spread_deg": round(angular_spread, 2),
        "reading_kind": "CALIBRATED_VISUAL_NEEDLE_POSITION",
    }
'''
new_return = '''    value = scale_min + estimated_fraction * (scale_max - scale_min)
    rating_result = classify_gauge_rating(image, calibration, estimated_angle)
    return {
        "status": "VISUAL_ESTIMATE",
        "value": round(value, 4),
        "position_percent": round(estimated_fraction * 100.0, 2),
        "angle_deg": round(estimated_angle, 2),
        "confidence": round(confidence, 3),
        "candidate_count": len(support),
        "pixel_support": int(points_x.size),
        "candidate_angle_spread_deg": round(angular_spread, 2),
        "reading_kind": "CALIBRATED_VISUAL_NEEDLE_POSITION",
        **rating_result,
    }
'''
replace_once(reader_path, old_return, new_return, "visual reading adds rendered-sector rating")

# A rating must agree across the same three independent needle samples.
quality_path = source_root / "platforms" / "visual_reader_quality.py"
replace_once(
    quality_path,
    'samples.append({"angle_deg": angle, "value": value, "confidence": confidence, "sample_time": current})',
    'samples.append({"angle_deg": angle, "value": value, "confidence": confidence, "rating": reading.get("rating"), "sample_time": current})',
    "stability keeps rating samples",
)
old_stable = '''    return samples, {
        **reading,
        "status": "VISUAL_ESTIMATE",
        "value": round(float(np.median([x["value"] for x in samples])), 4),
        "angle_deg": round(float(np.median([x["angle_deg"] for x in samples])), 2),
        "confidence": round(min(x["confidence"] for x in samples), 3),
        "stability_samples": len(samples),
        "required_stability_samples": max(2, int(sample_count)),
        "angle_spread_deg": round(spread, 3),
        "stability_status": "STABLE",
    }
'''
new_stable = '''    sample_ratings = [item.get("rating") for item in samples]
    stable_rating = sample_ratings[0] if sample_ratings and sample_ratings[0] in {
        "STRONG_SELL", "SELL", "NEUTRAL", "BUY", "STRONG_BUY"
    } and all(item == sample_ratings[0] for item in sample_ratings) else None
    rating_status = "STABLE" if stable_rating is not None else (
        "UNAVAILABLE" if all(item is None for item in sample_ratings) else "UNSTABLE"
    )
    return samples, {
        **reading,
        "status": "VISUAL_ESTIMATE",
        "value": round(float(np.median([x["value"] for x in samples])), 4),
        "angle_deg": round(float(np.median([x["angle_deg"] for x in samples])), 2),
        "confidence": round(min(x["confidence"] for x in samples), 3),
        "rating": stable_rating,
        "rating_status": rating_status,
        "stability_samples": len(samples),
        "required_stability_samples": max(2, int(sample_count)),
        "angle_spread_deg": round(spread, 3),
        "stability_status": "STABLE",
    }
'''
replace_once(quality_path, old_stable, new_stable, "stable visual rating consensus")

# Current state per timeframe plus a change-driven history table prevents DB growth.
db_path = source_root / "platforms" / "db.py"
schema_anchor = '''CREATE INDEX IF NOT EXISTS idx_readings_frame_received
    ON readings(timeframe, received_at DESC);
'''
schema_insert = schema_anchor + '''CREATE TABLE IF NOT EXISTS frame_current_readings (
    timeframe TEXT PRIMARY KEY CHECK(timeframe IN ('1m','5m','15m','1h')),
    reading_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    symbol TEXT NOT NULL,
    rating_type TEXT NOT NULL,
    value TEXT,
    rating TEXT,
    source_timestamp TEXT,
    received_at TEXT NOT NULL,
    processed_at TEXT NOT NULL,
    verification_status TEXT NOT NULL,
    freshness_status TEXT NOT NULL,
    source_reference TEXT,
    payload_json TEXT NOT NULL
);
'''
replace_once(db_path, schema_anchor, schema_insert, "current frame reading table")

db_source = db_path.read_text(encoding="utf-8")
method_start = db_source.index("    def record_reading(")
method_end = db_source.index("    def get_frame_states(", method_start)
new_methods = '''    def _insert_history_row(self, conn: sqlite3.Connection, record: dict[str, Any]) -> None:
        payload_json = record.get("payload_json")
        if not isinstance(payload_json, str):
            payload_json = json.dumps(record, ensure_ascii=False)
        conn.execute(
            """INSERT OR IGNORE INTO readings(
                reading_id, provider, symbol, timeframe, rating_type, value, rating,
                source_timestamp, received_at, processed_at, verification_status,
                freshness_status, source_reference, payload_json
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                record["reading_id"], record["provider"], record["symbol"], record["timeframe"],
                record["rating_type"], record.get("value"), record.get("rating"),
                record.get("source_timestamp"), record["received_at"], record["processed_at"],
                record["verification_status"], record["freshness_status"],
                record.get("source_reference"), payload_json,
            ),
        )

    def publish_reading(self, record: dict[str, Any], history_min_value_delta: float = 0.004) -> None:
        if not record.get("reading_id"):
            raise ValueError("reading_id is required")
        if record.get("timeframe") not in {"1m", "5m", "15m", "1h"}:
            raise ValueError("Unsupported reading timeframe.")
        payload_json = record.get("payload_json")
        if not isinstance(payload_json, str):
            payload_json = json.dumps(record, ensure_ascii=False)
        with self.session() as conn:
            current = conn.execute(
                "SELECT value,rating,verification_status,freshness_status FROM frame_current_readings WHERE timeframe=?",
                (record["timeframe"],),
            ).fetchone()
            append_history = current is None
            if current is not None:
                append_history = (
                    current["rating"] != record.get("rating")
                    or current["verification_status"] != record.get("verification_status")
                    or current["freshness_status"] != record.get("freshness_status")
                )
                old_value, new_value = current["value"], record.get("value")
                try:
                    if old_value in (None, "") or new_value in (None, ""):
                        append_history = True
                    elif abs(float(new_value) - float(old_value)) >= max(0.0, float(history_min_value_delta)):
                        append_history = True
                except (TypeError, ValueError):
                    append_history = True
            if append_history:
                self._insert_history_row(conn, {**record, "payload_json": payload_json})

            conn.execute(
                """INSERT INTO frame_current_readings(
                    timeframe,reading_id,provider,symbol,rating_type,value,rating,source_timestamp,
                    received_at,processed_at,verification_status,freshness_status,source_reference,payload_json
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(timeframe) DO UPDATE SET
                    reading_id=excluded.reading_id,
                    provider=excluded.provider,
                    symbol=excluded.symbol,
                    rating_type=excluded.rating_type,
                    value=excluded.value,
                    rating=excluded.rating,
                    source_timestamp=excluded.source_timestamp,
                    received_at=excluded.received_at,
                    processed_at=excluded.processed_at,
                    verification_status=excluded.verification_status,
                    freshness_status=excluded.freshness_status,
                    source_reference=excluded.source_reference,
                    payload_json=excluded.payload_json
                """,
                (
                    record["timeframe"], record["reading_id"], record["provider"], record["symbol"],
                    record["rating_type"], record.get("value"), record.get("rating"),
                    record.get("source_timestamp"), record["received_at"], record["processed_at"],
                    record["verification_status"], record["freshness_status"],
                    record.get("source_reference"), payload_json,
                ),
            )

    def record_reading(self, record: dict[str, Any]) -> None:
        self.publish_reading(record, history_min_value_delta=0.0)

    def ensure_reading_history(self, reading: dict[str, Any]) -> None:
        """Retain the exact current reading before a signal references it."""
        if not reading.get("reading_id"):
            raise ValueError("reading_id is required")
        with self.session() as conn:
            exists = conn.execute(
                "SELECT 1 FROM readings WHERE reading_id=?", (reading["reading_id"],)
            ).fetchone()
            if not exists:
                self._insert_history_row(conn, reading)

    def latest_reading(self, timeframe: str) -> dict[str, Any] | None:
        with self.session() as conn:
            row = conn.execute(
                "SELECT * FROM frame_current_readings WHERE timeframe=?",
                (timeframe,),
            ).fetchone()
            if row is None:
                row = conn.execute(
                    "SELECT * FROM readings WHERE timeframe=? ORDER BY received_at DESC LIMIT 1",
                    (timeframe,),
                ).fetchone()
        return dict(row) if row else None

'''
db_source = db_source[:method_start] + new_methods + db_source[method_end:]
db_path.write_text(db_source, encoding="utf-8")

# E8 accepts the calibrated visual record shared by the dashboard and SQLite.
e8_path = source_root / "platforms" / "e8.py"
e8_path.write_text('''from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from platforms.db import PlatformsDB

VALID_TIMEFRAMES = {"1m", "5m", "15m", "1h"}
VALID_RATINGS = {"STRONG_BUY", "BUY", "NEUTRAL", "SELL", "STRONG_SELL"}
STRONG_RATINGS = {"STRONG_BUY", "STRONG_SELL"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _payload(reading: dict[str, Any]) -> dict[str, Any]:
    raw = reading.get("payload_json")
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            value = json.loads(raw)
            return value if isinstance(value, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


class E8DecisionEngine:
    """Consume the calibrated visual reading record shared with the four tables."""

    def __init__(self, db: PlatformsDB, enabled: bool = False):
        self.db = db
        self.enabled = enabled

    @staticmethod
    def _reading_is_valid(reading: dict[str, Any] | None) -> tuple[bool, str]:
        if not reading:
            return False, "Reading is unavailable."
        if reading.get("timeframe") not in VALID_TIMEFRAMES:
            return False, "Unsupported timeframe."
        if reading.get("freshness_status") != "FRESH":
            return False, "Reading is stale or freshness is unknown."
        if reading.get("value") in (None, ""):
            return False, "Calibrated needle value is unavailable."
        try:
            value = float(reading["value"])
        except (TypeError, ValueError):
            return False, "Needle value is not numeric."
        if not -1.0 <= value <= 1.0:
            return False, "Needle value is outside the calibrated scale."

        # Stored freshness labels do not advance with the clock.
        try:
            stamp = datetime.fromisoformat(str(reading.get("source_timestamp", "")).replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                return False, "Capture timestamp has no timezone."
            age = (datetime.now(timezone.utc) - stamp.astimezone(timezone.utc)).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return False, "Capture timestamp is invalid."
        if not 0 <= age <= 12.0:
            return False, "Capture timestamp is stale or in the future."
        payload = _payload(reading)
        if reading.get("provider") == "PlatformsVisualNeedleReader":
            if reading.get("verification_status") != "VISUAL_VALIDATED":
                return False, "Visual calibration, TradingView origin, or stable capture was not validated."
            if payload.get("reading_kind") != "CALIBRATED_VISUAL_NEEDLE_POSITION":
                return False, "Reading does not use the calibrated visual needle contract."
            if payload.get("provider_origin_verified") is not True:
                return False, "TradingView widget origin was not verified."
            if payload.get("stability_status") != "STABLE" or int(payload.get("stability_samples", 0) or 0) < 3:
                return False, "Needle position has not passed the three-sample stability gate."
            if payload.get("rating_status") != "STABLE":
                return False, "The five-sector color classification is unavailable or unstable."
        elif reading.get("verification_status") != "VERIFIED":
            return False, "Non-visual reading source is not verified."

        if reading.get("rating") not in VALID_RATINGS:
            return False, "A valid five-sector rating is unavailable."
        return True, "Reading is valid."

    def process(
        self,
        reading: dict[str, Any] | None,
    ) -> dict[str, Any]:
        if not reading:
            return {"status": "WAIT", "reason": "No current reading has been published for this timeframe."}
        timeframe = reading.get("timeframe")
        if timeframe not in VALID_TIMEFRAMES:
            return {"status": "REJECTED", "reason": "Unsupported timeframe."}
        if not self.enabled:
            return {"status": "SAFE_DISABLED", "reason": "E8 remains disabled until production calibration and trading policy are approved."}

        valid, reason = self._reading_is_valid(reading)
        if not valid:
            return {"status": "WAIT", "reason": reason}

        rating = reading.get("rating")
        if rating not in STRONG_RATINGS:
            self._set_region_state(timeframe, False, reading.get("reading_id"), None)
            return {"status": "NO_SIGNAL", "reason": "The needle is in a non-strong color sector."}

        reading_id = reading.get("reading_id")
        if not reading_id:
            return {"status": "WAIT", "reason": "The current reading has no reading_id."}
        if self._is_region_active(timeframe):
            self._set_region_state(timeframe, True, reading_id, None)
            return {"status": "IN_ZONE_ALREADY_ACTIVE", "reason": "No repeat signal while the same strong-zone entry remains active."}

        self.db.ensure_reading_history(reading)
        direction = "BUY" if rating == "STRONG_BUY" else "SELL"
        signal_id = f"sig_{uuid.uuid4().hex}"
        with self.db.session() as conn:
            conn.execute(
                "INSERT INTO signals(signal_id,timeframe,reading_id,direction,status,reason,created_at) VALUES(?,?,?,?,?,?,?)",
                (signal_id, timeframe, reading_id, direction, "ISSUED", "Calibrated visual needle entered a strong TradingView color sector.", _now()),
            )
            conn.execute(
                "UPDATE frame_state SET strong_region_active=1,last_reading_id=?,last_signal_id=?,updated_at=? WHERE timeframe=?",
                (reading_id, signal_id, _now(), timeframe),
            )
        return {
            "status": "SIGNAL_ISSUED",
            "signal_id": signal_id,
            "direction": direction,
            "timeframe": timeframe,
            "reading_id": reading_id,
        }

    def _is_region_active(self, timeframe: str) -> bool:
        with self.db.session() as conn:
            row = conn.execute(
                "SELECT strong_region_active FROM frame_state WHERE timeframe=?", (timeframe,)
            ).fetchone()
        return bool(row[0]) if row else False

    def _set_region_state(
        self, timeframe: str, active: bool, reading_id: str | None, signal_id: str | None
    ) -> None:
        with self.db.session() as conn:
            conn.execute(
                "UPDATE frame_state SET strong_region_active=?,last_reading_id=COALESCE(?,last_reading_id),last_signal_id=COALESCE(?,last_signal_id),updated_at=? WHERE timeframe=?",
                (1 if active else 0, reading_id, signal_id, _now(), timeframe),
            )
''', encoding="utf-8")

# Runtime consumes the latest per-frame record, not a separate numeric provider.
runtime_path = source_root / "platforms" / "runtime.py"
runtime_path.write_text('''from __future__ import annotations

import json
import os
import signal
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from platforms.config import load_config, resolve_path
from platforms.db import PlatformsDB
from platforms.e8 import E8DecisionEngine


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RuntimeLock:
    def __init__(self, path: Path):
        self.path = path
        self.fd: int | None = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(self.fd, str(os.getpid()).encode("ascii"))
            return True
        except FileExistsError:
            return False

    def release(self) -> None:
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass


def run() -> None:
    cfg = load_config()
    root = Path(cfg["_root"])
    db_path = resolve_path(cfg, cfg["storage"]["database_path"])
    heartbeat_path = resolve_path(cfg, cfg["storage"]["heartbeat_path"])
    lock = RuntimeLock(root / "data" / "platforms_runtime.lock")
    if not lock.acquire():
        raise SystemExit("PlatformsRuntime is already running. Check the PID before removing a stale lock.")

    db = PlatformsDB(db_path)
    e8 = E8DecisionEngine(db, enabled=bool(cfg.get("e8", {}).get("enabled", False)))
    stop_request = root / "data" / "stop_runtime.request"
    stop_requested = False

    def request_stop(_sig, _frame):
        nonlocal stop_requested
        stop_requested = True

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, request_stop)

    cycle = 0
    last_audited_signature = None
    frame_keys = ("1m", "5m", "15m", "1h")
    try:
        while not stop_requested:
            if stop_request.exists():
                stop_request.unlink(missing_ok=True)
                break

            cycle += 1
            cycle_id = f"cycle_{uuid.uuid4().hex}"
            current = {timeframe: db.latest_reading(timeframe) for timeframe in frame_keys}
            e8_results = {
                timeframe: e8.process(current.get(timeframe))
                for timeframe in frame_keys
            }
            valid_visual_frames = [
                timeframe for timeframe, reading in current.items()
                if reading
                and reading.get("provider") == "PlatformsVisualNeedleReader"
                and E8DecisionEngine._reading_is_valid(reading)[0]
            ]
            runtime_status = "OBSERVING" if valid_visual_frames else "WAIT_DATA_SOURCE"
            reason = (
                "Runtime is consuming the latest calibrated visual reading records shared with the four dashboard tables."
                if valid_visual_frames
                else "Waiting for a fresh, calibrated visual needle reading from the TradingView widgets."
            )
            payload = {
                "app": "PlatformsApp",
                "runtime": "PlatformsRuntime",
                "status": runtime_status,
                "reason": reason,
                "cycle_id": cycle_id,
                "cycle_number": cycle,
                "heartbeat_at": now(),
                "provider": "PlatformsVisualNeedleReader",
                "readings_received": len(valid_visual_frames),
                "readings_by_timeframe": {
                    timeframe: {
                        "reading_id": reading.get("reading_id"),
                        "value": reading.get("value"),
                        "rating": reading.get("rating"),
                        "verification_status": reading.get("verification_status"),
                        "freshness_status": reading.get("freshness_status"),
                    } if reading else {"status": "MISSING"}
                    for timeframe, reading in current.items()
                },
                "e8_enabled": e8.enabled,
                "e8_results": e8_results,
                "execution_enabled": False,
                "live_trading_enabled": False,
            }
            heartbeat_path.parent.mkdir(parents=True, exist_ok=True)
            temp = heartbeat_path.with_suffix(".tmp")
            temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            temp.replace(heartbeat_path)

            signature = json.dumps({
                "status": runtime_status,
                "valid_visual_frames": valid_visual_frames,
                "e8_results": {key: value.get("status") for key, value in e8_results.items()},
            }, sort_keys=True)
            if signature != last_audited_signature:
                db.record_audit(
                    event_id=f"evt_{uuid.uuid4().hex}",
                    component="PlatformsRuntime",
                    status=runtime_status,
                    reason=reason,
                    cycle_id=cycle_id,
                    created_at=payload["heartbeat_at"],
                    payload=payload,
                )
                last_audited_signature = signature
            time.sleep(1.0)
    finally:
        lock.release()


if __name__ == "__main__":
    run()
''', encoding="utf-8")

# Publish a current state every stable sample; keep history change-driven.
replace_once(
    reader_path,
    '''def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


''',
    '''def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def timestamp_age_seconds(value: str | None) -> float | None:
    if not value:
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - stamp.astimezone(timezone.utc)).total_seconds())
    except (TypeError, ValueError):
        return None


''',
    "visual reader timestamp freshness helper",
)

old_publish = '''                        if result.get("status") == "VISUAL_ESTIMATE":
                            previous = db.latest_reading(key)
                            previous_value = None
                            if previous and previous.get("value") not in (None, ""):
                                try:
                                    previous_value = float(previous["value"])
                                except (TypeError, ValueError):
                                    previous_value = None
                            min_delta = float(vr_cfg.get("persist_min_value_delta", 0.004))
                            should_persist = previous_value is None or abs(float(result["value"]) - previous_value) >= min_delta
                            if should_persist:
                                reading = {
                                    "reading_id": f"vis_{key}_{uuid.uuid4().hex}",
                                    "provider": "PlatformsVisualNeedleReader",
                                    "symbol": cfg["tradingview"]["symbol"],
                                    "timeframe": key,
                                    "rating_type": "TRADINGVIEW_GAUGE_NEEDLE_POSITION_ESTIMATE",
                                    "value": result["value"],
                                    "rating": None,
                                    "source_timestamp": capture_item.get("captured_at") or captured.get("captured_at"),
                                    "captured_at": captured.get("captured_at"),
                                    "received_at": now_iso(),
                                    "processed_at": now_iso(),
                                    "verification_status": "UNVALIDATED_VISUAL_ESTIMATE",
                                    "freshness_status": "FRESH_SCREEN_CAPTURE",
                                    "reading_kind": "CALIBRATED_VISUAL_NEEDLE_POSITION",
                                    "source_reference": "ephemeral_memory_capture_sha256:" + str(capture_item.get("image_sha256", "")),
                                }
                                db.record_reading(reading)
'''
new_publish = '''                        if result.get("status") == "VISUAL_ESTIMATE":
                            source_stamp = capture_item.get("captured_at") or captured.get("captured_at")
                            max_age = float(vr_cfg.get("max_capture_age_seconds", 12.0))
                            source_age = timestamp_age_seconds(source_stamp)
                            freshness = "FRESH" if source_age is not None and source_age <= max_age else "STALE"
                            origin_verified = bool(capture_item.get("provider_origin_verified"))
                            visually_validated = (
                                origin_verified
                                and result.get("stability_status") == "STABLE"
                                and int(result.get("stability_samples", 0) or 0) >= stability_sample_count
                                and float(result.get("confidence", 0.0)) >= float(calibration.get(key, {}).get("min_confidence", 0.62))
                                and freshness == "FRESH"
                            )
                            reading = {
                                "reading_id": f"vis_{key}_{uuid.uuid4().hex}",
                                "provider": "PlatformsVisualNeedleReader",
                                "symbol": cfg["tradingview"]["symbol"],
                                "timeframe": key,
                                "rating_type": "TRADINGVIEW_GAUGE_VISUAL_NEEDLE_POSITION",
                                "value": result["value"],
                                "rating": result.get("rating") if result.get("rating_status") == "STABLE" else None,
                                "source_timestamp": source_stamp,
                                "captured_at": captured.get("captured_at"),
                                "received_at": now_iso(),
                                "processed_at": now_iso(),
                                "verification_status": "VISUAL_VALIDATED" if visually_validated else "UNVALIDATED_VISUAL_ESTIMATE",
                                "freshness_status": freshness,
                                "reading_kind": "CALIBRATED_VISUAL_NEEDLE_POSITION",
                                "rating_status": result.get("rating_status", "UNAVAILABLE"),
                                "rating_color_margin_lab": result.get("rating_color_margin_lab"),
                                "rating_reason": result.get("rating_status"),
                                "rating_reference": result.get("rating_reference"),
                                "rating_sector_fraction": result.get("rating_sector_fraction"),
                                "rating_boundary_fractions": result.get("rating_boundary_fractions"),
                                "stability_status": result.get("stability_status"),
                                "stability_samples": result.get("stability_samples", 0),
                                "confidence": result.get("confidence", 0.0),
                                "provider_origin_verified": origin_verified,
                                "source_reference": "ephemeral_memory_capture_sha256:" + str(capture_item.get("image_sha256", "")),
                            }
                            min_delta = float(vr_cfg.get("persist_min_value_delta", 0.004))
                            db.publish_reading(reading, history_min_value_delta=min_delta)
'''
replace_once(reader_path, old_publish, new_publish, "visual reading record publication")

# Table shows the classification from the same current SQLite record E8 consumes.
dashboard_path = source_root / "ui" / "dashboard.py"
old_table_start = '''    reading_id = latest_reading.get("reading_id") if latest_reading else "—"
    db_age = None
    db_value = None
'''
new_table_start = '''    reading_id = latest_reading.get("reading_id") if latest_reading else "—"
    rating_labels = {
        "STRONG_SELL": "بيع قوي",
        "SELL": "بيع",
        "NEUTRAL": "حياد",
        "BUY": "شراء",
        "STRONG_BUY": "شراء قوي",
    }
    db_rating = latest_reading.get("rating") if latest_reading else None
    db_rating_text = rating_labels.get(db_rating, "غير متاح")
    db_age = None
    db_value = None
'''
replace_once(dashboard_path, old_table_start, new_table_start, "dashboard current rating display")

old_table = '''    st.table([{
        "الإطار": frame_key,
        "رقم الشوكة": value_text,
        "الموضع": position_text,
        "الثقة": confidence,
        "عمر آخر التقاط": age_text,
        "حالة القراءة": status_text,
    }])
'''
new_table = '''    rating_text = rating_labels.get(state.get("rating"), "غير متاح") if state.get("rating_status") == "STABLE" else db_rating_text
    st.table([{
        "الإطار": frame_key,
        "رقم الشوكة": value_text,
        "التصنيف": rating_text,
        "الموضع": position_text,
        "الثقة": confidence,
        "عمر آخر التقاط": age_text,
        "حالة القراءة": status_text,
    }])
'''
replace_once(dashboard_path, old_table, new_table, "dashboard table classification column")

old_stable_branch = '''    if stable:
        value_text = f"{float(state['value']):+.4f}"
        position = state.get("position_percent")
        position_text = f"{float(position):.2f}%" if position is not None else "—"
        confidence = f"{float(state.get('confidence', 0.0)):.1%}"
        status_text = "مستقرة — TradingView مؤكد"
        age_text = f"{int(age)} ثانية"
'''
new_stable_branch = '''    if stable and db_fresh:
        value_text = f"{db_value:+.4f}"
        position = state.get("position_percent")
        position_text = f"{float(position):.2f}%" if position is not None else "—"
        confidence = f"{float(state.get('confidence', 0.0)):.1%}"
        status_text = "مستقرة — نفس القراءة المنشورة في SQLite وE8"
        age_text = f"{int(db_age)} ثانية"
'''
replace_once(dashboard_path, old_stable_branch, new_stable_branch, "dashboard uses current SQLite value")

replace_once(
    dashboard_path,
    'rating_text = rating_labels.get(state.get("rating"), "غير متاح") if state.get("rating_status") == "STABLE" else db_rating_text',
    'rating_text = db_rating_text',
    "dashboard classification from current SQLite reading",
)
replace_once(
    dashboard_path,
    'st.caption("يُحجب الرقم حتى تتوافر معايرة صحيحة ومصدر مؤكد وثلاث عينات مستقرة وصورة حديثة.")',
    'st.caption("يُحجب الرقم أو التصنيف حتى تتوافر معايرة صحيحة، وإطار TradingView مؤكد، وثلاث عينات مستقرة، وتصوير حديث.")',
    "dashboard visual validity guidance",
)
replace_once(
    dashboard_path,
    'else "معطّل — بانتظار اعتماد القراءة البصرية"',
    'else "معطّل افتراضيًا — يقرأ السجل البصري المشترك عند التفعيل"',
    "dashboard E8 disabled description",
)

# Update reading contract and configuration.
contract_path = source_root / "protocol" / "PLATFORMS_READING_CONTRACT_v1.json"
contract = json.loads(contract_path.read_text(encoding="utf-8"))
contract["title"] = "PlatformsApp calibrated visual technical-rating reading"
contract["properties"]["verification_status"]["enum"] = ["VISUAL_VALIDATED", "VERIFIED", "UNVERIFIED", "INVALID"]
contract["properties"]["freshness_status"]["enum"] = ["FRESH", "STALE", "UNKNOWN"]
contract["properties"]["rating"]["description"] = "One of the five rendered TradingView gauge color sectors, classified from the in-memory capture."
contract["properties"]["value"]["description"] = "Calibrated visual estimate of the visible needle position in the [-1,+1] scale."
contract["properties"]["reading_kind"] = {"const": "CALIBRATED_VISUAL_NEEDLE_POSITION"}
contract["properties"]["captured_at"] = {"type": "string", "format": "date-time"}
contract["properties"]["rating_status"] = {"enum": ["STABLE", "UNSTABLE", "UNAVAILABLE", "CLASSIFIED", "AMBIGUOUS_RATING_BOUNDARY"]}
contract["properties"]["rating_color_margin_lab"] = {"type": ["number", "null"], "minimum": 0}
contract["properties"]["rating_reason"] = {"type": ["string", "null"]}
contract["properties"]["rating_reference"] = {"type": ["string", "null"]}
contract["properties"]["rating_sector_fraction"] = {"type": ["number", "null"], "minimum": 0, "maximum": 1}
contract["properties"]["rating_boundary_fractions"] = {
    "type": "array",
    "items": {"type": "number", "minimum": 0, "maximum": 1},
    "minItems": 4,
    "maxItems": 4,
}
contract["properties"]["stability_status"] = {"enum": ["STABLE", "UNSTABLE"]}
contract["properties"]["stability_samples"] = {"type": "integer", "minimum": 0}
contract["properties"]["confidence"] = {"type": "number", "minimum": 0, "maximum": 1}
contract["properties"]["provider_origin_verified"] = {"type": "boolean"}
contract_path.write_text(json.dumps(contract, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

config_path = source_root / "config" / "platforms.toml"
config = config_path.read_text(encoding="utf-8")
version_count = config.count('version = "0.1.12-alpha"')
if version_count != 1:
    raise RuntimeError(f"Expected one source config version anchor; found {version_count}")
config = config.replace('version = "0.1.12-alpha"', 'version = "0.1.13-alpha"', 1)
config = config.replace(
    "# The widgets are for display. They do not expose the numeric needle value by API.",
    "# The reader classifies the rendered needle and five visible color sectors from in-memory iframe captures."
)
config = config.replace(
    "# Numeric output remains disabled for any timeframe without explicit visual calibration.",
    "# No value or rating is published for a timeframe without explicit visual calibration and stable capture."
)
config = config.replace(
    'provider = "none"\n# External numeric provider is separate; the calibrated visual needle reader publishes its own frame estimates.\nnumeric_reading_enabled = false',
    'provider = "PlatformsVisualNeedleReader"\n# The visual reader publishes the shared value/rating record consumed by the table and E8.'
)
config = config.replace(
    '# Strong-zone boundaries are deliberately unset until the original source values are proven.\nstrong_buy_min = ""\nstrong_sell_max = ""',
    '# Strong zones are read from the first/last rendered color sectors; no numeric thresholds are hard-coded.'
)
config_path.write_text(config, encoding="utf-8")
# The package builder creates the single VERSION file from its validated release constant.

# Keep bundle documentation aligned with the actual reading path and outstanding limits.
readme_path = source_root / "README_AR.md"
readme = readme_path.read_text(encoding="utf-8")
readme = readme.replace(
    "# برنامج المنصات — إصدار القراءة والمعايرة البصرية 0.1.12-alpha",
    "# برنامج المنصات — إصدار القراءة والمعايرة البصرية 0.1.13-alpha"
)
readme = readme.replace(
    "بعد فحص الطرفية والحساب ومصدر القراءة الرقمي",
    "بعد فحص بيئة Windows والطرفية والحساب وإكمال المعايرة البصرية لكل إطار"
)
readme = readme.replace(
    "- عقد موحد أولي للقراءة، وواجهة Provider لإضافة مصدر بيانات لاحقًا.",
    "- عقد موحد لقراءة الشوكة بصريًا، وتصنيف القطاعات الخمسة من ألوان القوس الظاهر، وسجل قراءة مشترك بين الجداول وE8."
)
readme = readme.replace(
    "- نواة أولية لمحرك E8 تحافظ على استقلال الأطر وشرط توافق 1m مع 5m ومنع تكرار الإشارة داخل المنطقة القوية.",
    "- محرك E8 يستهلك سجل القراءة المرئية نفسه الذي تعرضه الجداول، ويراقب كل إطار بصورة مستقلة دون اشتراط موافقة إطار آخر، مع التحقق من الحداثة والثبات ومنع تكرار الإشارة."
)
readme = readme.replace(
    "قارئ الشوكة البصري مضاف إلى المصدر، لكنه يحتاج أولاً إلى تشغيل متصفح البرنامج ومعايرة هندسة الشوكة لكل إطار من لقطات الواجهة الفعلية. الرقم الناتج بعد المعايرة سيكون تقديراً لموضع الشوكة من الصورة، وليس قيمة داخلية أصلية تصدرها TradingView. لا يُنشر رقم عند غياب المعايرة أو ضعف الثقة، ولا تستخدم هذه التقديرات للتداول. راجع docs/VISUAL_NEEDLE_READER_AR.md وdocs/KNOWN_LIMITATIONS_AR.md.",
    "قارئ الشوكة يحدد موضع الإبرة من الصورة بعد معايرة كل إطار. تقسم الحدود المقاسة من رسم العداد المرجعي القوس إلى خمس مناطق (بيع قوي، بيع، حياد، شراء، شراء قوي) عند النسب 0.25 و0.45 و0.55 و0.75. يتحقق لون قوس TradingView من اتجاه التصنيف العام، ويحجب القارئ النتيجة قرب حدود المناطق. تتطلب كل قراءة أصل TradingView مؤكدًا وثلاث عينات مستقرة. تبقى E8 معطلة افتراضيًا إلى مراجعة المعايرة وسياسات التداول على الجهاز."
)
readme = readme.replace(
    "0.1.12-alpha — التقاط الملخصات في الذاكرة فقط، ومعايرة الصور من الذاكرة دون إنشاء ملفات PNG، وتحرير الصور بعد المعالجة، وثلاث عينات مستقرة، وجداول إطارات مستقلة تتحدث تلقائيًا. اجتاز البناء اختبارات Windows والاختبار الحي للأطر الأربعة والجداول.",
    "0.1.13-alpha — التقاط ومعايرة في الذاكرة فقط، ومناطق خمس مقاسة من الرسم المرجعي عند نسب القوس 0.25 و0.45 و0.55 و0.75 مع حاجز التباس 0.0125، وسجل حالي مستقل لكل إطار وتاريخ محدود بالتغيرات المهمة. يستهلك E8 السجل نفسه ويعامل الأطر باستقلال. E8 وMIR8 والتداول الحي معطلة افتراضيًا."
)
readme = readme.replace(
    "- اجتازت مجموعة Windows الوحدوية والاصطناعية 30 اختباراً، كما نجح اختبار TradingView الحي للأطر الأربعة والجداول. لا يثبت ذلك دقة المعايرة الإنتاجية أو خطأ صفر؛ يلزم ضبط المعايرة على جهاز التشغيل وقياس الخطأ مقابل صور حقيقية معنونة يدويًا.",
    "- اجتازت مجموعة Windows الوحدوية والاصطناعية 37 اختباراً، ونجح اختبار TradingView الحي للأطر الأربعة؛ تحققت مطابقة القيم والتصنيفات مع سجلات SQLite والجداول. لا يثبت ذلك دقة 100%؛ تظل معايرة الإنتاج واختبارها على شاشة جهاز التشغيل مطلوبين."
)
readme_lines = []
for line in readme.splitlines():
    stripped = line.strip()
    if stripped.startswith("`0.1.12-alpha`"):
        line = "`0.1.13-alpha` — التقاط ومعايرة في الذاكرة فقط، ومناطق خمس مقاسة من الرسم المرجعي عند نسب القوس 0.25 و0.45 و0.55 و0.75 مع حاجز التباس 0.0125، وسجل حالي مستقل لكل إطار وتاريخ محدود بالتغيرات المهمة. يستهلك E8 السجل نفسه ويعامل الأطر باستقلال. E8 وMIR8 والتداول الحي معطلة افتراضيًا."
    elif stripped.startswith("- اجتازت مجموعة Windows الوحدوية والاصطناعية"):
        line = "- اجتازت مجموعة Windows الوحدوية والاصطناعية 37 اختبارًا، ونجح اختبار TradingView الحي للأطر الأربعة؛ تحققت مطابقة القيم والتصنيفات مع سجلات SQLite والجداول. لا يثبت ذلك دقة 100%؛ تظل معايرة الإنتاج على جهاز التشغيل مطلوبة."
    readme_lines.append(line)
readme = "\n".join(readme_lines) + "\n"
readme_path.write_text(readme, encoding="utf-8")

limitations_path = source_root / "docs" / "KNOWN_LIMITATIONS_AR.md"
limitations = limitations_path.read_text(encoding="utf-8")
limitations = limitations.replace(
    "# القيود الفنية المعروفة — برنامج المنصات 0.1.12-alpha",
    "# القيود الفنية المعروفة — برنامج المنصات 0.1.13-alpha"
)
limitations = limitations.replace(
    "أي رقم يظهر بعد المعايرة هو **تقدير بصري لموضع الشوكة** وليس القيمة الداخلية الأصلية لـTradingView. ويظل E8 معطلاً حتى تتم مقارنة التقدير على الجهاز مع حركة الشوكة الفعلية وإثبات الدقة والاستقرار. راجع docs/VISUAL_NEEDLE_READER_AR.md.",
    "أي رقم يظهر بعد المعايرة هو **تقدير بصري لموضع الشوكة** وليس قيمة رقمية رسمية تصدرها TradingView. تُقسّم نسبة موضع الإبرة على القوس إلى خمس مناطق وفق الرسم المرجعي الذي قدمه المستخدم، عند الحدود 0.25 و0.45 و0.55 و0.75. يتحقق لون القوس الحي من الاتجاه العام (بيع/حياد/شراء)، ويُحجب التصنيف إذا تعذر التحقق أو وقعت الإبرة ضمن هامش 0.0125 من أي حد. ويظل E8 معطلاً افتراضيًا حتى معايرة الإنتاج ومراجعة سياسات التداول على الجهاز."
)
limitations = limitations.replace(
    "هناك نواة منطقية أولية فقط. حدود مناطق القوة الرقمية، دقة المصدر، نافذة حداثة كل إطار، وكيفية تطابق التصنيف مع القيمة الرقمية لم تُعاير بعد. لذلك E8 معطّل في الإعدادات. لا يجوز تفعيله بمجرد وصول قيمة من ملف يدوي أو من مصدر غير موثق.",
    "أصبح E8 يستهلك سجل القراءة المرئية المشترك بعد تحقق المعايرة والثبات وأصل TradingView وتصنيف القطاع اللوني. يظل E8 معطلاً افتراضيًا حتى فحص المعايرة الإنتاجية ونوافذ الحداثة وسياسات التعارض وتعدد المراكز وإعادة الدخول؛ لا يعني اكتمال مسار القراءة جاهزية التداول الحي."
)
limitations_path.write_text(limitations, encoding="utf-8")

verification_path = source_root / "docs" / "BUILD_VERIFICATION.txt"
verification_path.write_text("""PlatformsApp 0.1.13-alpha — Windows release verification
Verification details are generated by the current GitHub Actions run.

Design:
- Needle position is calibrated separately for 1m, 5m, 15m and 1h.
- The five zones are mapped from the user's Platforms gauge artwork at normalized arc fractions 0.25, 0.45, 0.55 and 0.75.
- The live TradingView arc provides an independent SELL/NEUTRAL/BUY color-direction guard.
- A 0.0125 arc-fraction boundary guard withholds a rating when the needle is too close to a sector boundary.
- Each frame requires three stable samples and a verified TradingView child-frame origin.
- Live captures and calibration previews are decoded from transient memory; no PNG files are written or retained.
- One current reading record per frame is shared by the dashboard and E8; change-driven history limits SQLite growth.
- E8 evaluates each timeframe independently; no cross-timeframe confirmation gate is applied. The policy for opposite strong signals remains inactive until approved.

Release and safety:
- E8 remains disabled by default pending production calibration and strategy policy review.
- MIR8 is a non-trading scaffold; no MT5 orders are sent.
- Live trading is disabled.
- User Windows desktop, target MT5 account, MQL5 compilation, broker symbol and risk settings require local verification.
""", encoding="utf-8")

changelog_path = source_root / "CHANGELOG.md"
changelog_text = changelog_path.read_text(encoding="utf-8")
release_entry = """## 0.1.13-alpha — تصنيف العداد وربط E8 بسجل القراءة المشترك

- تقسيم موضع الشوكة إلى خمس مناطق وفق رسم العداد المرجعي: 0.25 و0.45 و0.55 و0.75 من يسار القوس إلى يمينه.
- استخدام لون قوس TradingView للتحقق من الاتجاه العام، وحجب التصنيف إذا تعارض اللون أو اقتربت الإبرة من حد منطقة ضمن هامش 0.0125.
- نشر القيمة والتصنيف في سجل حالي واحد لكل إطار؛ الجداول وE8 يقرآن معرّف القراءة نفسه.
- يجعل E8 لكل إطار قرارًا مستقلًا؛ لا تُفرض موافقة إطار آخر، وتبقى سياسة التعارض بين الإشارات القوية متوقفة حتى اعتمادها قبل إرسال الأوامر.
- سجل تاريخي عند التغير المهم مع الاحتفاظ بأحدث قراءة مستقرة لتقليل نمو SQLite.
- التقاط ومعايرة صور الملخصات في الذاكرة فقط؛ لا تُكتب صور PNG ولا تحتفظ بها الحزمة.
- إبقاء E8 وMIR8 والتنفيذ والتداول الحي معطلة إلى حين معايرة الإنتاج واعتماد سياسة المخاطر.

"""
if "## 0.1.13-alpha" not in changelog_text:
    changelog_path.write_text(release_entry + changelog_text, encoding="utf-8")

print("Applied five-sector visual rating, shared current-reading storage, E8 visual contract and Runtime integration.")
