"""Editor/controller workflow tests with no hardware writes or user actions."""

import copy
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QDialog

from streamdock_linux.model import ConfigStore, KeyConfig, Page, default_config
from streamdock_linux.runtime import Controller
from streamdock_linux.ui import MainWindow, SequenceDialog, ObsDialog

app = QApplication.instance() or QApplication([])


class EditorTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = ConfigStore(Path(self.directory.name) / "config.json")
        self.controller = Controller(default_config(), self.store, preview=True)
        with patch("streamdock_linux.ui.QSystemTrayIcon.isSystemTrayAvailable", return_value=False):
            self.window = MainWindow(self.controller)
        self.addCleanup(self.cleanup)

    def cleanup(self):
        self.window.auto_save.stop()
        self.controller.close()
        self.window.deleteLater()
        app.processEvents()

    def test_assignment_edit_swap_and_persistence(self):
        self.window.assign(2, "text")
        self.window.title.setText("Greeting")
        self.window.value.setPlainText("Привет")
        self.window.swap(2, 5)
        loaded = self.store.load()
        self.assertEqual(loaded.profiles[0].pages[0].keys[5].value, "Привет")
        self.assertEqual(loaded.profiles[0].pages[0].keys[5].title, "Greeting")
        self.assertEqual(loaded.profiles[0].pages[0].keys[5].kind, "text")

    def test_folder_navigation_back_and_selected_page_roundtrip(self):
        with patch("streamdock_linux.ui.QInputDialog.getText", return_value=("Tools", True)):
            self.window.create_folder()
        folder = self.controller.page.keys[0]
        self.assertEqual(folder.kind, "folder")
        self.controller.navigate("folder", folder.target)
        self.assertEqual(self.controller.page.name, "Tools")
        loaded = self.store.load()
        self.assertEqual(loaded.selected_page, folder.target)
        second = Controller(loaded, self.store, preview=True)
        try:
            self.assertEqual(second.page.name, "Tools")
        finally:
            second.close()
        self.controller.navigate("back", "")
        self.assertEqual(self.controller.page.name, "Main")

    def test_profile_duplicate_and_external_daemon_reload(self):
        self.window.duplicate_profile()
        duplicate = self.controller.profile
        self.assertEqual(len(self.controller.config.profiles), 2)
        duplicate.pages.append(Page(id="other", name="Other"))
        self.controller.navigate("page", "other")
        external = Controller(default_config(), self.store, preview=True)
        try:
            external._mtime = None
            external.reload_config()
            self.assertEqual(external.profile.id, duplicate.id)
            self.assertEqual(external.page.id, "other")
        finally:
            external.close()

    def test_changed_action_kind_clears_stale_targets(self):
        self.window.assign(0, "folder")
        self.window.kind.setCurrentIndex(self.window.kind.findData("device"))
        self.window.options.setCurrentIndex(self.window.options.findData("sleep"))
        key = self.controller.page.keys[0]
        self.assertEqual((key.kind, key.value, key.target), ("device", "sleep", ""))

    def test_visual_sequence_editor_preserves_order_and_adds_edits(self):
        dialog = SequenceDialog([KeyConfig(kind="text", value="First").to_dict()], self.controller)
        try:
            dialog.add()
            dialog.kind.setCurrentIndex(dialog.kind.findData("hotkey"))
            dialog.value.setPlainText("Ctrl+C")
            steps = dialog.result_steps()
            self.assertEqual([(s["kind"], s["value"]) for s in steps], [("text", "First"), ("hotkey", "Ctrl+C")])
            KeyConfig.from_dict({"kind": "multi", "steps": steps})
        finally:
            dialog.deleteLater()

    def test_obs_form_creates_scene_action(self):
        dialog = ObsDialog({})
        try:
            dialog.operation.setCurrentIndex(dialog.operation.findData("SetCurrentProgramScene"))
            dialog.target.setText("Desktop")
            self.assertEqual(dialog.settings()["requestData"], {"sceneName": "Desktop"})
            self.assertEqual(dialog.settings()["requestType"], "SetCurrentProgramScene")
        finally:
            dialog.deleteLater()

    def test_preview_worker_never_opens_hardware(self):
        with patch("streamdock_linux.runtime.N3Device") as device, \
                patch("streamdock_linux.runtime.enumerate_devices") as enumerate_devices:
            self.controller.start()
            # Preview stays alive to animate the editor, without HID access.
            self.assertFalse(self.controller.worker.wait(100))
            self.controller.close()
            self.assertTrue(self.controller.worker.isFinished())
            device.assert_not_called()
            enumerate_devices.assert_not_called()


if __name__ == "__main__":
    unittest.main()
