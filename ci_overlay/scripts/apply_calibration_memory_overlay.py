from __future__ import annotations

from pathlib import Path

root = Path.cwd()
calibrator_path = root / "_ci_source" / "platforms" / "visual_calibrator.py"
source = calibrator_path.read_text(encoding="utf-8")


def replace_once(old: str, new: str, label: str) -> None:
    global source
    count = source.count(old)
    if count != 1:
        raise RuntimeError(f"Expected exactly one {label} anchor; found {count}")
    source = source.replace(old, new, 1)


# Calibration preview is decoded directly from PNG bytes, never staged as a file.
replace_once("import uuid\n", "", "remove temporary-file UUID dependency")
replace_once("import cv2\n", "import cv2\nimport numpy as np\n", "NumPy memory decoder")
replace_once(
    '"numeric_semantics": "VISUAL_ESTIMATE_ONLY_NOT_OFFICIAL_TRADINGVIEW_VALUE",',
    '"numeric_semantics": "CALIBRATED_VISUAL_NEEDLE_POSITION",',
    "calibration value semantics",
)
replace_once(
    "class CalibrationWindow:\n",
    '''def decode_calibration_image(image_bytes: bytes | bytearray | memoryview) -> np.ndarray | None:\n    if not image_bytes:\n        return None\n    encoded = np.frombuffer(image_bytes, dtype=np.uint8)\n    if encoded.size == 0:\n        return None\n    return cv2.imdecode(encoded, cv2.IMREAD_COLOR)\n\n\nclass CalibrationWindow:\n''',
    "calibration memory decoder helper",
)
replace_once(
    "def __init__(self, root, frame_key: str, image_path: Path, on_done):",
    "def __init__(self, root, frame_key: str, image_bytes: bytes, on_done):",
    "calibration window byte input",
)
replace_once(
    '''        self.image_path = image_path\n        self.on_done = on_done\n        self.image = cv2.imread(str(image_path), cv2.IMREAD_COLOR)\n        if self.image is None:\n            raise RuntimeError(f"Cannot read screenshot: {image_path}")\n''',
    '''        self.on_done = on_done\n        self.image = decode_calibration_image(image_bytes)\n        if self.image is None:\n            raise RuntimeError(f"Cannot decode in-memory calibration screenshot for {frame_key}.")\n''',
    "calibration window in-memory decode",
)
replace_once(
    '            self.message.set("اكتملت معايرة الإطار. تُحفظ الآن كقراءة بصرية تقديرية فقط.")',
    '            self.message.set("اكتملت معايرة الإطار. تُحفظ نقاط معايرة موضع الشوكة لهذا الإطار.")',
    "calibration completion wording",
)

run_start = source.index("def run() -> None:\n")
run_end = source.index('\n\nif __name__ == "__main__":', run_start)
new_run = '''def run() -> None:\n    import tkinter as tk\n    from tkinter import messagebox\n\n    cfg = load_config()\n    vr = cfg.get("visual_reader", {})\n    capture_dir = resolve_path(cfg, vr.get("capture_dir", "data/visual_reader/captures"))\n    calibration_path = resolve_path(cfg, vr.get("calibration_path", "config/gauge_calibration.json"))\n    keys = [item["key"] for item in cfg["timeframes"]]\n    capture_dir.mkdir(parents=True, exist_ok=True)\n\n    endpoint = str(vr.get("cdp_endpoint", "http://127.0.0.1:9229"))\n    dashboard_url = f"http://{cfg['app']['ui_host']}:{cfg['app']['ui_port']}"\n    reader = DashboardFrameCapture(\n        endpoint,\n        dashboard_url,\n        keys,\n        require_tradingview_origin=bool(vr.get("require_tradingview_origin", True)),\n    )\n    snapshot: dict[str, Any] = {}\n    deadline = time.monotonic() + 60.0\n    try:\n        while time.monotonic() < deadline:\n            snapshot = reader.capture(capture_dir)\n            if snapshot.get("status") == "CAPTURED_ALL":\n                break\n            time.sleep(0.75)\n    finally:\n        reader.close()\n\n    if snapshot.get("status") != "CAPTURED_ALL":\n        detail = {key: item.get("status") for key, item in snapshot.get("frames", {}).items()}\n        snapshot.clear()\n        raise SystemExit(\n            "لم تكتمل صور الملخصات الملونة اللازمة للمعايرة. "\n            f"حالة الإطارات: {detail}. تحقق من تحميل TradingView ثم أعد المحاولة."\n        )\n\n    # Keep calibration screenshots in transient bytes; do not write calibration_*.png files.\n    available: dict[str, bytes] = {}\n    for key in keys:\n        item = snapshot["frames"][key]\n        image_bytes = item.pop("image_bytes", None)\n        if not image_bytes:\n            available.clear()\n            snapshot.clear()\n            raise SystemExit(f"تعذر الحصول على صورة المعايرة المؤقتة للإطار {key}.")\n        available[key] = image_bytes\n    snapshot.clear()\n\n    data = read_json(calibration_path)\n    queue = list(keys)\n    state: dict[str, Any] = {"window": None, "current": None}\n    root = tk.Tk()\n    root.withdraw()\n\n    def release_window() -> None:\n        current_window = state.pop("window", None)\n        if current_window is not None:\n            current_window.image = None\n            current_window.photo = None\n            try:\n                current_window.window.destroy()\n            except Exception:\n                pass\n\n    def next_frame(result=None) -> None:\n        release_window()\n        current_key = state.pop("current", None)\n        if current_key:\n            if result is not None:\n                data[current_key] = result\n                atomic_json(calibration_path, data)\n            # Drop the byte buffer once that frame was calibrated or skipped.\n            available.pop(current_key, None)\n\n        if not queue:\n            messagebox.showinfo(\n                "معايرة المنصات",\n                "انتهت المعايرة وحُفظت الإعدادات. لم تُحفظ أي صورة معايرة على القرص.",\n            )\n            root.destroy()\n            return\n\n        key = queue.pop(0)\n        image_bytes = available.pop(key, None)\n        if not image_bytes:\n            messagebox.showerror("معايرة المنصات", f"لا توجد لقطة صالحة للإطار {key}.")\n            root.destroy()\n            return\n        state["current"] = key\n        try:\n            state["window"] = CalibrationWindow(root, key, image_bytes, next_frame)\n        except Exception as exc:\n            state.pop("current", None)\n            messagebox.showerror("تعذر فتح المعايرة", f"الإطار {key}: {exc}")\n            root.destroy()\n        finally:\n            image_bytes = None\n\n    root.after(100, next_frame)\n    try:\n        root.mainloop()\n    finally:\n        release_window()\n        available.clear()\n        snapshot.clear()\n\n\n'''
source = source[:run_start] + new_run + source[run_end:]
calibrator_path.write_text(source, encoding="utf-8")

# Keep the bundled regression test aligned with the calibrated visual-reading contract.
core_test_path = root / "_ci_source" / "tests" / "test_core.py"
if not core_test_path.is_file():
    raise RuntimeError("Missing core reader contract test: tests/test_core.py")
core_test_source = core_test_path.read_text(encoding="utf-8")
old_semantics = "VISUAL_ESTIMATE_ONLY_NOT_OFFICIAL_TRADINGVIEW_VALUE"
new_semantics = "CALIBRATED_VISUAL_NEEDLE_POSITION"
if core_test_source.count(old_semantics) != 1:
    raise RuntimeError("Expected exactly one legacy visual-reading semantic in tests/test_core.py")
core_test_path.write_text(
    core_test_source.replace(old_semantics, new_semantics, 1),
    encoding="utf-8",
)

print("Calibration displays transient PNG bytes directly from memory; no image files are written to disk.")
