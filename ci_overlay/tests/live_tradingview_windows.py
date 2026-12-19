from __future__ import annotations

import json, os, re, shutil, socket, subprocess, sys, tempfile, time, traceback, urllib.parse, urllib.request
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from datetime import datetime, timezone
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT)) if str(ROOT) not in sys.path else None
from platforms.config import load_config, resolve_path
from platforms.db import PlatformsDB
from platforms.visual_calibrator import calibration_from_points
from platforms.visual_reader import DashboardFrameCapture, classify_gauge_rating, now_iso


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait_for(url: str, process: subprocess.Popen, timeout: float = 35) -> None:
    until = time.monotonic() + timeout
    last = ""
    while time.monotonic() < until:
        if process.poll() is not None:
            raise RuntimeError(f"Process exited: {process.returncode}; {last}")
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return
        except Exception as e:
            last = repr(e)
        time.sleep(.25)
    raise TimeoutError(f"Service not ready: {url}; {last}")


def read_json(path: Path) -> dict[str, Any]:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def fit_ci_calibration(image_bytes: bytes) -> tuple[dict[str, Any], dict[str, float]]:
    im = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    if im is None:
        raise RuntimeError("Unreadable in-memory capture")
    h, w = im.shape[:2]
    hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
    hue, sat, val = cv2.split(hsv)
    red = ((hue < 12) | (hue > 170)) & (sat > 100) & (val > 80)
    blue = (hue > 90) & (hue < 135) & (sat > 100) & (val > 80)
    yy, xx = np.where((red | blue) & (np.indices((h, w))[0] > h*.20) & (np.indices((h, w))[0] < h*.63))
    if len(xx) < 500:
        raise RuntimeError(f"Too few arc pixels: {len(xx)}")
    # This is an ephemeral CI-only calibration helper, not production logic.
    # Trim colored text/needle pixels that are not part of the circular scale arc.
    x, y = xx.astype(float), yy.astype(float)
    inliers = np.ones(len(x), dtype=bool)
    for _ in range(5):
        fit_x, fit_y = x[inliers], y[inliers]
        co = np.linalg.lstsq(
            np.column_stack((fit_x, fit_y, np.ones_like(fit_x))),
            -(fit_x*fit_x + fit_y*fit_y),
            rcond=None,
        )[0]
        cx, cy = -co[0] / 2, -co[1] / 2
        r2 = (co[0]**2 + co[1]**2) / 4 - co[2]
        if r2 <= 0:
            raise RuntimeError("Invalid scale-arc fit")
        radius = float(np.sqrt(r2))
        radial_error = np.abs(np.hypot(x-cx, y-cy) - radius)
        median_error = float(np.median(radial_error[inliers]))
        refined = radial_error <= median_error + 3.5
        if int(refined.sum()) < 500:
            raise RuntimeError(f"Too few inlier arc pixels after robust fit: {int(refined.sum())}")
        if np.array_equal(refined, inliers):
            break
        inliers = refined

    fit_x, fit_y = x[inliers], y[inliers]
    co = np.linalg.lstsq(
        np.column_stack((fit_x, fit_y, np.ones_like(fit_x))),
        -(fit_x*fit_x + fit_y*fit_y),
        rcond=None,
    )[0]
    cx, cy = -co[0] / 2, -co[1] / 2
    r2 = (co[0]**2 + co[1]**2) / 4 - co[2]
    if r2 <= 0:
        raise RuntimeError("Invalid refined scale-arc fit")
    radius = float(np.sqrt(r2))
    residual = float(np.std(np.hypot(fit_x-cx, fit_y-cy) - radius))
    if not (.35*w <= cx <= .65*w and .40*h <= cy <= .72*h and residual <= 4.5):
        raise RuntimeError(
            f"Implausible per-frame dial fit: center=({cx:.1f},{cy:.1f}), "
            f"residual={residual:.2f}, inliers={len(fit_x)}"
        )
    cal = calibration_from_points(w, h, (cx, cy), (cx-radius, cy), (cx+radius, cy))
    cal["calibration_method"] = "CI_TEST_ONLY_ARC_FIT_NOT_PRODUCTION_CALIBRATION"
    return cal, {"center_x":round(cx,2), "center_y":round(cy,2), "arc_radius":round(radius,2), "residual_std_px":round(residual,3)}


def needle_arc_category(image_bytes: bytes, angle: float, geom: dict[str, float]) -> str:
    im = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    if im is None:
        return "UNKNOWN"
    hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
    r = geom["arc_radius"]*.96
    x = int(round(geom["center_x"]+r*np.cos(np.deg2rad(angle))))
    y = int(round(geom["center_y"]-r*np.sin(np.deg2rad(angle))))
    p = hsv[max(0,y-3):y+4, max(0,x-3):x+4]
    if p.size == 0:
        return "UNKNOWN"
    hh, ss, vv = p[:,:,0].ravel(), p[:,:,1].ravel(), p[:,:,2].ravel()
    if np.count_nonzero((((hh<12)|(hh>170))&(ss>100)&(vv>80))) >= 4:
        return "SELL"
    if np.count_nonzero(((hh>90)&(hh<135)&(ss>100)&(vv>80))) >= 4:
        return "BUY"
    return "NEUTRAL" if float(np.median(ss)) < 65 else "UNKNOWN"


def main() -> int:
    cfg = load_config()
    keys = [f["key"] for f in cfg["timeframes"]]
    frames = {f["key"]: f for f in cfg["timeframes"]}
    port, cdp = int(cfg["app"]["ui_port"]), free_port()
    ui_url, cdp_url = f"http://127.0.0.1:{port}", f"http://127.0.0.1:{cdp}"
    out = ROOT/"data"/"live_capture"
    captures = resolve_path(cfg, cfg["visual_reader"].get("capture_dir", "data/visual_reader/captures"))
    out.mkdir(parents=True, exist_ok=True); captures.mkdir(parents=True, exist_ok=True)
    status_path = resolve_path(cfg, cfg["visual_reader"].get("status_path", "data/visual_reader_status.json"))
    db_path = resolve_path(cfg, cfg["storage"]["database_path"])
    for p in (db_path, Path(str(db_path)+"-wal"), Path(str(db_path)+"-shm"), status_path):
        p.unlink(missing_ok=True)
    for k in keys:
        (out/f"{k}_latest.png").unlink(missing_ok=True)
        (captures/f"{k}_latest.png").unlink(missing_ok=True)
    config_path = ROOT/"config"/"platforms.toml"
    cal_path = ROOT/"config"/"gauge_calibration.json"
    original_cfg = config_path.read_text(encoding="utf-8")
    original_cal = cal_path.read_text(encoding="utf-8") if cal_path.exists() else "{}"
    stop_path = ROOT/"data"/"stop_visual_reader.request"
    processes: list[subprocess.Popen] = []
    capture = None
    profile = None
    log_files = []
    result: dict[str, Any] = {"test":"real_tradingview_to_needle_to_database_and_dashboard", "started_at":now_iso(), "production_calibration_used":False}
    live_images: dict[str, bytes] = {}
    stage = "starting dashboard and Chromium"
    env = os.environ.copy(); env["PYTHONPATH"] = str(ROOT); env["STREAMLIT_BROWSER_GATHER_USAGE_STATS"] = "false"
    try:
        logs = {}
        for name in ("streamlit", "chromium", "reader"):
            f = (out/f"{name}.log").open("w", encoding="utf-8", errors="replace")
            logs[name] = f; log_files.append(f)
        ui = subprocess.Popen([sys.executable,"-m","streamlit","run","ui/dashboard.py","--server.address","127.0.0.1","--server.port",str(port),"--server.headless","true"], cwd=ROOT, env=env, stdout=logs["streamlit"], stderr=subprocess.STDOUT, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)); processes.append(ui)
        stage = "waiting for dashboard HTTP"
        wait_for(ui_url, ui)
        with sync_playwright() as pw:
            exe = Path(pw.chromium.executable_path)
        profile = Path(tempfile.mkdtemp(prefix="platforms-live-ci-"))
        args = [str(exe),"--headless=new","--disable-gpu","--disable-extensions","--disable-background-timer-throttling","--disable-renderer-backgrounding","--remote-allow-origins=*","--remote-debugging-address=127.0.0.1",f"--remote-debugging-port={cdp}",f"--user-data-dir={profile}","--no-first-run",ui_url]
        if os.name == "nt": args.insert(1,"--no-sandbox")
        chrome = subprocess.Popen(args, stdout=logs["chromium"], stderr=subprocess.STDOUT, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)); processes.append(chrome)
        stage = "waiting for Chromium CDP"
        wait_for(cdp_url+"/json/version", chrome, 30)
        capture = DashboardFrameCapture(cdp_url, ui_url, keys, require_tradingview_origin=True); capture.connect()
        pages = [p for c in capture.browser.contexts for p in c.pages]
        page = next((p for p in pages if p.url.startswith(ui_url)), pages[0] if pages else None)
        if page is None: raise RuntimeError("No dashboard browser tab via CDP")
        if not page.url.startswith(ui_url): page.goto(ui_url, wait_until="domcontentloaded", timeout=30000)
        stage = "waiting for four rendered TradingView widgets"
        until = time.monotonic()+180
        shot = {}
        while time.monotonic() < until:
            if ui.poll() is not None or chrome.poll() is not None: raise RuntimeError("Dashboard or Chrome exited")
            shot = capture.capture(out)
            if shot.get("status")=="CAPTURED_ALL": break
            time.sleep(.75)
        else: raise TimeoutError(f"TradingView widgets not all rendered: {shot}")
        stage = "decoding screenshots and deriving test-only calibration"
        calibrations, geometries = {}, {}
        for key in keys:
            item = shot["frames"][key]
            if item.get("provider_origin_verified") is not True: raise AssertionError(f"TradingView origin not verified for {key}")
            urls = [urllib.parse.unquote(u) for u in item.get("provider_frame_urls",[])]
            if not any(f'"interval":"{frames[key]["widget_interval"]}"' in u for u in urls): raise AssertionError(f"Wrong widget interval for {key}: {urls}")
            image_bytes = item.pop("image_bytes", None)
            if not image_bytes: raise AssertionError(f"No in-memory screenshot bytes for {key}")
            live_images[key] = image_bytes
            calibrations[key], geometries[key] = fit_ci_calibration(image_bytes)
        stage = "starting visual reader and reconciling stable values with SQLite"
        cal_path.write_text(json.dumps(calibrations,ensure_ascii=False,indent=2),encoding="utf-8")
        (out/"ci_test_calibration.json").write_text(json.dumps(calibrations,ensure_ascii=False,indent=2),encoding="utf-8")
        new_cfg, n = re.subn(r'(?m)^cdp_endpoint\s*=\s*"[^"]+"$', f'cdp_endpoint = "{cdp_url}"', original_cfg)
        if n != 1: raise RuntimeError("Unable to set temporary CDP endpoint in TOML")
        config_path.write_text(new_cfg,encoding="utf-8")
        stop_path.unlink(missing_ok=True)
        reader = subprocess.Popen([sys.executable,"-m","platforms.visual_reader"],cwd=ROOT,env=env,stdout=logs["reader"],stderr=subprocess.STDOUT,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)); processes.append(reader)
        # Open the required per-widget tables while the three-sample gate is warming up.
        page.get_by_role("tab",name="الملخص التنفيذي").click(timeout=20000)
        db = PlatformsDB(db_path)
        max_reading_age = float(cfg.get("visual_reader", {}).get("max_capture_age_seconds", 12.0))

        def fresh_source_timestamp(stamp: str | None) -> bool:
            if not stamp:
                return False
            try:
                parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    return False
                age = (datetime.now(timezone.utc) - parsed.astimezone(timezone.utc)).total_seconds()
                return -2.0 <= age <= max_reading_age
            except (TypeError, ValueError):
                return False

        def latest_db_visual_reading_is_valid(frame_key: str) -> bool:
            row = db.latest_reading(frame_key)
            if not row or row.get("timeframe") != frame_key:
                return False
            if (
                row.get("provider") != "PlatformsVisualNeedleReader"
                or row.get("verification_status") != "VISUAL_VALIDATED"
                or row.get("freshness_status") != "FRESH"
                or not fresh_source_timestamp(row.get("source_timestamp"))
            ):
                return False
            try:
                stored = json.loads(row.get("payload_json") or "{}")
                value = float(row.get("value"))
                samples = int(stored.get("stability_samples", 0) or 0)
                sector_fraction = float(stored.get("rating_sector_fraction"))
            except (TypeError, ValueError, json.JSONDecodeError):
                return False
            if not (
                stored.get("reading_kind") == "CALIBRATED_VISUAL_NEEDLE_POSITION"
                and stored.get("provider_origin_verified") is True
                and stored.get("stability_status") == "STABLE"
                and samples >= 3
                and stored.get("rating_status") == "STABLE"
                and -1.0 <= value <= 1.0
                and abs(sector_fraction - ((value + 1.0) / 2.0)) <= 0.015
            ):
                return False
            boundaries = [0.25, 0.45, 0.55, 0.75]
            if any(abs(sector_fraction - boundary) <= 0.0125 for boundary in boundaries):
                return False
            expected_rating = (
                "STRONG_SELL" if sector_fraction < 0.25 else
                "SELL" if sector_fraction < 0.45 else
                "NEUTRAL" if sector_fraction < 0.55 else
                "BUY" if sector_fraction < 0.75 else
                "STRONG_BUY"
            )
            return row.get("rating") == expected_rating

        def persisted_reading_for_state(frame_key: str, state: dict[str, Any]) -> dict[str, Any] | None:
            reading_id = state.get("reading_id")
            if not reading_id:
                return None
            with db.session() as conn:
                row = None
                # The authoritative current record is upserted in
                # frame_current_readings; readings is the append-only history
                # and intentionally does not duplicate every current refresh.
                for table_name in ("frame_current_readings", "readings"):
                    cursor = conn.execute(
                        f"SELECT * FROM {table_name} WHERE reading_id=? AND timeframe=? LIMIT 1",
                        (reading_id, frame_key),
                    )
                    raw = cursor.fetchone()
                    if raw is not None:
                        columns = [column[0] for column in cursor.description]
                        row = dict(zip(columns, raw))
                        break
                if row is None:
                    return None
            try:
                stored = json.loads(row.get("payload_json") or "{}")
                value = float(row.get("value"))
                state_value = float(state.get("value"))
                samples = int(stored.get("stability_samples", 0) or 0)
            except (TypeError, ValueError, json.JSONDecodeError):
                return None
            if not (
                row.get("provider") == "PlatformsVisualNeedleReader"
                and row.get("timeframe") == frame_key
                and row.get("verification_status") == "VISUAL_VALIDATED"
                and row.get("freshness_status") == "FRESH"
                and fresh_source_timestamp(row.get("source_timestamp"))
                and abs(value - state_value) <= 0.0002
                and row.get("rating") == state.get("rating")
                and stored.get("reading_kind") == "CALIBRATED_VISUAL_NEEDLE_POSITION"
                and stored.get("provider_origin_verified") is True
                and stored.get("stability_status") == "STABLE"
                and stored.get("rating_status") == "STABLE"
                and samples >= 3
                and -1.0 <= value <= 1.0
            ):
                return None
            return row

        # Each timeframe is an independent visual reader. Do not require all four
        # needles to happen to pass their three-sample stability gate in the same
        # instant; preserve the most recent accepted stable record per frame.
        until = time.monotonic() + 180
        accepted: dict[str, dict[str, Any]] = {}
        accepted_rows: dict[str, dict[str, Any]] = {}
        while time.monotonic() < until:
            if reader.poll() is not None:
                raise RuntimeError(f"Visual reader exited: {reader.returncode}")
            payload = read_json(status_path)
            fs = payload.get("frames", {})
            for key in keys:
                item = fs.get(key, {}) if isinstance(fs, dict) else {}
                state_ready = (
                    item.get("status") == "VISUAL_ESTIMATE"
                    and item.get("value") is not None
                    and item.get("stability_status") == "STABLE"
                    and int(item.get("stability_samples", 0) or 0) >= 3
                    and float(item.get("confidence", 0.0) or 0.0) >= 0.62
                    and item.get("provider_origin_verified") is True
                    and item.get("source_timestamp_fresh") is True
                    and fresh_source_timestamp(item.get("source_timestamp"))
                )
                if not state_ready:
                    continue
                row = persisted_reading_for_state(key, item)
                if row is None:
                    continue
                previous = accepted.get(key)
                previous_stamp = str(previous.get("source_timestamp", "")) if previous else ""
                current_stamp = str(item.get("source_timestamp", ""))
                if current_stamp >= previous_stamp:
                    accepted[key] = dict(item)
                    accepted_rows[key] = row
            if len(accepted) == len(keys):
                break
            time.sleep(0.75)

        missing_frames = [key for key in keys if key not in accepted]
        if missing_frames:
            result["last_status"] = read_json(status_path)
            result["stable_frames_verified"] = sorted(accepted)
            result["stable_frames_missing"] = missing_frames
            raise TimeoutError(
                "Frames did not each produce a stable, fresh, persisted visual reading: "
                + ", ".join(missing_frames)
            )

        readings = {}
        for key in keys:
            item, row = accepted[key], accepted_rows[key]
            stored = json.loads(row.get("payload_json", "{}"))
            if stored.get("reading_kind") != "CALIBRATED_VISUAL_NEEDLE_POSITION":
                raise AssertionError(f"{key} DB semantics not marked visual-only")
            value = float(row["value"])
            sector_fraction = float(item.get("rating_sector_fraction"))
            derived_value = sector_fraction * 2.0 - 1.0
            if abs(value - derived_value) > 0.015:
                raise AssertionError(
                    f"{key}: calibrated value {value:+.4f} does not match needle sector fraction {sector_fraction:.4f}"
                )
            guard = item.get("rating_color_guard")
            if guard == "SELL" and value >= 0:
                raise AssertionError(f"{key}: red/SELL arc guard conflicts with {value:+.4f}")
            if guard == "BUY" and value <= 0:
                raise AssertionError(f"{key}: blue/BUY arc guard conflicts with {value:+.4f}")
            if guard == "NEUTRAL" and abs(value) > 0.25:
                raise AssertionError(f"{key}: neutral arc guard conflicts with {value:+.4f}")

            boundaries = [0.25, 0.45, 0.55, 0.75]
            ambiguous = any(abs(sector_fraction - boundary) <= 0.0125 for boundary in boundaries)
            if ambiguous:
                if item.get("rating_status") != "AMBIGUOUS_RATING_BOUNDARY" or item.get("rating") is not None:
                    raise AssertionError(f"{key}: near-boundary reading was not safely withheld: {item}")
            else:
                expected_rating = (
                    "STRONG_SELL" if sector_fraction < 0.25 else
                    "SELL" if sector_fraction < 0.45 else
                    "NEUTRAL" if sector_fraction < 0.55 else
                    "BUY" if sector_fraction < 0.75 else
                    "STRONG_BUY"
                )
                if item.get("rating") != expected_rating or row.get("rating") != expected_rating:
                    raise AssertionError(
                        f"{key}: five-zone classification mismatch; expected={expected_rating}, "
                        f"status={item.get('rating')}, db={row.get('rating')}"
                    )
            readings[key] = {
                "value": value,
                "position_percent": item.get("position_percent"),
                "confidence": item.get("confidence"),
                "angle_spread_deg": item.get("angle_spread_deg"),
                "stability_samples": item.get("stability_samples"),
                "rating_color_guard": guard,
                "rating": row.get("rating"),
                "rating_status": item.get("rating_status"),
                "rating_sector_fraction": sector_fraction,
                "rating_boundary_fractions": item.get("rating_boundary_fractions"),
                "reading_id": row.get("reading_id"),
                "timeframe": row.get("timeframe"),
                "image_retention": "TRANSIENT_MEMORY_ONLY",
            }
        stage = "verifying per-widget tables and overview values"
        def timestamp_age_seconds(stamp: str | None) -> float | None:
            if not stamp:
                return None
            try:
                parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                return max(0.0, (datetime.now(timezone.utc) - parsed.astimezone(timezone.utc)).total_seconds())
            except (TypeError, ValueError):
                return None

        def latest_display_values() -> dict[str, str | None]:
            # Mirror the dashboard's fail-closed per-frame behavior: display a
            # value only when that frame's own current SQLite row is source-fresh,
            # calibrated, stable and sector-consistent. Stale frames must show
            # unavailable rather than retaining an old numeric value.
            values: dict[str, str | None] = {}
            for frame_key in keys:
                current = db.latest_reading(frame_key)
                if current and latest_db_visual_reading_is_valid(frame_key):
                    values[frame_key] = f'{float(current["value"]):+.4f}'
                else:
                    values[frame_key] = None
            return values

        def wait_until_values_rendered(target_page, description: str, timeout_seconds: float = 10.0) -> dict[str, str | None]:
            deadline = time.monotonic() + timeout_seconds
            last_values: dict[str, str | None] = {}
            last_tables: dict[str, str] = {}
            while time.monotonic() < deadline:
                last_values = latest_display_values()
                last_tables = {
                    key: target_page.locator("table").nth(index).inner_text()
                    for index, key in enumerate(keys)
                }
                complete = True
                for key in keys:
                    table_text = last_tables[key]
                    expected = last_values[key]
                    if expected is not None:
                        if expected not in table_text:
                            complete = False
                            break
                    else:
                        if "غير متاح" not in table_text:
                            complete = False
                            break
                        stale_row = db.latest_reading(key)
                        if stale_row and stale_row.get("value") not in (None, ""):
                            old_text = f'{float(stale_row["value"]):+.4f}'
                            if old_text in table_text:
                                raise AssertionError(
                                    f"{key}: expired/invalid SQLite value is still visible in its dashboard table"
                                )
                if complete:
                    return last_values
                target_page.wait_for_timeout(500)
            raise AssertionError(
                f"{description} did not match per-frame freshness policy; "
                f"expected={last_values}; table excerpts={last_tables}"
            )

        stage = "verifying per-widget tables against the current SQLite values"
        widget_tables=page.locator("table")
        if widget_tables.count() < 4:
            raise AssertionError(f"Expected 4 per-widget reading tables, found {widget_tables.count()}")
        displayed_values = wait_until_values_rendered(page, "Per-widget reading tables")
        stage = "verifying capture and calibration tab matches transient-image storage policy"
        page.get_by_role("tab",name="المعايرة والالتقاط").click(timeout=20000)
        page.wait_for_timeout(500)
        capture_tab_body = page.locator("body").inner_text(timeout=10000)
        if "لا تُحفظ على القرص" not in capture_tab_body:
            raise AssertionError("Capture tab does not explain transient screenshot retention")
        if "فتح مجلد صور الالتقاط" in capture_tab_body or "لا توجد صورة محفوظة" in capture_tab_body:
            raise AssertionError("Capture tab still expects a persistent PNG archive")
        capture_tab_policy_verified = True
        retained_images = list(out.rglob("*.png")) + list(captures.rglob("*.png"))
        if retained_images:
            raise AssertionError(f"Temporary screenshots were retained on disk: {[str(p) for p in retained_images]}")
        live_images.clear()
        result.update({"status":"LIVE_TRADINGVIEW_TO_STABLE_NUMBER_TO_SQLITE_AND_DASHBOARD_PASSED","frames":{k:{name:value for name,value in shot["frames"][k].items() if name != "image_bytes"} for k in keys},"visual_readings":readings,"dashboard_values_rendered":True,"displayed_sqlite_values":displayed_values,"per_widget_tables_verified":True,"overview_values_check":"not part of the per-widget screenshot-reader acceptance test","capture_tab_policy_verified":capture_tab_policy_verified,"image_retention":"TRANSIENT_MEMORY_ONLY; no PNG retained on disk","test_only_calibration":"Color-arc fit for ephemeral CI only; production calibration remains manual per frame.","finished_at":now_iso()})
        print(json.dumps(result,ensure_ascii=False,indent=2)); return 0
    except Exception as exc:
        result.update({"status":"FAILED","stage":stage,"error":f"{type(exc).__name__}: {exc}","traceback":traceback.format_exc(),"finished_at":now_iso()})
        if "shot" in locals():
            result["capture_summary"] = {key:{name:value for name,value in item.items() if name != "image_bytes"} for key,item in shot.get("frames",{}).items()}
        for name in ("streamlit","chromium","reader"):
            try: result[name+"_log_tail"]=(out/f"{name}.log").read_text(encoding="utf-8",errors="replace")[-4000:]
            except OSError: pass
        result["last_status"]=read_json(status_path)
        print(json.dumps(result,ensure_ascii=False,indent=2)); return 1
    finally:
        if 'reader' in locals() and reader.poll() is None:
            stop_path.write_text("stop",encoding="utf-8")
            try: reader.wait(timeout=8)
            except subprocess.TimeoutExpired: reader.terminate()
        if capture is not None: capture.close()
        for p in reversed(processes):
            if p.poll() is None:
                p.terminate()
                try: p.wait(timeout=5)
                except subprocess.TimeoutExpired: p.kill()
        config_path.write_text(original_cfg,encoding="utf-8")
        cal_path.write_text(original_cal,encoding="utf-8")
        stop_path.unlink(missing_ok=True)
        for f in log_files: f.close()
        if profile is not None: shutil.rmtree(profile,ignore_errors=True)
        live_images.clear()
        (out/"live_tradingview_result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
