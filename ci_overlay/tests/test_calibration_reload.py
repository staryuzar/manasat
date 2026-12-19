from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from platforms.freshness import load_calibration_state


class CalibrationReloadTests(unittest.TestCase):
    def test_reload_observes_calibration_file_changes_without_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "gauge_calibration.json"
            first = {"1m": {"center_x_ratio": 0.5, "scale_min": -1.0}}
            path.write_text(json.dumps(first), encoding="utf-8")
            self.assertEqual(load_calibration_state(path), first)
            second = {"1m": {"center_x_ratio": 0.48, "scale_min": -1.0}}
            path.write_text(json.dumps(second), encoding="utf-8")
            self.assertEqual(load_calibration_state(path), second)

    def test_missing_corrupt_or_non_object_calibration_fails_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "gauge_calibration.json"
            self.assertEqual(load_calibration_state(path), {})
            path.write_text("{not-json", encoding="utf-8")
            self.assertEqual(load_calibration_state(path), {})
            path.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
            self.assertEqual(load_calibration_state(path), {})


if __name__ == "__main__":
    unittest.main()
