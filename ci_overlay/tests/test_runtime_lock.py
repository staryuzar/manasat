from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from platforms import runtime
from platforms.runtime import RuntimeLock


class RuntimeLockTests(unittest.TestCase):
    def test_lock_is_exclusive_and_release_removes_owned_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data" / "runtime.lock"
            first = RuntimeLock(path)
            second = RuntimeLock(path)
            self.assertTrue(first.acquire())
            self.assertFalse(second.acquire())
            self.assertEqual(path.read_text(encoding="ascii"), str(first.pid))
            first.release()
            self.assertFalse(path.exists())

    def test_release_does_not_remove_lock_replaced_by_another_owner(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "runtime.lock"
            lock = RuntimeLock(path)
            self.assertTrue(lock.acquire())
            path.unlink()
            path.write_text("987654", encoding="ascii")
            lock.release()
            self.assertEqual(path.read_text(encoding="ascii"), "987654")

    def test_initialization_failure_does_not_leave_stale_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cfg = {
                "_root": str(root),
                "storage": {
                    "database_path": "data/platforms.sqlite3",
                    "heartbeat_path": "data/runtime_heartbeat.json",
                },
                "visual_reader": {"max_capture_age_seconds": 12.0},
                "e8": {"enabled": False},
            }
            with patch.object(runtime, "load_config", return_value=cfg), patch.object(
                runtime, "PlatformsDB", side_effect=RuntimeError("simulated DB initialization failure")
            ):
                with self.assertRaisesRegex(RuntimeError, "simulated DB initialization failure"):
                    runtime.run()
            self.assertFalse((root / "data" / "platforms_runtime.lock").exists())


if __name__ == "__main__":
    unittest.main()
