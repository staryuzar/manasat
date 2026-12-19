from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from platforms.visual_reader import atomic_json


class AtomicStatusWriteTests(unittest.TestCase):
    def test_atomic_write_retries_transient_windows_permission_error(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "visual_reader_status.json"
            payload = {"status": "RUNNING", "frames": {"1m": {"status": "STABLE"}}}
            real_replace = os.replace
            attempts = {"count": 0}

            def flaky_replace(source, destination):
                attempts["count"] += 1
                if attempts["count"] < 3:
                    raise PermissionError(5, "Access is denied")
                return real_replace(source, destination)

            with patch("platforms.visual_reader.os.replace", side_effect=flaky_replace):
                atomic_json(target, payload)

            self.assertEqual(attempts["count"], 3)
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), payload)
            self.assertEqual(list(Path(directory).glob("*.tmp")), [])

    def test_atomic_write_preserves_existing_status_if_all_replacements_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "visual_reader_status.json"
            target.write_text('{"status":"OLD"}', encoding="utf-8")
            payload = {"status": "NEW"}
            with patch("platforms.visual_reader.os.replace", side_effect=PermissionError(5, "Access is denied")):
                with self.assertRaises(PermissionError):
                    atomic_json(target, payload)
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"status": "OLD"})
            self.assertEqual(list(Path(directory).glob("*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
