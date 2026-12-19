from __future__ import annotations

import unittest
from pathlib import Path


class LauncherSafetyTests(unittest.TestCase):
    def setUp(self):
        self.source = (Path(__file__).parents[1] / "Start_Platforms.ps1").read_text(encoding="utf-8")

    def test_ui_port_is_checked_before_runtime_start(self):
        self.assertIn("$UiPort = 8765", self.source)
        self.assertLess(self.source.index("$UiPort = 8765"), self.source.index("$Runtime = Start-Process"))
        self.assertIn("Get-NetTCPConnection -LocalPort $UiPort", self.source)
        self.assertIn("لم يتم إيقاف أي عملية خارجية", self.source)

    def test_user_scoped_google_chrome_installation_is_detected(self):
        self.assertIn("$env:LOCALAPPDATA", self.source)
        self.assertIn("Google\\Chrome\\Application\\chrome.exe", self.source)

    def test_runtime_heartbeat_must_be_new_and_current(self):
        self.assertIn("runtime_heartbeat.json", self.source)
        self.assertIn("$RuntimeReady", self.source)
        self.assertIn("$HeartbeatCycleId -ne $PreviousRuntimeCycleId", self.source)
        self.assertIn("$HeartbeatAge -le 5", self.source)

    def test_reader_status_must_be_new_and_current(self):
        self.assertIn("visual_reader_status.json", self.source)
        self.assertIn("$ReaderReady", self.source)
        self.assertIn("$ReaderUpdatedAt -ne $PreviousReaderUpdatedAt", self.source)
        self.assertIn("$ReaderAge -le 5", self.source)

    def test_startup_rollback_is_scoped_to_created_pid_and_owner_marker(self):
        self.assertIn("$StartedProcesses", self.source)
        self.assertIn("} catch {", self.source)
        self.assertIn("$OwnedProcess.CommandLine.Contains($BrowserProfile)", self.source)
        self.assertIn("$OwnedProcess.CommandLine.Contains($Root)", self.source)
        self.assertIn("Stop-Process -Id $Entry.Id", self.source)
        self.assertNotIn("Stop-Process -Name", self.source)


if __name__ == "__main__":
    unittest.main()
