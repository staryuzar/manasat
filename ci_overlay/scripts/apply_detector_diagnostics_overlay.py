from __future__ import annotations

from pathlib import Path

ROOT = Path.cwd()
reader_path = ROOT / "_ci_source" / "platforms" / "visual_reader.py"
source = reader_path.read_text(encoding="utf-8")

def replace_once(old: str, new: str, label: str) -> None:
    global source
    count = source.count(old)
    if count != 1:
        raise RuntimeError(f"{label}: expected exactly one match, found {count}")
    source = source.replace(old, new, 1)

replace_once(
    '    if lines is None:\n        return {"status": "NEEDLE_NOT_FOUND", "value": None, "confidence": 0.0}\n',
    '    if lines is None:\n'
    '        return {"status": "NEEDLE_NOT_FOUND", "value": None, "confidence": 0.0, '
    '"failure_stage": "NO_HOUGH_LINES", "diagnostics": {'
    '"edge_pixel_count": int(np.count_nonzero(edges)), "min_line_length_px": min_line, '
    '"hub_radius_px": round(hub_radius, 2), "needle_radius_range_px": '
    '[round(radius_min, 2), round(radius_max, 2)]}}\n',
    "report empty Hough result",
)

replace_once(
    "    candidates: list[dict[str, float]] = []\n    for raw in lines[:, 0, :]:\n",
    "    candidates: list[dict[str, float]] = []\n"
    "    diagnostic_counts = {\"short_line\": 0, \"pivot_miss\": 0, \"tip_radius_miss\": 0, \"outside_arc\": 0}\n"
    "    line_lengths = []\n"
    "    pivot_distances = []\n"
    "    tip_distances = []\n"
    "    for raw in lines[:, 0, :]:\n",
    "initialize Hough rejection diagnostics",
)

replace_once(
    "        if length < min_line:\n            continue\n",
    "        line_lengths.append(length)\n"
    "        if length < min_line:\n"
    "            diagnostic_counts['short_line'] += 1\n"
    "            continue\n",
    "count short Hough lines",
)

replace_once(
    "        if center_distance > hub_radius:\n            continue\n",
    "        pivot_distances.append(center_distance)\n"
    "        if center_distance > hub_radius:\n"
    "            diagnostic_counts['pivot_miss'] += 1\n"
    "            continue\n",
    "count pivot misses",
)

replace_once(
    "        if not (radius_min <= tip_distance <= radius_max):\n            continue\n",
    "        tip_distances.append(tip_distance)\n"
    "        if not (radius_min <= tip_distance <= radius_max):\n"
    "            diagnostic_counts['tip_radius_miss'] += 1\n"
    "            continue\n",
    "count tip radius misses",
)

replace_once(
    "        if fraction < -0.06 or fraction > 1.06:\n            continue\n",
    "        if fraction < -0.06 or fraction > 1.06:\n"
    "            diagnostic_counts['outside_arc'] += 1\n"
    "            continue\n",
    "count angular misses",
)

replace_once(
    '    if not candidates:\n        return {"status": "NEEDLE_NOT_FOUND", "value": None, "confidence": 0.0}\n',
    '    if not candidates:\n'
    '        return {"status": "NEEDLE_NOT_FOUND", "value": None, "confidence": 0.0, '
    '"failure_stage": "NO_GEOMETRIC_CANDIDATE", "diagnostics": {'
    '"hough_line_count": int(len(lines)), "edge_pixel_count": int(np.count_nonzero(edges)), '
    '"min_line_length_px": min_line, "hub_radius_px": round(hub_radius, 2), '
    '"needle_radius_range_px": [round(radius_min, 2), round(radius_max, 2)], '
    '"longest_hough_line_px": round(max(line_lengths), 2) if line_lengths else 0, '
    '"max_pivot_distance_px": round(max(pivot_distances), 2) if pivot_distances else None, '
    '"tip_distance_range_seen_px": [round(min(tip_distances), 2), round(max(tip_distances), 2)] if tip_distances else None, '
    '"rejections": diagnostic_counts}}\n',
    "report geometric candidate rejection",
)

compile(source, str(reader_path), "exec")
reader_path.write_text(source, encoding="utf-8")
print("Needle detector diagnostics overlay applied; no image bytes are persisted.")
