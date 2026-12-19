from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from platforms.visual_calibrator import calibration_from_points
from platforms.visual_reader import detect_needle_position


class VisualNeedleStressAccuracyTests(unittest.TestCase):
    """Stress test against known synthetic needle angles and rendering variants."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="platforms-gauge-stress-")
        self.root = Path(self.temp.name)
        self.width, self.height = 420, 270
        self.center = (210, 182)
        self.calibration = calibration_from_points(
            self.width, self.height, self.center, (75, 182), (345, 182)
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_60_rendering_variants_remain_within_two_percent_of_scale(self) -> None:
        rng = np.random.default_rng(20261219)
        angles = (8, 25, 45, 65, 85, 105, 125, 145, 165, 172)
        variants = (("dark", 2, 0), ("dark", 3, 3), ("dark", 5, 8),
                    ("light", 2, 0), ("light", 3, 3), ("light", 5, 8))
        errors: list[float] = []
        for variant_index, (theme, needle_width, noise_level) in enumerate(variants):
            for angle in angles:
                if theme == "dark":
                    image = np.zeros((self.height, self.width, 3), dtype=np.uint8)
                    arc_color, needle_color = (110, 110, 110), (245, 245, 245)
                else:
                    image = np.full((self.height, self.width, 3), 245, dtype=np.uint8)
                    arc_color, needle_color = (100, 100, 100), (10, 10, 10)

                cv2.ellipse(image, self.center, (135, 135), 0, 180, 360,
                            arc_color, 3, cv2.LINE_AA)
                for tick_angle in range(0, 181, 30):
                    radians = math.radians(tick_angle)
                    inner = (round(210 + 112 * math.cos(radians)),
                             round(182 - 112 * math.sin(radians)))
                    outer = (round(210 + 133 * math.cos(radians)),
                             round(182 - 133 * math.sin(radians)))
                    cv2.line(image, inner, outer, arc_color, 2, cv2.LINE_AA)

                tip = (round(self.center[0] + 100 * math.cos(math.radians(angle))),
                       round(self.center[1] - 100 * math.sin(math.radians(angle))))
                cv2.line(image, self.center, tip, needle_color, needle_width, cv2.LINE_AA)
                cv2.circle(image, self.center, 7, needle_color, -1, cv2.LINE_AA)
                if noise_level:
                    grain = rng.normal(0, noise_level, image.shape).astype(np.int16)
                    image = np.clip(image.astype(np.int16) + grain, 0, 255).astype(np.uint8)
                    image = cv2.GaussianBlur(image, (3, 3), 0.5)

                path = self.root / f"variant_{variant_index}_{angle}.png"
                self.assertTrue(cv2.imwrite(str(path), image))
                result = detect_needle_position(path, self.calibration)
                self.assertEqual(result["status"], "VISUAL_ESTIMATE",
                                 (theme, needle_width, noise_level, angle, result))
                expected = -1.0 + ((180.0 - angle) / 180.0) * 2.0
                errors.append(abs(float(result["value"]) - expected))

        self.assertEqual(len(errors), 60)
        self.assertLessEqual(max(errors), 0.02)
        self.assertLessEqual(float(np.percentile(errors, 95)), 0.01)


if __name__ == "__main__":
    unittest.main()
