from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from .harvest import run_harvest, write_outputs
from .quality import normalize_results
from .summary_protocol import build_snapshot, validate_snapshot, write_snapshot_atomic


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Capture public PlatformsApp sources, validate market fields and write a compact 30-second summary."
    )
    parser.add_argument("--output-dir", default="output")
    parser.add_argument("--include-paid-api", action="store_true")
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    try:
        captured = asyncio.run(run_harvest(include_paid_api=args.include_paid_api))
        normalized = normalize_results(captured)
        write_outputs(normalized, output_dir)

        # Replace the initially written full snapshot with a compact, validated,
        # atomically-published consumer file. Detailed evidence remains in the run artifact.
        snapshot = build_snapshot(normalized, ttl_seconds=30)
        summary_path = write_snapshot_atomic(snapshot, output_dir / "latest_summary.json")
        reloaded = json.loads(summary_path.read_text(encoding="utf-8"))
        validate_snapshot(reloaded)

        eligible = [
            source for source in normalized
            if source.get("quality", {}).get("downstream_eligible")
        ]
        eligible_markets = {
            market
            for source in eligible
            for market in ("BTC", "XAUUSD")
            if market in str(source.get("market", "")).upper()
        }
        print(json.dumps({
            "project": "PlatformsApp",
            "sources_seen": len(normalized),
            "eligible_sources": len(eligible),
            "eligible_markets": sorted(eligible_markets),
            "summary_bytes": summary_path.stat().st_size,
            "snapshot_id": snapshot["snapshot_id"],
            "expires_at_utc": snapshot["expires_at_utc"],
            "status_counts": snapshot["status_counts"],
        }, ensure_ascii=False, indent=2))

        missing = {"BTC", "XAUUSD"} - eligible_markets
        if missing:
            print(f"QUALITY_GATE_FAILED: no eligible public market source for {sorted(missing)}", file=sys.stderr)
            return 3
    except Exception as exc:
        print(f"Quality harvest failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
