"""Live Windows-only end-to-end test of the four real TradingView widgets.

This starts the actual PlatformsApp Streamlit dashboard, loads it in an isolated
headless Chrome instance exposed over CDP, and waits for four real TradingView
frame origins plus non-empty rendered captures. No TradingView DOM is inspected.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import cv2
import numpy as np
from typing import Any

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from platforms.config import load_config  # noqa: E402
from platforms.visual_reader import DashboardFrameCapture, now_iso  # noqa: E402


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_http(url: str, process: subprocess.Popen, timeout: float = 35.0) -> None:
    deadline = time.monotonic() + timeout
    last_error = "not attempted"
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Streamlit exited early with code {process.returncode}")
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except Exception as exc:
            last_error = repr(exc)
        time.sleep(0.35)
    raise TimeoutError(f"Streamlit did not return HTTP 200: {last_error}")


def wait_cdp(endpoint: str, process: subprocess.Popen, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    last_error = "not attempted"
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Chromium exited early with code {process.returncode}")
        try:
            with urllib.request.urlopen(endpoint + "/json/version", timeout=1):
                return
        except Exception as exc:
            last_error = repr(exc)
        time.sleep(0.2)
    raise TimeoutError(f"Chromium CDP endpoint did not start: {last_error}")


def main() -> int:
    cfg = load_config()
    port = int(cfg["app"].get("ui_port", 8765))
    ui_url = f"http://127.0.0.1:{port}"
    cdp_port = free_port()
    endpoint = f"http://127.0.0.1:{cdp_port}"
    frame_keys = [item["key"] for item in cfg["timeframes"]]
    output_dir = ROOT / "data" / "live_capture"
    output_dir.mkdir(parents=True, exist_ok=True)
    for key in frame_keys:
        (output_dir / f"{key}_latest.png").unlink(missing_ok=True)

    ui_log = (output_dir / "streamlit.log").open("w", encoding="utf-8", errors="replace")
    chrome_log = (output_dir / "chromium.log").open("w", encoding="utf-8", errors="replace")
    ui_env = os.environ.copy()
    ui_env["STREAMLIT_BROWSER_GATHER_USAGE_STATS"] = "false"
    ui_env["PYTHONPATH"] = str(ROOT) + os.pathsep + ui_env.get("PYTHONPATH", "")

    ui_process: subprocess.Popen | None = None
    chrome_process: subprocess.Popen | None = None
    capture: DashboardFrameCapture | None = None
    profile_dir: Path | None = None
    result: dict[str, Any] = {
        "test": "live_tradingview_windows_capture",
        "started_at": now_iso(),
        "dashboard_url": ui_url,
        "frames_expected": frame_keys,
        "status": "STARTING",
    }
    try:
        ui_process = subprocess.Popen(
            [sys.executable, "-m", "streamlit", "run", "ui/dashboard.py",
             "--server.address", "127.0.0.1", "--server.port", str(port),
             "--server.headless", "true", "--browser.gatherUsageStats", "false"],
            cwd=str(ROOT), env=ui_env, stdout=ui_log, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        wait_http(ui_url, ui_process)

        with sync_playwright() as playwright:
            chromium_exe = Path(playwright.chromium.executable_path)
        profile_dir = Path(tempfile.mkdtemp(prefix="platforms-live-chrome-profile-"))
        chrome_args = [
            str(chromium_exe), "--headless=new", "--disable-gpu", "--disable-extensions",
            "--disable-background-timer-throttling", "--disable-renderer-backgrounding",
            "--disable-backgrounding-occluded-windows", "--remote-allow-origins=*",
            "--remote-debugging-address=127.0.0.1",
            f"--remote-debugging-port={cdp_port}", f"--user-data-dir={profile_dir}",
            "--no-first-run", "--no-default-browser-check", ui_url,
        ]
        # Test-only switch for the ephemeral GitHub-hosted Windows runner.
        # It does not alter the normal desktop Chrome/Edge launcher.
        if os.name == "nt":
            chrome_args.insert(1, "--no-sandbox")
        chrome_process = subprocess.Popen(
            chrome_args, stdout=chrome_log, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        wait_cdp(endpoint, chrome_process)

        capture = DashboardFrameCapture(endpoint, ui_url, frame_keys, require_tradingview_origin=True)
        capture.connect()
        pages = [page for context in capture.browser.contexts for page in context.pages]
        if not pages:
            raise RuntimeError("CDP browser exposed no dashboard tab")
        page = next((p for p in pages if p.url.startswith(ui_url)), pages[0])
        if not page.url.startswith(ui_url):
            page.goto(ui_url, wait_until="domcontentloaded", timeout=30000)

        deadline = time.monotonic() + 180.0
        last_capture: dict[str, Any] = {}
        while time.monotonic() < deadline:
            if ui_process.poll() is not None:
                raise RuntimeError(f"Streamlit exited during capture: {ui_process.returncode}")
            if chrome_process.poll() is not None:
                raise RuntimeError(f"Chromium exited during capture: {chrome_process.returncode}")
            last_capture = capture.capture(output_dir)
            result["last_capture"] = last_capture
            result["last_poll_at"] = now_iso()
            if last_capture.get("status") == "CAPTURED_ALL":
                break
            time.sleep(2.5)
        else:
            raise TimeoutError("Timed out waiting for all four real TradingView iframes to load and render.")

        frames = last_capture.get("frames", {})
        for key in frame_keys:
            frame = frames.get(key, {})
            if frame.get("status") != "CAPTURED":
                raise AssertionError(f"Frame {key} was not captured: {frame}")
            if not frame.get("provider_origin_verified"):
                raise AssertionError(f"Frame {key} did not resolve to a TradingView origin.")
            if int(frame.get("image_bytes", 0)) < 1000:
                raise AssertionError(f"Frame {key} screenshot is unexpectedly small: {frame}")
        # Verify the needle/gauge region is no longer in its initial animation state.
        # Keep a short series of real screenshots so we can inspect stability rather
        # than treating the first non-empty iframe render as a settled reading.
        settling: dict[str, list[dict[str, Any]]] = {key: [] for key in frame_keys}
        previous_gray: dict[str, Any] = {}
        stable_cycles = 0
        for sample_index in range(8):
            if sample_index == 0:
                time.sleep(8.0)  # let TradingView finish its initial gauge animation
            else:
                time.sleep(2.0)
            sample = capture.capture(output_dir)
            if sample.get("status") != "CAPTURED_ALL":
                raise RuntimeError(f"TradingView widget became incomplete during settling check: {sample}")
            all_stable = True
            for key in frame_keys:
                source = output_dir / f"{key}_latest.png"
                sample_path = output_dir / f"{key}_settle_{sample_index + 1:02d}.png"
                shutil.copy2(source, sample_path)
                image = cv2.imread(str(source), cv2.IMREAD_GRAYSCALE)
                if image is None:
                    raise RuntimeError(f"Cannot reopen settling sample for {key}.")
                height, width = image.shape[:2]
                # Compare only the dial body (arc + pointer), not changing labels,
                # TradingView branding, or page controls.
                roi = image[int(height * 0.20):int(height * 0.68),
                            int(width * 0.12):int(width * 0.88)]
                change_ratio = None
                if key in previous_gray:
                    diff = cv2.absdiff(previous_gray[key], roi)
                    changed = cv2.threshold(diff, 20, 255, cv2.THRESH_BINARY)[1]
                    change_ratio = float(np.count_nonzero(changed)) / float(changed.size)
                previous_gray[key] = roi.copy()
                settling[key].append({
                    "sample": sample_index + 1,
                    "sha256": sample["frames"][key].get("image_sha256"),
                    "dial_roi_change_ratio": change_ratio,
                    "image": sample_path.name,
                })
                if change_ratio is None or change_ratio > 0.003:
                    all_stable = False
            stable_cycles = stable_cycles + 1 if all_stable else 0
            if stable_cycles >= 2:
                break
        if stable_cycles < 2:
            result["settling_samples"] = settling
            raise TimeoutError("TradingView dial regions did not remain stable across two consecutive samples.")
        result["settling_samples"] = settling
        result["settling_validation"] = {
            "status": "DIAL_REGIONS_STABLE",
            "required_consecutive_stable_cycles": 2,
            "max_changed_pixel_ratio": 0.003,
        }
        result["status"] = "LIVE_TRADINGVIEW_CAPTURE_PASSED"
        result["frames"] = frames
        result["finished_at"] = now_iso()
        (output_dir / "live_tradingview_result.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        result["status"] = "LIVE_TRADINGVIEW_CAPTURE_FAILED"
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["finished_at"] = now_iso()
        result["streamlit_log_tail"] = _tail(output_dir / "streamlit.log")
        result["chromium_log_tail"] = _tail(output_dir / "chromium.log")
        (output_dir / "live_tradingview_result.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1
    finally:
        if capture is not None:
            capture.close()
        for process in (chrome_process, ui_process):
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
        ui_log.close()
        chrome_log.close()
        if profile_dir is not None:
            shutil.rmtree(profile_dir, ignore_errors=True)


def _tail(path: Path, limit: int = 6000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[-limit:]
    except OSError:
        return ""


if __name__ == "__main__":
    raise SystemExit(main())
