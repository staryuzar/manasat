from __future__ import annotations

import argparse
import fcntl
import json
import os
import signal
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .quality_runner import run_cycle


STOP = threading.Event()
STATE_LOCK = threading.Lock()
STATE: dict[str, Any] = {
    "project": "PlatformsApp",
    "service": "market_information_engine",
    "status": "starting",
    "started_at_utc": None,
    "heartbeat_at_utc": None,
    "last_attempt_at_utc": None,
    "last_success_at_utc": None,
    "last_snapshot_id": None,
    "last_generated_at_utc": None,
    "last_cycle_seconds": None,
    "successful_cycles": 0,
    "consecutive_failures": 0,
    "last_error_type": None,
}
ACTIVE_CYCLE_STARTED = 0.0


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def compute_delay_seconds(
    interval_seconds: float,
    cycle_seconds: float,
    consecutive_failures: int = 0,
) -> float:
    """Keep successful cycle starts near the target interval; back off on failures."""
    if consecutive_failures > 0:
        exponent = min(consecutive_failures - 1, 3)
        return float(min(120, 15 * (2 ** exponent)))
    return max(0.0, float(interval_seconds) - max(0.0, float(cycle_seconds)))


def _write_health_file(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".next", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, path)
    except Exception:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise


def _snapshot_state() -> dict[str, Any]:
    with STATE_LOCK:
        return dict(STATE)


def _update_state(path: Path, **changes: Any) -> None:
    global ACTIVE_CYCLE_STARTED
    with STATE_LOCK:
        STATE.update(changes)
        if changes.get("status") == "collecting":
            ACTIVE_CYCLE_STARTED = time.monotonic()
        elif "status" in changes:
            ACTIVE_CYCLE_STARTED = 0.0
        STATE["heartbeat_at_utc"] = utc_now()
        payload = dict(STATE)
    _write_health_file(path, payload)


def _log(event: str, **fields: Any) -> None:
    record = {"at_utc": utc_now(), "event": event, **fields}
    print(json.dumps(record, ensure_ascii=False), flush=True)


def _heartbeat_loop(path: Path, max_cycle_seconds: int) -> None:
    while not STOP.wait(10):
        with STATE_LOCK:
            now = time.monotonic()
            active_started = ACTIVE_CYCLE_STARTED
            STATE["heartbeat_at_utc"] = utc_now()
            payload = dict(STATE)

        try:
            _write_health_file(path, payload)
        except OSError as exc:
            _log("HEALTH_FILE_WRITE_FAILED", error_type=type(exc).__name__)

        if active_started and now - active_started > max_cycle_seconds:
            _log(
                "CYCLE_WATCHDOG_TIMEOUT",
                max_cycle_seconds=max_cycle_seconds,
                action="exit_for_container_restart",
            )
            os._exit(2)


def _acquire_single_instance_lock() -> Any:
    lock_path = Path(os.environ.get("MARKET_LOCK_FILE", "/tmp/platformsapp-market-harvester.lock"))
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("w", encoding="utf-8")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        handle.close()
        raise RuntimeError("Another market harvester instance already holds the lock") from exc
    return handle


def health_check(path: Path, max_age_seconds: int = 45) -> int:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        heartbeat = datetime.fromisoformat(payload["heartbeat_at_utc"].replace("Z", "+00:00"))
        age = (datetime.now(timezone.utc) - heartbeat.astimezone(timezone.utc)).total_seconds()
        if age < -5 or age > max_age_seconds:
            return 1
        if payload.get("status") in {"starting", "stopped"}:
            return 1
        return 0
    except (OSError, ValueError, KeyError, TypeError):
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Always-on PlatformsApp market information worker.")
    parser.add_argument("--health-check", action="store_true")
    parser.add_argument("--health-file", default=os.environ.get("MARKET_HEALTH_FILE", "/app/runtime/worker_health.json"))
    args = parser.parse_args()
    health_path = Path(args.health_file)

    if args.health_check:
        return health_check(health_path)

    interval_seconds = float(os.environ.get("MARKET_CYCLE_SECONDS", "30"))
    max_cycle_seconds = int(os.environ.get("MARKET_MAX_CYCLE_SECONDS", "180"))
    output_dir = Path(os.environ.get("MARKET_OUTPUT_DIR", "/app/output"))

    if interval_seconds < 10 or interval_seconds > 300:
        parser.error("MARKET_CYCLE_SECONDS must be between 10 and 300")
    if max_cycle_seconds < 60 or max_cycle_seconds > 600:
        parser.error("MARKET_MAX_CYCLE_SECONDS must be between 60 and 600")
    if not os.environ.get("GITHUB_TOKEN", "").strip():
        parser.error("GITHUB_TOKEN is required on the worker host")
    if os.environ.get("GITHUB_REPOSITORY", "staryuzar/manasat") != "staryuzar/manasat":
        parser.error("GITHUB_REPOSITORY must target staryuzar/manasat")

    lock_handle = _acquire_single_instance_lock()
    signal.signal(signal.SIGTERM, lambda *_: STOP.set())
    signal.signal(signal.SIGINT, lambda *_: STOP.set())

    started = utc_now()
    _update_state(
        health_path,
        status="idle",
        started_at_utc=started,
        heartbeat_at_utc=started,
    )
    heartbeat_thread = threading.Thread(
        target=_heartbeat_loop,
        args=(health_path, max_cycle_seconds),
        daemon=True,
        name="market-worker-heartbeat",
    )
    heartbeat_thread.start()
    _log(
        "WORKER_STARTED",
        interval_seconds=interval_seconds,
        max_cycle_seconds=max_cycle_seconds,
        paid_api="disabled",
        output_dir=str(output_dir),
    )

    successes = 0
    failures = 0
    try:
        while not STOP.is_set():
            attempt_at = utc_now()
            cycle_started = time.monotonic()
            _update_state(health_path, status="collecting", last_attempt_at_utc=attempt_at)
            try:
                result = run_cycle(
                    output_dir,
                    include_paid_api=False,
                    publish=True,
                )
                elapsed = round(time.monotonic() - cycle_started, 2)
                successes += 1
                failures = 0
                publication = result.get("publication") or {}
                _update_state(
                    health_path,
                    status="healthy",
                    successful_cycles=successes,
                    consecutive_failures=0,
                    last_success_at_utc=utc_now(),
                    last_snapshot_id=result.get("snapshot_id"),
                    last_generated_at_utc=result.get("generated_at_utc"),
                    last_cycle_seconds=elapsed,
                    last_error_type=None,
                )
                _log(
                    "CYCLE_PUBLISHED",
                    cycle=successes,
                    cycle_seconds=elapsed,
                    sources_seen=result.get("sources_seen"),
                    eligible_sources=result.get("eligible_sources"),
                    eligible_markets=result.get("eligible_markets"),
                    snapshot_id=result.get("snapshot_id"),
                    publication_commit=publication.get("commit_sha"),
                )
                delay = compute_delay_seconds(interval_seconds, elapsed, 0)
            except Exception as exc:
                failures += 1
                elapsed = round(time.monotonic() - cycle_started, 2)
                _update_state(
                    health_path,
                    status="degraded",
                    consecutive_failures=failures,
                    last_cycle_seconds=elapsed,
                    last_error_type=type(exc).__name__,
                )
                _log(
                    "CYCLE_FAILED",
                    cycle_seconds=elapsed,
                    consecutive_failures=failures,
                    error_type=type(exc).__name__,
                )
                delay = compute_delay_seconds(interval_seconds, elapsed, failures)

            if not STOP.is_set() and delay > 0:
                STOP.wait(delay)
    finally:
        _update_state(health_path, status="stopped", stopped_at_utc=utc_now())
        STOP.set()
        heartbeat_thread.join(timeout=2)
        lock_handle.close()
        _log("WORKER_STOPPED")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
