from __future__ import annotations

import unittest
from pathlib import Path


class ExecutiveDashboardLayoutTests(unittest.TestCase):
    def test_executive_dashboard_is_the_default_tab_and_contains_four_embed_loop(self):
        dashboard = Path(__file__).resolve().parents[1] / "ui" / "dashboard.py"
        source = dashboard.read_text(encoding="utf-8")
        self.assertIn('["الملخص التنفيذي", "تفاصيل النظام"', source)
        self.assertIn("with widgets_tab:", source)
        self.assertIn("for start in (0, 2):", source)
        self.assertIn("components.html(", source)
        self.assertIn('render_frame_reading_table(key, frame["label_ar"])', source)
        self.assertIn("render_executive_kpis()", source)

    def test_arabic_readme_matches_the_actual_dashboard_tabs(self):
        readme = Path(__file__).resolve().parents[1] / "README_AR.md"
        source = readme.read_text(encoding="utf-8")
        for label in ("الملخص التنفيذي", "تفاصيل النظام", "المعايرة والالتقاط", "اتصال MT5", "سجل الأحداث"):
            self.assertIn(label, source)
        self.assertIn("شبكة 2×2", source)

    def test_visual_reader_policy_remains_explicit_in_the_dashboard(self):
        dashboard = Path(__file__).resolve().parents[1] / "ui" / "dashboard.py"
        source = dashboard.read_text(encoding="utf-8")
        self.assertIn("provider_origin_verified", source)
        self.assertIn("source_timestamp_is_fresh", source)
        self.assertIn("CALIBRATED_VISUAL_NEEDLE_POSITION", source)
        self.assertIn("صورة الالتقاط لا تُحفظ على القرص", source)
        self.assertIn("E8 وMIR8 والتداول الحي معطّلة", source)


if __name__ == "__main__":
    unittest.main()
