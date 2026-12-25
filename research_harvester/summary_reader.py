from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import Any
from urllib.parse import urlencode

import requests

from .summary_protocol import validate_snapshot


DEFAULT_SUMMARY_URL = (
    "https://raw.githubusercontent.com/staryuzar/manasat/"
    "market-data-live/latest_summary.json"
)


class SummaryUnavailable(RuntimeError):
    pass


def read_github_summary(
    url: str = DEFAULT_SUMMARY_URL,
    *,
    timeout_seconds: float = 5.0,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """Read only the published summary. Never visits the source websites."""
    http = session or requests.Session()
    params = {"_": str(time.time_ns())}
    response = http.get(
        url,
        params=params,
        headers={
            "Accept": "application/json",
            "Cache-Control": "no-cache, no-store, max-age=0",
            "Pragma": "no-cache",
            "User-Agent": "PlatformsApp-Summary-Reader/1.0",
        },
        timeout=timeout_seconds,
    )
    if response.status_code == 404:
        raise SummaryUnavailable("No live market summary has been published yet")
    response.raise_for_status()
    try:
        snapshot = response.json()
    except ValueError as exc:
        raise SummaryUnavailable("GitHub returned a non-JSON summary") from exc
    try:
        return validate_snapshot(snapshot)
    except (ValueError, TimeoutError) as exc:
        raise SummaryUnavailable(str(exc)) from exc


def main() -> int:
    parser = argparse.ArgumentParser(description="Read the latest PlatformsApp snapshot from GitHub.")
    parser.add_argument("--url", default=os.environ.get("PLATFORMS_SUMMARY_URL", DEFAULT_SUMMARY_URL))
    args = parser.parse_args()
    try:
        snapshot = read_github_summary(args.url)
    except (requests.RequestException, SummaryUnavailable) as exc:
        print(f"SUMMARY_UNAVAILABLE: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(snapshot, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
