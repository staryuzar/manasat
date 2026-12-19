from __future__ import annotations

from pathlib import Path

root = Path.cwd()
source_root = root / "_ci_source"
reader_path = source_root / "platforms" / "visual_reader.py"
config_path = source_root / "config" / "platforms.toml"
source = reader_path.read_text(encoding="utf-8")


def replace_once(old: str, new: str, label: str) -> None:
    global source
    count = source.count(old)
    if count != 1:
        raise RuntimeError(f"Expected exactly one {label} anchor; found {count}")
    source = source.replace(old, new, 1)


# Decode directly from memory. Path support remains for backward compatibility/tests.
replace_once(
    "def detect_needle_position(image_path: Path, calibration: dict[str, Any]) -> dict[str, Any]:\n",
    "def decode_capture_image(image_source: Any) -> np.ndarray | None:\n"
    "    if isinstance(image_source, np.ndarray):\n"
    "        return image_source if image_source.ndim == 3 else None\n"
    "    if isinstance(image_source, (bytes, bytearray, memoryview)):\n"
    "        raw = np.frombuffer(image_source, dtype=np.uint8)\n"
    "        return cv2.imdecode(raw, cv2.IMREAD_COLOR) if raw.size else None\n"
    "    try:\n"
    "        return cv2.imread(str(image_source), cv2.IMREAD_COLOR)\n"
    "    except (TypeError, ValueError, OSError):\n"
    "        return None\n"
    "\n\n"
    "def detect_needle_position(image_source: Any, calibration: dict[str, Any]) -> dict[str, Any]:\n",
    "in-memory detector input",
)
replace_once(
    "    image = cv2.imread(str(image_path), cv2.IMREAD_COLOR)\n",
    "    image = decode_capture_image(image_source)\n",
    "in-memory image decoder call",
)

# Validate the widget's actual colored gauge, not merely a grey loading skeleton.
start = source.index("    @staticmethod\n    def _validate_rendered_png(")
end = source.index("\n    def capture(", start)
new_validator = '''    @staticmethod
    def _validate_rendered_png(image_source: bytes | bytearray | memoryview | np.ndarray) -> dict[str, Any]:
        image = decode_capture_image(image_source)
        if image is None:
            raise ValueError("CAPTURE_IMAGE_UNREADABLE")
        height, width = image.shape[:2]
        if width < 220 or height < 140:
            raise ValueError(f"CAPTURE_IMAGE_TOO_SMALL:{width}x{height}")
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        deviation = float(np.std(gray))
        unique_values = int(np.unique(gray).size)
        edge_density = float(np.count_nonzero(cv2.Canny(gray, 45, 135))) / float(width * height)
        if deviation < 3.5 or unique_values < 24 or edge_density < 0.0012:
            raise ValueError(f"WIDGET_RENDER_EMPTY:std={deviation:.2f},unique={unique_values},edge_density={edge_density:.5f}")

        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        saturation, brightness = hsv[:, :, 1], hsv[:, :, 2]
        yy, xx = np.indices((height, width))
        gauge_region = (
            (yy >= height * 0.18) & (yy <= height * 0.78)
            & (xx >= width * 0.08) & (xx <= width * 0.92)
        )
        colored_arc = gauge_region & (saturation >= 55) & (brightness >= 50)
        colored_arc_pixels = int(np.count_nonzero(colored_arc))
        if colored_arc_pixels < 120:
            raise ValueError(f"WIDGET_RENDER_NOT_READY:colored_arc_pixels={colored_arc_pixels}")

        encoded = (
            bytes(image_source)
            if isinstance(image_source, (bytes, bytearray, memoryview))
            else cv2.imencode(".png", image)[1].tobytes()
        )
        return {
            "image_width": width, "image_height": height,
            "image_stddev": round(deviation, 3),
            "unique_gray_values": unique_values,
            "edge_density": round(edge_density, 6),
            "colored_arc_pixels": colored_arc_pixels,
            "image_bytes": len(encoded),
            "image_sha256": hashlib.sha256(encoded).hexdigest(),
        }
'''
source = source[:start] + new_validator + source[end:]

# Capture directly into memory. Do not create latest.png or temp.png files.
start = source.index("    def capture(self, output_dir: Path) -> dict[str, Any]:")
end = source.index("\n\ndef run() -> None:", start)
new_capture = '''    def capture(self, output_dir: Path) -> dict[str, Any]:
        """Capture verified widget pixels into short-lived memory buffers only."""
        self.connect()
        pages = [page for context in self.browser.contexts for page in context.pages]
        page = next((p for p in pages if p.url.rstrip("/") == self.dashboard_url.rstrip("/")), None)
        if page is None:
            page = next((p for p in pages if p.url.startswith(self.dashboard_url)), None)
        if page is None:
            return {"status": "DASHBOARD_TAB_NOT_FOUND", "frames": {}, "captured_at": now_iso(),
                    "reason": "The dedicated PlatformsApp dashboard tab was not found in the CDP browser."}

        frames_by_title: dict[str, Any] = {}
        duplicates: set[str] = set()
        for frame in page.frames:
            try:
                title = frame.title()
            except PlaywrightError:
                continue
            if title.startswith("platforms-tv-"):
                key = title[len("platforms-tv-"):]
                if key in frames_by_title:
                    duplicates.add(key)
                else:
                    frames_by_title[key] = frame
        if duplicates:
            return {"status": "AMBIGUOUS_FRAME_IDENTIFICATION", "duplicate_frames": sorted(duplicates),
                    "frames": {}, "captured_at": now_iso()}
        missing = [key for key in self.frame_keys if key not in frames_by_title]
        if missing:
            return {"status": "WIDGET_FRAMES_NOT_READY", "missing_frames": missing,
                    "found_frames": sorted(frames_by_title), "frames": {}, "captured_at": now_iso()}

        results: dict[str, Any] = {}
        output_dir.mkdir(parents=True, exist_ok=True)
        for key in self.frame_keys:
            # Remove only known reader-generated files left by older releases.
            (output_dir / f"{key}_latest.png").unlink(missing_ok=True)
            for stale in output_dir.glob(f"{key}.*.tmp.png"):
                stale.unlink(missing_ok=True)
            frame = frames_by_title[key]
            image_bytes: bytes | None = None
            try:
                provider_urls = self._tradingview_descendants(frame)
                if self.require_tradingview_origin and not provider_urls:
                    raise ValueError("TRADINGVIEW_ORIGIN_NOT_LOADED")

                # screenshot() returns PNG bytes when path is omitted; no filesystem I/O.
                image_bytes = frame.locator("body").screenshot(timeout=5000)
                quality = self._validate_rendered_png(image_bytes)
                results[key] = {
                    "status": "CAPTURED",
                    "image_bytes": image_bytes,
                    "captured_at": now_iso(),
                    "provider_origin_verified": bool(provider_urls),
                    "provider_frame_urls": provider_urls,
                    **quality,
                }
                image_bytes = None
            except (PlaywrightError, PlaywrightTimeoutError, OSError, ValueError) as exc:
                image_bytes = None
                message = str(exc)
                if message == "TRADINGVIEW_ORIGIN_NOT_LOADED":
                    status = "WIDGET_CONTENT_NOT_READY"
                elif message.startswith("WIDGET_RENDER_NOT_READY"):
                    status = "WIDGET_RENDER_NOT_READY"
                else:
                    status = "CAPTURE_INVALID"
                results[key] = {
                    "status": status,
                    "reason": message[:300],
                    "provider_origin_verified": False,
                    "captured_at": now_iso(),
                }

        all_captured = all(item.get("status") == "CAPTURED" for item in results.values())
        return {
            "status": "CAPTURED_ALL" if all_captured else "PARTIAL_CAPTURE",
            "frames": results,
            "captured_at": now_iso(),
            "dashboard_url": self.dashboard_url,
            "capture_method": "Playwright_CDP_in_memory_rendered_iframe_screenshot",
            "capture_scope": "TradingView rendered iframe pixels held in memory only; verified frame origin; no iframe DOM extraction.",
            "image_retention": "TRANSIENT_MEMORY_ONLY",
            "provider_origin_required": self.require_tradingview_origin,
        }
'''
source = source[:start] + new_capture + source[end:]

# On startup, remove only old, known reader-generated snapshots from previous versions.
anchor = '    capture_dir = resolve_path(cfg, vr_cfg.get("capture_dir", "data/visual_reader/captures"))\n'
replacement = anchor + (
    '    for key in [item["key"] for item in cfg["timeframes"]]:\n'
    '        (capture_dir / f"{key}_latest.png").unlink(missing_ok=True)\n'
    '        for stale in capture_dir.glob(f"{key}.*.tmp.png"):\n'
    '            stale.unlink(missing_ok=True)\n'
)
replace_once(anchor, replacement, "legacy capture cleanup")

old = '''                        raw_result = detect_needle_position(Path(capture_item["image_path"]), calibration.get(key, {}))
                        stability_history[key], result = stabilize_needle_estimate(
'''
new = '''                        image_bytes = capture_item.pop("image_bytes", None)
                        try:
                            raw_result = detect_needle_position(image_bytes, calibration.get(key, {}))
                        finally:
                            # Release the PNG buffer immediately after the detector has consumed it.
                            image_bytes = None
                        stability_history[key], result = stabilize_needle_estimate(
'''
replace_once(old, new, "in-memory image analysis")

old = '''                            **result,
                            "image_path": capture_item["image_path"],
                            "source_timestamp": capture_item.get("captured_at") or captured.get("captured_at"),
'''
new = '''                            **result,
                            "source_timestamp": capture_item.get("captured_at") or captured.get("captured_at"),
'''
replace_once(old, new, "remove persisted image path from live status")

replace_once(
    '                                    "source_reference": capture_item["image_path"],\n',
    '                                    "source_reference": "ephemeral_memory_capture_sha256:" + str(capture_item.get("image_sha256", "")),\n',
    "non-file source reference",
)

replace_once(
    '            time.sleep(max(1.0, float(vr_cfg.get("capture_interval_seconds", 2.0))))\n',
    '            time.sleep(max(0.5, float(vr_cfg.get("capture_interval_seconds", 0.75))))\n',
    "faster reader polling",
)

reader_path.write_text(source, encoding="utf-8")

cfg = config_path.read_text(encoding="utf-8")
cfg = cfg.replace('capture_interval_seconds = 2.0', 'capture_interval_seconds = 0.75')
cfg = cfg.replace('max_capture_age_seconds = 10.0', 'max_capture_age_seconds = 8.0')
config_path.write_text(cfg, encoding="utf-8")
print("Applied in-memory capture, colored-gauge readiness validation, immediate buffer release and faster polling.")
