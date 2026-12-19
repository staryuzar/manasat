from __future__ import annotations

import math
import unittest

import cv2
import numpy as np

from platforms.visual_reader import DashboardFrameCapture, detect_needle_position
from platforms.visual_calibrator import calibration_from_points, decode_calibration_image


class EphemeralCaptureTests(unittest.TestCase):
    def make_rendered_gauge(self, colored: bool) -> np.ndarray:
        image = np.zeros((331, 329, 3), dtype=np.uint8)
        center = (164, 190)
        if colored:
            cv2.ellipse(image, center, (108, 108), 0, 180, 238, (35, 45, 235), 9, cv2.LINE_AA)
            cv2.ellipse(image, center, (108, 108), 0, 238, 302, (125, 125, 125), 9, cv2.LINE_AA)
            cv2.ellipse(image, center, (108, 108), 0, 302, 360, (245, 105, 35), 9, cv2.LINE_AA)
        else:
            cv2.ellipse(image, center, (108, 108), 0, 180, 360, (72, 72, 72), 9, cv2.LINE_AA)
        tip = (round(center[0] + 88 * math.cos(math.radians(140))),
               round(center[1] - 88 * math.sin(math.radians(140))))
        cv2.line(image, center, tip, (245, 245, 245), 5, cv2.LINE_AA)
        cv2.circle(image, center, 7, (245, 245, 245), -1, cv2.LINE_AA)
        return image

    def test_colored_gauge_is_accepted_from_memory(self):
        image = self.make_rendered_gauge(colored=True)
        ok, encoded = cv2.imencode(".png", image)
        self.assertTrue(ok)
        metrics = DashboardFrameCapture._validate_rendered_png(encoded.tobytes())
        self.assertGreaterEqual(metrics["colored_arc_pixels"], 120)
        self.assertGreater(metrics["image_size_bytes"], 0)
        self.assertEqual(len(metrics["image_sha256"]), 64)

    def test_gray_loading_skeleton_is_not_treated_as_ready(self):
        image = self.make_rendered_gauge(colored=False)
        ok, encoded = cv2.imencode(".png", image)
        self.assertTrue(ok)
        with self.assertRaisesRegex(ValueError, "WIDGET_RENDER_NOT_READY"):
            DashboardFrameCapture._validate_rendered_png(encoded.tobytes())

    def test_needle_detector_accepts_png_bytes_without_a_file(self):
        width, height = 420, 270
        center = (210, 182)
        image = np.zeros((height, width, 3), dtype=np.uint8)
        cv2.ellipse(image, center, (135, 135), 0, 180, 360, (100, 100, 100), 3, cv2.LINE_AA)
        angle = 65.0
        tip = (round(center[0] + 100 * math.cos(math.radians(angle))),
               round(center[1] - 100 * math.sin(math.radians(angle))))
        cv2.line(image, center, tip, (245, 245, 245), 4, cv2.LINE_AA)
        cv2.circle(image, center, 7, (245, 245, 245), -1, cv2.LINE_AA)
        ok, encoded = cv2.imencode(".png", image)
        self.assertTrue(ok)
        calibration = calibration_from_points(width, height, center, (75, 182), (345, 182))
        result = detect_needle_position(encoded.tobytes(), calibration)
        self.assertEqual(result["status"], "VISUAL_ESTIMATE", result)
        self.assertIsInstance(result["value"], float)

    def test_calibration_preview_decodes_png_bytes_in_memory(self):
        image = self.make_rendered_gauge(colored=True)
        ok, encoded = cv2.imencode(".png", image)
        self.assertTrue(ok)
        decoded = decode_calibration_image(encoded.tobytes())
        self.assertIsNotNone(decoded)
        self.assertEqual(decoded.shape[:2], image.shape[:2])
        self.assertEqual(decoded.shape[2], 3)

    def test_calibration_preview_rejects_empty_or_corrupt_buffers(self):
        self.assertIsNone(decode_calibration_image(b""))
        self.assertIsNone(decode_calibration_image(b"not a PNG"))

    def test_calibration_never_writes_png_files(self):
        from pathlib import Path
        calibrator_source = Path(__file__).parents[1] / "platforms" / "visual_calibrator.py"
        source = calibrator_source.read_text(encoding="utf-8")
        self.assertNotIn(".write_bytes(", source)
        self.assertNotIn("cv2.imwrite(", source)
        self.assertNotIn("Image.save(", source)
        self.assertIn("decode_calibration_image(image_bytes)", source)

    def test_reader_capture_never_persists_screenshot_images(self):
        from pathlib import Path
        reader_source = Path(__file__).parents[1] / "platforms" / "visual_reader.py"
        source = reader_source.read_text(encoding="utf-8")
        self.assertNotIn(".write_bytes(", source)
        self.assertNotIn("cv2.imwrite(", source)
        self.assertNotIn("Image.save(", source)
        self.assertNotIn("screenshot(path=", source)
        self.assertIn('.screenshot(timeout=5000)', source)


if __name__ == "__main__":
    unittest.main()
