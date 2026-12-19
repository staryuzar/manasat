from __future__ import annotations

import math
import unittest

import cv2
import numpy as np

from platforms.visual_reader import DashboardFrameCapture, decode_capture_image, detect_needle_position
from platforms.visual_calibrator import calibration_from_points


class VisualReaderCaptureContractTests(unittest.TestCase):
    def gauge(self, colored: bool) -> np.ndarray:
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

    def test_live_capture_contract_uses_memory_buffer(self):
        image = self.gauge(colored=True)
        ok, encoded = cv2.imencode(".png", image)
        self.assertTrue(ok)
        png_bytes = encoded.tobytes()
        decoded = decode_capture_image(png_bytes)
        self.assertIsNotNone(decoded)
        metrics = DashboardFrameCapture._validate_rendered_png(png_bytes)
        self.assertGreaterEqual(metrics["colored_arc_pixels"], 120)
        self.assertEqual(len(metrics["image_sha256"]), 64)
        self.assertNotIn("image_path", metrics)

    def test_loading_placeholder_is_not_publishable(self):
        image = self.gauge(colored=False)
        ok, encoded = cv2.imencode(".png", image)
        self.assertTrue(ok)
        with self.assertRaisesRegex(ValueError, "WIDGET_RENDER_NOT_READY"):
            DashboardFrameCapture._validate_rendered_png(encoded.tobytes())


    def test_detection_accepts_short_needle_inside_inner_scale_radius(self):
        width, height = 420, 270
        center = (210, 182)
        image = np.zeros((height, width, 3), dtype=np.uint8)
        cv2.ellipse(image, center, (135, 135), 0, 180, 360, (100, 100, 100), 3, cv2.LINE_AA)
        angle = 65.0
        # This pointer ends below the calibrated inner scale radius, but remains
        # clearly separated from the hub and has a continuous visible shaft.
        length = 58.0
        tip = (
            round(center[0] + length * math.cos(math.radians(angle))),
            round(center[1] - length * math.sin(math.radians(angle))),
        )
        cv2.line(image, center, tip, (245, 245, 245), 4, cv2.LINE_AA)
        cv2.circle(image, center, 7, (245, 245, 245), -1, cv2.LINE_AA)
        calibration = calibration_from_points(width, height, center, (75, 182), (345, 182))
        self.assertLess(length, calibration["radius_min_ratio"] * min(width, height))
        result = detect_needle_position(image, calibration)
        self.assertGreaterEqual(int(result.get("candidate_count", 0)), 1, result)
        self.assertIn(result["status"], {"LOW_CONFIDENCE", "VISUAL_ESTIMATE"}, result)
        # The unit fixture verifies that the short needle passes geometric
        # filtering; the live TradingView E2E owns the final confidence gate.
        if result["status"] == "VISUAL_ESTIMATE":
            self.assertIsInstance(result["value"], float)
            self.assertAlmostEqual(result["angle_deg"], angle, delta=2.0)

    def test_needle_detection_accepts_memory_buffer(self):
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


if __name__ == "__main__":
    unittest.main()
