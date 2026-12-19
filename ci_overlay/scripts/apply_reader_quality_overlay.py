from __future__ import annotations

from pathlib import Path

root = Path(__file__).resolve().parents[2]
source_root = root / "_ci_source"
reader_path = source_root / "platforms" / "visual_reader.py"
config_path = source_root / "config" / "platforms.toml"
source = reader_path.read_text(encoding="utf-8")


def replace_once(old: str, new: str, label: str) -> None:
    global source
    count = source.count(old)
    if count != 1:
        raise RuntimeError(f"Expected exactly one {label} insertion point; found {count}")
    source = source.replace(old, new, 1)


replace_once(
    "from platforms.db import PlatformsDB\n",
    "from platforms.db import PlatformsDB\nfrom platforms.visual_reader_quality import stabilize_needle_estimate, contrast_refined_needle_angle\n",
    "quality helper import",
)
replace_once(
    "    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)\n    gray = cv2.GaussianBlur(gray, (5, 5), 0)\n",
    "    gray_raw = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)\n    gray = cv2.GaussianBlur(gray_raw, (5, 5), 0)\n",
    "raw grayscale buffer",
)
replace_once(
    "    estimated_fraction = (estimated_angle - start_angle) / span\n",
    "    contrast_angle = contrast_refined_needle_angle(gray_raw, center_x, center_y, approximate_angle, expected_tip_radius)\n"
    "    if contrast_angle is not None and abs(contrast_angle - approximate_angle) <= max_spread:\n"
    "        estimated_angle = contrast_angle\n"
    "    estimated_fraction = (estimated_angle - start_angle) / span\n",
    "contrast refinement call",
)
replace_once(
    "    reader: DashboardFrameCapture | None = None\n    previous_signature: str | None = None\n",
    "    reader: DashboardFrameCapture | None = None\n"
    "    previous_signature: str | None = None\n"
    "    stability_history: dict[str, list[dict[str, float]]] = {key: [] for key in frame_keys}\n"
    "    stability_sample_count = max(2, int(vr_cfg.get('stability_sample_count', 3)))\n"
    "    stability_max_angle_spread = float(vr_cfg.get('stability_max_angle_spread_deg', 1.8))\n"
    "    stability_max_sample_gap = float(vr_cfg.get('stability_max_sample_gap_seconds', 8.0))\n",
    "per-frame stability state",
)
replace_once(
    '                        if capture_item.get("status") != "CAPTURED":\n'
    '                            frame_status[key] = {"status": capture_item.get("status", "CAPTURE_MISSING")}\n'
    "                            continue\n"
    '                        result = detect_needle_position(Path(capture_item["image_path"]), calibration.get(key, {}))\n',
    '                        if capture_item.get("status") != "CAPTURED":\n'
    "                            stability_history[key] = []\n"
    '                            frame_status[key] = {"status": capture_item.get("status", "CAPTURE_MISSING"), "value": None}\n'
    "                            continue\n"
    '                        raw_result = detect_needle_position(Path(capture_item["image_path"]), calibration.get(key, {}))\n'
    "                        stability_history[key], result = stabilize_needle_estimate(\n"
    "                            stability_history[key], raw_result, sample_count=stability_sample_count,\n"
    "                            max_angle_spread_deg=stability_max_angle_spread,\n"
    "                            max_sample_gap_seconds=stability_max_sample_gap,\n"
    "                        )\n",
    "needle estimate stability gate",
)
replace_once(
    '                                    "source_timestamp": None,\n',
    '                                    "source_timestamp": capture_item.get("captured_at") or captured.get("captured_at"),\n',
    "reading capture timestamp",
)
replace_once(
    '                    frame_status = {key: {"status": "WAITING_FOR_WIDGETS"} for key in frame_keys}\n',
    '                    stability_history = {key: [] for key in frame_keys}\n'
    '                    frame_status = {key: {"status": "WAITING_FOR_WIDGETS", "value": None} for key in frame_keys}\n',
    "missing widget reset",
)
replace_once(
    '                    "frames": frame_status,\n',
    '                    "frames": frame_status,\n'
    '                    "stability_policy": {"required_samples": stability_sample_count, "max_angle_spread_deg": stability_max_angle_spread, "max_sample_gap_seconds": stability_max_sample_gap},\n',
    "published stability policy",
)
replace_once(
    "                if reader is not None:\n                    reader.close()\n                    reader = None\n",
    "                if reader is not None:\n                    reader.close()\n                    reader = None\n"
    "                stability_history = {key: [] for key in frame_keys}\n",
    "browser failure stability reset",
)
reader_path.write_text(source, encoding="utf-8")

quality_src = root / "ci_overlay" / "platforms" / "visual_reader_quality.py"
quality_dst = source_root / "platforms" / "visual_reader_quality.py"
quality_dst.write_text(quality_src.read_text(encoding="utf-8"), encoding="utf-8")

cfg = config_path.read_text(encoding="utf-8")
if "stability_sample_count" not in cfg:
    old = "persist_min_value_delta = 0.004\n"
    new = old + "stability_sample_count = 3\nstability_max_angle_spread_deg = 1.8\nstability_max_sample_gap_seconds = 8.0\n"
    if cfg.count(old) != 1:
        raise RuntimeError("Could not add visual stability settings to platforms.toml")
    cfg = cfg.replace(old, new, 1)
cfg = cfg.replace('version = "0.1.8-alpha"', 'version = "0.1.12-alpha"')
if "max_capture_age_seconds" not in cfg:
    section = "[visual_reader]\n"
    if cfg.count(section) != 1:
        raise RuntimeError("Could not find exactly one [visual_reader] section in platforms.toml")
    cfg = cfg.replace(section, section + "max_capture_age_seconds = 10.0\n", 1)
config_path.write_text(cfg, encoding="utf-8")
print("Visual reader overlay applied and source hooks validated.")
