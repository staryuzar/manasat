from __future__ import annotations

import unittest

from platforms.visual_calibrator import calibration_from_points


class CalibrationGeometryDirectionTests(unittest.TestCase):
    def test_left_minus_one_to_right_plus_one_upper_arc_is_accepted(self):
        calibration = calibration_from_points(
            420, 270, (210, 182), (75, 182), (345, 182)
        )
        self.assertEqual(calibration["scale_min"], -1.0)
        self.assertEqual(calibration["scale_max"], 1.0)
        self.assertLess(calibration["arc_end_deg"], calibration["arc_start_deg"])

    def test_reversed_endpoint_clicks_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "left of the pivot"):
            calibration_from_points(
                420, 270, (210, 182), (345, 182), (75, 182)
            )

    def test_lower_half_arc_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "upper half"):
            calibration_from_points(
                420, 270, (210, 150), (75, 220), (345, 220)
            )

    def test_both_endpoints_must_bracket_the_pivot(self):
        with self.assertRaisesRegex(ValueError, "left of the pivot"):
            calibration_from_points(
                420, 270, (210, 182), (230, 182), (345, 182)
            )


if __name__ == "__main__":
    unittest.main()
