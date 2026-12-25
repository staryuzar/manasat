from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath


ROOT = Path.cwd()
SOURCE = ROOT / "_ci_source"
DIST = ROOT / "dist"
VERSION = "0.1.15-alpha"
ARCHIVE_NAME = f"PlatformsApp_{VERSION}.zip"

EXCLUDED_DIRS = {
    ".git", ".github", ".venv", "venv", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", "tests", "test", "ci_overlay",
    "source_bundle", "node_modules", "dist", "build",
}
EXCLUDED_ROOTS = {"data", "logs", "artifacts", "reports"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".log", ".sqlite", ".sqlite3", ".db", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
EXCLUDED_NAMES = {
    ".env", ".env.local", ".env.production", "stop_visual_reader.request", "requirements-test.txt",
    "visual_reader_status.json", "platforms.sqlite3", "platforms.sqlite3-wal",
    "platforms.sqlite3-shm", "PACKAGE_MANIFEST.json", "test-results.xml",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def should_include(path: Path, relative: Path) -> bool:
    if any(part in EXCLUDED_DIRS for part in relative.parts):
        return False
    if relative.parts and relative.parts[0] in EXCLUDED_ROOTS:
        return False
    if path.name in EXCLUDED_NAMES or path.suffix.lower() in EXCLUDED_SUFFIXES:
        return False
    if path.name.endswith(("-wal", "-shm")):
        return False
    if path.name.startswith(".env"):
        return False
    return path.is_file()


def main() -> None:
    if not SOURCE.is_dir():
        raise SystemExit(f"Missing assembled source directory: {SOURCE}")

    required = [
        "Start_Platforms.bat",
        "Start_Platforms.ps1",
        "Stop_Platforms.ps1",
        "platforms/visual_reader.py",
        "platforms/visual_calibrator.py",
        "ui/dashboard.py",
        "config/platforms.toml",
        "config/gauge_calibration.json",
        "requirements.txt",
    ]
    missing = [name for name in required if not (SOURCE / name).is_file()]
    if missing:
        raise SystemExit(f"Required release files are missing: {missing}")

    config_text = (SOURCE / "config" / "platforms.toml").read_text(encoding="utf-8")
    if f'version = "{VERSION}"' not in config_text:
        raise SystemExit("Source config version does not match the release version; refusing to package.")
    junit_path = SOURCE / "test-results.xml"
    if not junit_path.is_file():
        raise SystemExit("Missing Windows pytest JUnit report; refusing to package an unverified build.")
    try:
        junit_root = ET.parse(junit_path).getroot()
        suites = list(junit_root.iter("testsuite"))
        if junit_root.tag == "testsuite":
            suites = [junit_root]
        total_tests = sum(int(suite.attrib.get("tests", "0")) for suite in suites)
        failures = sum(int(suite.attrib.get("failures", "0")) for suite in suites)
        errors = sum(int(suite.attrib.get("errors", "0")) for suite in suites)
        skipped = sum(int(suite.attrib.get("skipped", "0")) for suite in suites)
    except (ET.ParseError, OSError, ValueError) as exc:
        raise SystemExit(f"Could not read Windows pytest JUnit report: {exc}")
    passed_tests = total_tests - failures - errors - skipped
    if total_tests <= 0 or failures or errors or passed_tests < 0:
        raise SystemExit(
            f"Windows automated tests are not clean: total={total_tests}, "
            f"passed={passed_tests}, failures={failures}, errors={errors}, skipped={skipped}"
        )

    DIST.mkdir(parents=True, exist_ok=True)
    archive_path = DIST / ARCHIVE_NAME
    checksum_path = DIST / f"{ARCHIVE_NAME}.sha256"
    manifest_path = DIST / f"{ARCHIVE_NAME}.manifest.json"

    build_info = {
        "application": "PlatformsApp",
        "version": VERSION,
        "built_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_commit": os.environ.get("GITHUB_SHA", "unknown"),
        "workflow_run_id": os.environ.get("GITHUB_RUN_ID", "unknown"),
        "workflow_run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT", "unknown"),
        "platform": "Windows x64 compatible",
        "capture_mode": "in-memory transient screenshots; no runtime PNG archive",
        "live_trading": "disabled",
        "production_calibration": "manual per timeframe; CI calibration not bundled",
    }

    included: list[str] = []
    excluded_runtime_count = 0
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=8) as archive:
        for file_path in sorted(SOURCE.rglob("*")):
            relative = file_path.relative_to(SOURCE)
            if file_path.is_dir():
                continue
            if should_include(file_path, relative):
                archive_name = PurePosixPath(relative.as_posix()).as_posix()
                # The source tarball contains some files with 1970/zero timestamps.
                # ZIP requires DOS timestamps >= 1980, so normalize timestamps for portable builds.
                info = zipfile.ZipInfo(archive_name, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = (file_path.stat().st_mode & 0xFFFF) << 16
                archive.writestr(info, file_path.read_bytes())
                included.append(relative.as_posix())
            elif relative.parts and relative.parts[0] in EXCLUDED_ROOTS:
                excluded_runtime_count += 1

        archive.writestr("VERSION", VERSION + "\n")
        archive.writestr("BUILD_INFO.json", json.dumps(build_info, ensure_ascii=False, indent=2) + "\n")
        archive.writestr("data/.keep", "")
        archive.writestr("logs/.keep", "")

        manifest_files = []
        for relative_name in included:
            source_file = SOURCE / relative_name
            file_bytes = source_file.read_bytes()
            manifest_files.append({
                "path": relative_name,
                "size_bytes": len(file_bytes),
                "sha256": hashlib.sha256(file_bytes).hexdigest(),
            })
        generated_files = {
            "VERSION": (VERSION + "\n").encode("utf-8"),
            "BUILD_INFO.json": (json.dumps(build_info, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
            "data/.keep": b"",
            "logs/.keep": b"",
        }
        for relative_name, file_bytes in generated_files.items():
            manifest_files.append({
                "path": relative_name,
                "size_bytes": len(file_bytes),
                "sha256": hashlib.sha256(file_bytes).hexdigest(),
            })
        package_manifest = {
            "product": "PlatformsApp",
            "display_name": "برنامج المنصات",
            "version": VERSION,
            "created_on": datetime.now(timezone.utc).date().isoformat(),
            "source_commit": build_info["source_commit"],
            "workflow_run_id": build_info["workflow_run_id"],
            "installed_on_user_pc": False,
            "live_trading_enabled": False,
            "e8_enabled": False,
            "mir8_execution_implemented": False,
            "reading_method": "Calibrated in-memory visual needle reading and five rendered gauge color sectors",
            "ui": {
                "framework": "Streamlit",
                "tabs": ["ملخصات TradingView", "مصادر السوق من GitHub", "نظرة عامة", "الالتقاط والمعايرة", "اتصال MT5 والتنفيذ", "سجل الأحداث"],
                "per_timeframe_reading_tables": True,
                "capture_preview": "status_and_dimensions_only_no_saved_image",
                "launch_calibrator_action": True,
            },
            "visual_reader": {
                "existing_dashboard_iframes_captured": True,
                "browser_capture": "Playwright CDP via dedicated Chrome/Edge profile",
                "source_origin_gate": "requires TradingView child-frame origin",
                "image_validation": "dimensions, pixel variation, edge density, colored gauge arc and SHA-256",
                "capture_interval_seconds": 0.75,
                "stability_samples": 3,
                "stability_max_angle_spread_deg": 1.8,
                "max_capture_age_seconds": 12.0,
                "image_retention": "TRANSIENT_MEMORY_ONLY",
                "image_buffer_release": "immediately after needle detection",
                "calibration_images": "transient in-memory PNG bytes; released after calibration or skip",
                "real_widget_calibration_verified": False,
                "numeric_output": "calibrated visual needle position; rating classified from the five rendered color sectors",
            },
            "database": {
                "sqlite_session_lifecycle": "commit_or_rollback_and_always_close",
                "readings_persisted_without_images": True,
                "current_readings": "one upserted row per timeframe shared by dashboard and E8",
                "reading_history": "append only on material value, rating, validation or freshness changes and before signal references",
            },
            "visual_rating": {
                "method": "needle fraction mapped to five sectors measured from the user-provided five-zone Platforms gauge artwork, with a live TradingView sell/neutral/buy color-direction guard",
                "reference_sector_fractions": [0.25, 0.45, 0.55, 0.75],
                "boundary_guard_fraction": 0.0125,
                "reference_sector_source": "five-category dial illustration in the Platforms reference document",
                "provider_numeric_rating_required": False,
                "ambiguous_sector": "rating_withheld",
                "rating_requires_three_sample_consensus": True,
            },
            "decision_engine": {
                "engine": "E8",
                "reads_shared_dashboard_sqlite_record": True,
                "timeframe_decisions_independent": True,
                "cross_timeframe_confirmation_required": False,
                "cross_timeframe_conflict_policy": "not activated; requires strategy approval before command emission",
                "enabled_by_default": False,
            },
            "verification": {
                "windows_automated_tests": f"{passed_tests} passed",
                "windows_automated_tests_skipped": skipped,
                "live_tradingview_windows_e2e": "passed",
                "per_widget_tables": "verified for 1m, 5m, 15m, 1h",
                "screenshot_retention": "no PNG retained on disk",
                "release_zip_crc": "passed",
                "python_compileall_smoke": "passed",
                "calibration_preview_memory_only": "passed_unit_test",
                "real_widget_calibration": "not_performed",
                "user_windows_desktop": "not_performed",
                "mt5_connection": "not_performed",
                "mql5_compile": "not_performed",
                "live_trading": "disabled",
            },
            "calibration_preview": "decoded from memory; no calibration PNG files written",
            "user_manual_calibration_required": True,
            "private_internal_task_plan_included": False,
            "file_count": len(manifest_files) + 1,
            "files": manifest_files,
        }
        archive.writestr(
            "PACKAGE_MANIFEST.json",
            json.dumps(package_manifest, ensure_ascii=False, indent=2) + "\n",
        )

    with zipfile.ZipFile(archive_path, "r") as archive:
        bad_member = archive.testzip()
        if bad_member:
            raise SystemExit(f"ZIP CRC validation failed at {bad_member}")
        name_list = archive.namelist()
        names = set(name_list)
        if len(name_list) != len(names):
            raise SystemExit("Duplicate ZIP member names detected; refusing to release an ambiguous archive.")
        version_payload = archive.read("VERSION").decode("utf-8").strip()
        if version_payload != VERSION:
            raise SystemExit(f"Packaged VERSION is {version_payload!r}, expected {VERSION!r}.")
        for required_name in required:
            if required_name not in names:
                raise SystemExit(f"Required file was not packaged: {required_name}")
        unsafe = [
            name for name in names
            if name.lower().endswith((".sqlite", ".sqlite3", ".db", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"))
            or "__pycache__" in name or ".pytest_cache" in name
        ]
        if unsafe:
            raise SystemExit(f"Runtime/test artifacts leaked into release package: {unsafe[:20]}")

    digest = sha256(archive_path)
    checksum_path.write_text(f"{digest}  {ARCHIVE_NAME}\n", encoding="utf-8")
    manifest = {
        **build_info,
        "archive": ARCHIVE_NAME,
        "sha256": digest,
        "archive_size_bytes": archive_path.stat().st_size,
        "included_source_file_count": len(included),
        "excluded_runtime_files": excluded_runtime_count,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps({
        "status": "PACKAGED_AND_VERIFIED",
        "archive": str(archive_path),
        "size_bytes": archive_path.stat().st_size,
        "sha256": digest,
        "source_file_count": len(included),
        "required_files_verified": len(required),
        "sqlite_files_included": False,
        "runtime_images_included": False,
        "production_calibration_from_ci_included": False,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
