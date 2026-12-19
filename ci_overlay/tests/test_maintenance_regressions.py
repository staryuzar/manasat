from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class MaintenanceRegressionTests(unittest.TestCase):
    def test_dashboard_uses_current_streamlit_embed_and_width_apis(self):
        source = (ROOT / "ui" / "dashboard.py").read_text(encoding="utf-8")
        self.assertIn("st.iframe(", source)
        self.assertNotIn("components.html(", source)
        self.assertNotIn("streamlit.components.v1", source)
        self.assertNotIn("use_container_width", source)
        self.assertIn('width="stretch"', source)
        self.assertIn("TradingView technical analysis summary", source)

    def test_package_docs_do_not_claim_tests_folder_is_shipped(self):
        readme = (ROOT / "README_AR.md").read_text(encoding="utf-8")
        self.assertNotIn("├─ tests/", readme)
        self.assertIn("ci_overlay/tests/", readme)
        self.assertIn("لا يتضمن ZIP التثبيت مجلد tests/", readme)

    def test_release_version_is_aligned_across_docs_and_config(self):
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        config = (ROOT / "config" / "platforms.toml").read_text(encoding="utf-8")
        limitations = (ROOT / "docs" / "KNOWN_LIMITATIONS_AR.md").read_text(encoding="utf-8")
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertEqual(version, "0.1.17-alpha")
        self.assertIn(f'version = "{version}"', config)
        self.assertIn(version, limitations.splitlines()[0])
        self.assertIn(f"## {version}", changelog.splitlines()[0])

    def test_testing_document_describes_repository_only_tests(self):
        doc = (ROOT / "docs" / "TESTING_AR.md").read_text(encoding="utf-8")
        self.assertIn("ci_overlay/tests/", doc)
        self.assertIn("لا تُضمّن ملفات الاختبار داخل حزمة التثبيت", doc)


if __name__ == "__main__":
    unittest.main()
