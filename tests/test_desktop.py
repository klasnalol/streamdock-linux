"""Tray ownership, secondary launches and isolated desktop installation."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from streamdock_linux.desktop import EditorInstance, desktop_command, install_entries, remove_autostart
from streamdock_linux.model import ConfigStore, default_config
from streamdock_linux.runtime import Controller
from streamdock_linux.ui import MainWindow

app = QApplication.instance() or QApplication([])


class DesktopInstallationTests(unittest.TestCase):
    def test_launcher_and_autostart_use_absolute_path_and_respect_xdg(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            launcher = root / "repo with spaces" / "run.sh"
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(root / "config"), "XDG_DATA_HOME": str(root / "data")}):
                menu, startup = install_entries(launcher, autostart=True)
                self.assertEqual(menu, root / "data/applications/streamdock-linux.desktop")
                self.assertEqual(startup, root / "config/autostart/streamdock-linux.desktop")
                self.assertIn(f'Exec="{launcher}"\n', menu.read_text())
                self.assertIn(f'Exec="{launcher}" --tray\n', startup.read_text())
                self.assertIn("[Desktop Action Tray]", menu.read_text())
                remove_autostart()
                self.assertFalse(startup.exists())
                self.assertTrue(menu.exists())

    def test_desktop_exec_escapes_field_codes_and_rejects_newline_injection(self):
        self.assertIn("100%%", desktop_command("/tmp/100%/run.sh"))
        self.assertIn("\\\\$", desktop_command("/tmp/dollar$/run.sh"))
        self.assertIn("\\\\\\\\", desktop_command("/tmp/back\\slash/run.sh"))
        for path in ("/tmp/bad\nExec=anything", "/tmp/bad\rpath", "/tmp/bad\0path"):
            with self.assertRaises(ValueError):
                desktop_command(path)


class EditorInstanceTests(unittest.TestCase):
    def test_real_editor_launch_reopens_existing_instance_without_controller(self):
        # The first process serves only the local editor socket. A real second
        # CLI launch must exit before constructing a hardware controller.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = dict(os.environ, XDG_RUNTIME_DIR=directory, QT_QPA_PLATFORM="offscreen")
            code = """
from pathlib import Path
import sys
from PySide6.QtCore import QCoreApplication, QTimer
from streamdock_linux.desktop import EditorInstance
app = QCoreApplication([])
root = Path(sys.argv[1])
instance = EditorInstance(root / 'config.json', app)
assert instance.acquire()
instance.activate_requested.connect(lambda: (root / 'activated').write_text('yes'))
(root / 'ready').touch()
QTimer.singleShot(5000, app.quit)
app.exec()
instance.close()
"""
            primary = subprocess.Popen([sys.executable, "-c", code, directory], env=env,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                deadline = time.monotonic() + 3
                while not (root / "ready").exists() and time.monotonic() < deadline:
                    if primary.poll() is not None:
                        self.fail(primary.communicate()[1])
                    time.sleep(.02)
                self.assertTrue((root / "ready").exists())
                result = subprocess.run([sys.executable, "-m", "streamdock_linux", "--config", str(root / "config.json")],
                                        env=env, capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                deadline = time.monotonic() + 1
                while not (root / "activated").exists() and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertTrue((root / "activated").exists())
                self.assertFalse((root / "config.json").exists())
            finally:
                primary.terminate()
                primary.communicate(timeout=3)

    def test_second_launch_requests_restore_but_tray_launch_keeps_hidden(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_RUNTIME_DIR": directory}):
            primary = EditorInstance(Path(directory) / "config.json")
            secondary = EditorInstance(Path(directory) / "config.json")
            activations = []
            primary.activate_requested.connect(lambda: activations.append(True))
            try:
                self.assertTrue(primary.acquire())
                self.assertFalse(secondary.acquire())
                self.assertTrue(secondary.notify(show=False))
                for _ in range(3):
                    app.processEvents()
                self.assertEqual(activations, [])
                self.assertTrue(secondary.notify(show=True))
                for _ in range(3):
                    app.processEvents()
                self.assertEqual(activations, [True])
                primary.close()
                self.assertTrue(secondary.acquire())
            finally:
                secondary.close()
                primary.close()
                secondary.deleteLater()
                primary.deleteLater()

    def test_configurations_have_separate_editors_and_stale_socket_is_recovered(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_RUNTIME_DIR": directory}):
            first = EditorInstance(Path(directory) / "one.json")
            second = EditorInstance(Path(directory) / "two.json")
            Path(first.socket_path).touch()
            try:
                self.assertTrue(first.acquire())
                self.assertTrue(second.acquire())
                self.assertNotEqual(first.socket_path, second.socket_path)
            finally:
                first.close()
                second.close()
                first.deleteLater()
                second.deleteLater()


class TrayLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.old_quit = app.quitOnLastWindowClosed()
        self.controller = Controller(default_config(), ConfigStore(Path(self.directory.name) / "config.json"), preview=True)
        with patch("streamdock_linux.ui.QSystemTrayIcon.isSystemTrayAvailable", return_value=True), \
                patch("streamdock_linux.ui.QSystemTrayIcon.show"):
            self.window = MainWindow(self.controller)
        self.addCleanup(self.cleanup)

    def cleanup(self):
        self.window._closing = True
        self.window.auto_save.stop()
        self.window.tray.hide()
        self.window.deleteLater()
        self.controller.close()
        self.controller.deleteLater()
        app.setQuitOnLastWindowClosed(self.old_quit)
        app.processEvents()

    def test_menu_survives_and_close_keeps_controller_in_tray(self):
        self.assertIs(self.window.tray.contextMenu(), self.window.tray_menu)
        self.assertEqual([action.text() for action in self.window.tray_menu.actions()], ["Show editor", "Hide editor", "", "Quit"])
        self.assertFalse(app.quitOnLastWindowClosed())
        self.window.show_editor()
        with patch("streamdock_linux.ui.QSystemTrayIcon.isSystemTrayAvailable", return_value=True), \
                patch.object(self.window.tray, "showMessage"):
            self.window.close()
        self.assertFalse(self.window.isVisible())
        self.assertFalse(self.window._closing)
        self.window.tray_menu.actions()[0].trigger()
        self.assertTrue(self.window.isVisible())

    def test_minimize_hides_and_tray_double_click_restores(self):
        self.window.show_editor()
        with patch("streamdock_linux.ui.QSystemTrayIcon.isSystemTrayAvailable", return_value=True):
            self.window.showMinimized()
            app.processEvents()
        self.assertFalse(self.window.isVisible())
        self.window.tray_activated(QSystemTrayIcon.ActivationReason.DoubleClick)
        self.assertTrue(self.window.isVisible())
        self.assertFalse(self.window.isMinimized())


if __name__ == "__main__":
    unittest.main()
