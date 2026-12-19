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
    "    min_line = max(20, int(radius_min * 0.65))\n",
    "    min_line = max(20, int(radius_min * 0.65))\n"
    "    # TradingView may place its pointer well inside the colored scale's inner radius.\n"
    "    # Keep it outside the hub, but do not require the pointer tip to reach the scale arc.\n"
    "    needle_tip_min_radius = max(hub_radius * 1.7, radius_min * 0.80)\n",
    "allow short center-positioned needles",
)

replace_once(
    "        if not (radius_min <= tip_distance <= radius_max):\n"
    "            diagnostic_counts['tip_radius_miss'] += 1\n"
    "            continue\n",
    "        if not (needle_tip_min_radius <= tip_distance <= radius_max):\n"
    "            diagnostic_counts['tip_radius_miss'] += 1\n"
    "            continue\n",
    "use inner needle-tip threshold",
)

old_range = '"needle_radius_range_px": [round(radius_min, 2), round(radius_max, 2)], '
new_range = '"needle_radius_range_px": [round(needle_tip_min_radius, 2), round(radius_max, 2)], '
range_count = source.count(old_range)
if range_count != 1:
    raise RuntimeError(f"Expected one needle-radius diagnostic range, found {range_count}")
source = source.replace(old_range, new_range, 1)

compile(source, str(reader_path), "exec")
reader_path.write_text(source, encoding="utf-8")
print("Short-needle support applied with hub separation, calibrated arc cap and existing confidence/stability gates.")
