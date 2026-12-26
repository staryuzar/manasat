from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .harvest import run_harvest, write_outputs
from .quality import normalize_results
from .summary_protocol import DEFAULT_TTL_SECONDS, build_snapshot, validate_snapshot, write_snapshot_atomic


def _github_headers(token: str) -> dict[str, str]:
    return {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "PlatformsApp-MarketSummaryPublisher/1.0",
    }


def publish_snapshot_to_github(
    summary_path: Path,
    *,
    token: str,
    repository: str,
    branch: str = "market-data-live",
    timeout_seconds: float = 20.0,
    opener: Any = urllib.request.urlopen,
) -> dict[str, Any]:
    """Atomically update the one-file public raw endpoint through GitHub Contents API."""
    if not token or "/" not in repository or not branch:
        raise RuntimeError("Missing GitHub token, repository name or publication branch")
    api_base = "https://api.github.com/repos/" + repository + "/contents/latest_summary.json"
    headers = _github_headers(token)

    get_request = urllib.request.Request(
        api_base + "?" + urllib.parse.urlencode({"ref": branch}),
        headers=headers,
        method="GET",
    )
    try:
        with opener(get_request, timeout=timeout_seconds) as response:
            current_file = json.loads(response.read(256_000).decode("utf-8"))
    except Exception as exc:
        raise RuntimeError(f"Cannot read current GitHub summary file: {type(exc).__name__}") from exc

    current_sha = current_file.get("sha")
    if not isinstance(current_sha, str) or len(current_sha) != 40:
        raise RuntimeError("GitHub current summary file SHA is missing or invalid")

    summary_bytes = summary_path.read_bytes()
    if len(summary_bytes) > 2_000_000:
        raise RuntimeError("Summary file exceeds the GitHub publisher size limit")
    snapshot = json.loads(summary_bytes.decode("utf-8"))
    validate_snapshot(snapshot)

    body = {
        "message": f"publish: refresh PlatformsApp snapshot {snapshot['snapshot_id']}",
        "content": base64.b64encode(summary_bytes).decode("ascii"),
        "branch": branch,
        "sha": current_sha,
    }
    put_request = urllib.request.Request(
        api_base,
        data=json.dumps(body, separators=(",", ":")).encode("utf-8"),
        headers={**headers, "Content-Type": "application/json"},
        method="PUT",
    )
    try:
        with opener(put_request, timeout=timeout_seconds) as response:
            published = json.loads(response.read(512_000).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # Never log request headers or the token. Return only the status code.
        raise RuntimeError(f"GitHub rejected summary publication (HTTP {exc.code})") from exc
    except Exception as exc:
        raise RuntimeError(f"GitHub summary publication failed: {type(exc).__name__}") from exc

    content = published.get("content", {})
    commit = published.get("commit", {})
    return {
        "commit_sha": commit.get("sha"),
        "content_sha": content.get("sha"),
        "snapshot_id": snapshot["snapshot_id"],
        "expires_at_utc": snapshot["expires_at_utc"],
        "summary_bytes": len(summary_bytes),
    }


def run_cycle(
    output_dir: Path,
    *,
    include_paid_api: bool,
    publish: bool,
) -> dict[str, Any]:
    captured = asyncio.run(run_harvest(include_paid_api=include_paid_api))
    normalized = normalize_results(captured)
    write_outputs(normalized, output_dir)

    snapshot = build_snapshot(normalized, ttl_seconds=DEFAULT_TTL_SECONDS)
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
    missing = {"BTC", "XAUUSD"} - eligible_markets
    result: dict[str, Any] = {
        "project": "PlatformsApp",
        "sources_seen": len(normalized),
        "eligible_sources": len(eligible),
        "eligible_markets": sorted(eligible_markets),
        "summary_bytes": summary_path.stat().st_size,
        "snapshot_id": snapshot["snapshot_id"],
        "generated_at_utc": snapshot["generated_at_utc"],
        "expires_at_utc": snapshot["expires_at_utc"],
        "status_counts": snapshot["status_counts"],
    }
    if missing:
        raise RuntimeError(f"QUALITY_GATE_FAILED: no eligible public market source for {sorted(missing)}")
    if publish:
        token = os.environ.get("GITHUB_TOKEN", "")
        repository = os.environ.get("GITHUB_REPOSITORY", "")
        result["publication"] = publish_snapshot_to_github(
            summary_path,
            token=token,
            repository=repository,
            branch=os.environ.get("MARKET_SUMMARY_BRANCH", "market-data-live"),
        )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Capture public PlatformsApp sources, validate and publish five-minute market summaries."
    )
    parser.add_argument("--output-dir", default="output")
    parser.add_argument("--include-paid-api", action="store_true")
    parser.add_argument("--publish-to-github", action="store_true")
    parser.add_argument(
        "--duration-seconds",
        type=int,
        default=0,
        help="Repeat harvest/publish cycles for this many seconds; 0 means one cycle.",
    )
    parser.add_argument("--target-cycle-seconds", type=float, default=25.0)
    args = parser.parse_args()

    if args.duration_seconds < 0 or args.duration_seconds > 270:
        parser.error("--duration-seconds must be between 0 and 270")
    if args.target_cycle_seconds < 1 or args.target_cycle_seconds > 29:
        parser.error("--target-cycle-seconds must be between 1 and 29")

    output_dir = Path(args.output_dir)
    deadline = time.monotonic() + args.duration_seconds if args.duration_seconds else None
    cycle_number = 0
    successful_cycles = 0
    paid_api_requested = args.include_paid_api

    while True:
        cycle_number += 1
        cycle_started = time.monotonic()
        include_paid_this_cycle = paid_api_requested
        paid_api_requested = False  # Never retry a paid dataset request automatically after a failed cycle.
        try:
            result = run_cycle(
                output_dir,
                include_paid_api=include_paid_this_cycle,
                publish=args.publish_to_github,
            )
            successful_cycles += 1
            print(json.dumps({
                "cycle": cycle_number,
                "cycle_seconds": round(time.monotonic() - cycle_started, 2),
                **result,
            }, ensure_ascii=False, indent=2), flush=True)
        except Exception as exc:
            print(
                f"CYCLE_FAILED cycle={cycle_number} error={type(exc).__name__}: {exc}",
                file=sys.stderr,
                flush=True,
            )

        if deadline is None or time.monotonic() >= deadline:
            break
        elapsed = time.monotonic() - cycle_started
        wait_seconds = max(0.0, args.target_cycle_seconds - elapsed)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        if wait_seconds > 0:
            time.sleep(min(wait_seconds, remaining))

    if successful_cycles == 0:
        print("No valid summary cycle completed; nothing was published.", file=sys.stderr)
        return 1

    print(json.dumps({
        "status": "PUBLISHER_WINDOW_COMPLETED",
        "cycles_attempted": cycle_number,
        "successful_cycles": successful_cycles,
        "last_summary_path": str(output_dir / "latest_summary.json"),
        "target_cycle_seconds": args.target_cycle_seconds,
        "duration_seconds": args.duration_seconds,
    }, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
