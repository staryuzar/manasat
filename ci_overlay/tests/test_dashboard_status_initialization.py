from __future__ import annotations

import unittest
from pathlib import Path


class DashboardStatusInitializationTests(unittest.TestCase):
    def setUp(self):
        self.overlay = (Path(__file__).parents[2] / "ci_overlay" / "scripts" / "apply_freshness_hardening_overlay.py").read_text(encoding="utf-8")

    def test_status_and_calibration_paths_come_from_config(self):
        for expected in (
            'heartbeat_path = resolve_path(CFG, CFG["storage"]["heartbeat_path"])',
            'visual_status_path = resolve_path(CFG, CFG["visual_reader"]["status_path"])',
            'calibration_path = resolve_path(CFG, CFG["visual_reader"]["calibration_path"])',
        ):
            self.assertIn(expected, self.overlay)

    def test_initial_dashboard_status_is_initialized_before_first_render(self):
        for expected in (
            "heartbeat = read_json(heartbeat_path)",
            "visual_status = read_json(visual_status_path)",
            "visual_frames = visual_status.get(",
            'runtime_status = heartbeat.get("status", "لم يبدأ")',
            'reader_status = visual_status.get("status", "لم يبدأ")',
            "reader_age = timestamp_age(reader_updated)",
        ):
            self.assertIn(expected, self.overlay)

    def test_health_strip_reloads_live_status_and_calibration(self):
        for expected in (
            "def render_compact_health_strip()",
            "current_heartbeat = read_json(heartbeat_path)",
            "current_reader = read_json(visual_status_path)",
            "current_calibrations = current_calibration_state()",
        ):
            self.assertIn(expected, self.overlay)

    def test_frame_helpers_survive_dashboard_fragment_replacement(self):
        for expected in (
            "def render_calibration_health()",
            "def frame_state_is_accepted(",
            "def current_db_reading(",
            "def render_frame_reading_table(",
        ):
            self.assertIn(expected, self.overlay)

    def test_overlay_compiles_release_packager_after_manifest_updates(self):
        self.assertIn('"display_requires_sqlite_reading_id_match": True,', self.overlay)
        self.assertIn('compile(packager, str(packager_path), "exec")', self.overlay)

    def test_overlay_checks_symbols_and_compiles_generated_dashboard(self):
        self.assertIn('compile(dashboard, str(dashboard_path), "exec")', self.overlay)
        self.assertIn("Generated dashboard is missing required live status setup", self.overlay)


if __name__ == "__main__":
    unittest.main()
