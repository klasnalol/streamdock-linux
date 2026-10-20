"""Run the real entry point in a child process to test native Qt shutdown."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class CliTests(unittest.TestCase):
    def test_fast_preview_shutdown_is_clean_with_signal_timer(self):
        # Exercise the actual process-finalization path, which in-process
        # widget tests cannot reproduce.
        with tempfile.TemporaryDirectory() as directory:
            for _ in range(3):
                result = subprocess.run([sys.executable, "-m", "streamdock_linux", "--preview",
                                         "--config", str(Path(directory) / "config.json"), "--seconds", "0.15"],
                                        env=dict(os.environ, QT_QPA_PLATFORM="offscreen"),
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr[-2000:])

    def test_preview_screenshot_exits_cleanly_in_real_process(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "editor.png"
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONFAULTHANDLER="1")
            result = subprocess.run([sys.executable, "-m", "streamdock_linux", "--preview",
                                     "--config", str(Path(directory) / "config.json"),
                                     "--seconds", "1", "--screenshot", str(image)],
                                    env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr[-4000:])
            self.assertTrue(image.is_file())
            self.assertGreater(image.stat().st_size, 1000)
            self.assertNotIn("QObject: shared QObject", result.stderr)


if __name__ == "__main__":
    unittest.main()
