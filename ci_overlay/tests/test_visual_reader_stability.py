from __future__ import annotations

import unittest

from platforms.visual_reader import stabilize_needle_estimate


class VisualNeedleStabilityTests(unittest.TestCase):
    def reading(self, angle: float, value: float, confidence: float = 0.9):
        return {
            "status": "VISUAL_ESTIMATE",
            "angle_deg": angle,
            "value": value,
            "confidence": confidence,
            "reading_kind": "VISUAL_ESTIMATE_NOT_OFFICIAL_TRADINGVIEW_VALUE",
        }

    def test_requires_three_consecutive_stable_samples(self):
        history = []
        for instant, angle, value in ((0.0, 90.0, 0.0), (2.0, 90.4, 0.004)):
            history, result = stabilize_needle_estimate(
                history, self.reading(angle, value), now_monotonic=instant
            )
            self.assertEqual(result["status"], "NEEDLE_STABILIZING")
            self.assertIsNone(result["value"])
        history, result = stabilize_needle_estimate(
            history, self.reading(89.7, -0.003, 0.84), now_monotonic=4.0
        )
        self.assertEqual(result["status"], "VISUAL_ESTIMATE")
        self.assertEqual(result["stability_status"], "STABLE")
        self.assertEqual(result["stability_samples"], 3)
        self.assertAlmostEqual(result["value"], 0.0, places=4)
        self.assertEqual(result["confidence"], 0.84)

    def test_rejects_moving_needle_until_old_angles_roll_out(self):
        history = []
        history, _ = stabilize_needle_estimate(
            history, self.reading(80.0, 0.1), now_monotonic=0.0
        )
        history, second = stabilize_needle_estimate(
            history, self.reading(80.2, 0.102), now_monotonic=2.0
        )
        self.assertEqual(second["status"], "NEEDLE_STABILIZING")
        history, moving = stabilize_needle_estimate(
            history, self.reading(95.0, -0.05), now_monotonic=4.0
        )
        self.assertEqual(moving["status"], "NEEDLE_STABILIZING")
        history, moving = stabilize_needle_estimate(
            history, self.reading(95.2, -0.052), now_monotonic=6.0
        )
        self.assertEqual(moving["status"], "NEEDLE_STABILIZING")
        history, settled = stabilize_needle_estimate(
            history, self.reading(95.1, -0.051), now_monotonic=8.0
        )
        self.assertEqual(settled["status"], "VISUAL_ESTIMATE")
        self.assertAlmostEqual(settled["angle_deg"], 95.1, places=1)

    def test_resets_history_after_sampling_gap(self):
        history = []
        for instant in (0.0, 2.0):
            history, _ = stabilize_needle_estimate(
                history, self.reading(100.0, -0.1), now_monotonic=instant
            )
        history, result = stabilize_needle_estimate(
            history, self.reading(100.1, -0.101), now_monotonic=20.0
        )
        self.assertEqual(result["status"], "NEEDLE_STABILIZING")
        self.assertEqual(result["stability_samples"], 1)

    def test_uncertain_detection_clears_history_and_never_publishes_value(self):
        history = []
        history, _ = stabilize_needle_estimate(
            history, self.reading(90.0, 0.0), now_monotonic=0.0
        )
        history, result = stabilize_needle_estimate(
            history,
            {"status": "NEEDLE_NOT_FOUND", "value": None, "confidence": 0.0},
            now_monotonic=2.0,
        )
        self.assertEqual(history, [])
        self.assertEqual(result["status"], "NEEDLE_NOT_FOUND")
        self.assertIsNone(result["value"])


if __name__ == "__main__":
    unittest.main()
