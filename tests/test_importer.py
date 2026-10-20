"""Importer behavior and hostile archive boundaries, using original test data."""

import json
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from streamdock_linux.importer import LegacyImportError, import_legacy


def action(suffix, settings=None, title="Example"):
    return {"UUID": "com.hotspot.streamdock." + suffix,
            "Name": title, "Settings": settings or {}, "States": [{"Title": title}]}


class ImporterTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def manifest(self, actions=None, name="Imported"):
        return {"Name": name, "Version": "1.0", "Actions": actions or {}}

    def save(self, data, path=None):
        path = path or self.root / "example.sdProfile" / "manifest.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def archive(self, members):
        path = self.root / "sample.streamDockProfile"
        with zipfile.ZipFile(path, "w") as archive:
            for name, data in members:
                archive.writestr(name, data)
        return path

    def test_import_reads_supported_actions_without_running_anything(self):
        data = self.manifest({
            "0,0": action("system.website", {"path": "https://example.org/"}),
            "1,0": action("system.hotkey", {"VKeyCode": 67, "KeyCtrl": True}),
            "2,0": action("system.text", {"text": "Hello"}),
            "0,1": action("system.multimedia", {"actionIdx": 1}),
            "1,1": action("system.open", {"path": "/tmp/a document.txt"}),
            "2,1": action("system.open", {"path": "C:/Example/program.exe"}),
        })
        path = self.save(data)
        with patch("subprocess.Popen", side_effect=AssertionError("must not execute")), \
             patch("subprocess.run", side_effect=AssertionError("must not execute")):
            config, warnings = import_legacy(path)
        keys = config.profiles[0].pages[0].keys
        self.assertEqual([k.kind for k in keys[:6]],
                         ["url", "hotkey", "text", "media", "command", "none"])
        self.assertEqual(keys[1].value, "Ctrl+C")
        self.assertEqual(keys[3].value, "play_pause")
        self.assertEqual(keys[4].value, "xdg-open '/tmp/a document.txt'")
        self.assertTrue(any("Windows" in warning for warning in warnings))
        self.assertTrue(all(k.kind == "none" for k in keys[6:]))
        config.validate()

    def test_foreign_layout_is_preserved_as_three_six_key_pages(self):
        data = self.manifest({f"{x},{y}": action("system.text", {"text": f"{x},{y}"})
                              for y in range(3) for x in range(6)})
        config, warnings = import_legacy(self.save(data).parent)
        pages = config.profiles[0].pages
        self.assertEqual(len(pages), 3)
        self.assertEqual([[key.value for key in page.keys[:6]] for page in pages],
                         [[f"{x},{y}" for x in range(6)] for y in range(3)])
        self.assertTrue(any("split across 3" in warning for warning in warnings))
        self.assertTrue(all(key.kind == "none" for page in pages for key in page.keys[6:]))

    def test_unknown_and_ambiguous_settings_become_named_placeholders(self):
        data = self.manifest({
            "0,0": action("unknown.plugin", {"secret": "do not preserve"}, title="My action"),
            "1,0": action("system.hotkey", {"VKeyCode": 109}),
            "2,0": action("system.website", {"path": "javascript:alert(1)"}),
            "0,1": action("profile.rotate", {"ProfileUUID": "missing.sdProfile"}),
        })
        config, warnings = import_legacy(self.save(data))
        self.assertTrue(all(key.kind == "none" for key in config.profiles[0].pages[0].keys))
        self.assertEqual(config.profiles[0].pages[0].keys[0].title, "My action")
        self.assertNotIn("secret", json.dumps(config.to_dict()))
        self.assertEqual(len(warnings), 4)

    def test_archive_is_not_extracted_and_images_are_not_copied(self):
        data = self.manifest({"0,0": action("system.text", {"text": "Read only"})})
        data["Actions"]["0,0"]["States"][0]["Image"] = "Images/vendor.png"
        path = self.archive([("manifest.json", json.dumps(data)),
                             ("Images/vendor.png", b"opaque image"),
                             ("plugin.exe", b"opaque program")])
        before = set(self.root.rglob("*"))
        config, warnings = import_legacy(path)
        self.assertEqual(set(self.root.rglob("*")), before)
        self.assertEqual(config.profiles[0].pages[0].keys[0].icon, "")
        self.assertTrue(any("image reference omitted" in warning for warning in warnings))

    def test_nested_folder_target_is_resolved_without_vendor_code(self):
        data = self.manifest({"0,0": action("profile.openchild", {"ProfileUUID": "child.sdProfile"})})
        child = self.manifest({"0,0": action("profile.backtoparent")}, name="Child")
        path = self.archive([("root.sdProfile/manifest.json", json.dumps(data)),
                             ("root.sdProfile/profiles/child.sdProfile/manifest.json", json.dumps(child))])
        config, warnings = import_legacy(path)
        pages = config.profiles[0].pages
        self.assertEqual(len(pages), 2)
        self.assertEqual(pages[0].keys[0].kind, "folder")
        self.assertEqual(pages[0].keys[0].target, pages[1].id)
        self.assertEqual(pages[1].keys[0].kind, "back")
        self.assertEqual(warnings, [])

    def test_multi_action_preserves_supported_children_and_unknown_placeholders(self):
        data = self.manifest({"0,0": action("multiactions.routine", {"Actions": [
            action("system.text", {"text": "First"}), action("unsupported"),
        ]})})
        config, warnings = import_legacy(self.save(data))
        key = config.profiles[0].pages[0].keys[0]
        self.assertEqual(key.kind, "multi")
        self.assertEqual([step["kind"] for step in key.steps], ["text", "none"])
        self.assertEqual(len(warnings), 1)

    def test_unverified_knob_controls_are_not_attached_to_lcd_keys(self):
        knob = action("system.hotkey", {"VKeyCode": 65})
        knob["Controller"] = "Knob"
        config, warnings = import_legacy(self.save(self.manifest({"0,0": knob})))
        self.assertEqual(config.profiles[0].pages[0].keys[0].kind, "none")
        self.assertTrue(any("controller layout" in warning for warning in warnings))

    def test_archive_traversal_and_absolute_paths_are_rejected(self):
        for member in ("../escape", "/tmp/escape", "C:/escape", "dir\\escape"):
            with self.subTest(member=member):
                path = self.archive([("manifest.json", json.dumps(self.manifest())), (member, "x")])
                with self.assertRaises(LegacyImportError):
                    import_legacy(path)

    def test_archive_symlink_is_rejected(self):
        link = zipfile.ZipInfo("Images/link")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        path = self.archive([("manifest.json", json.dumps(self.manifest())), (link, "../../outside")])
        with self.assertRaises(LegacyImportError):
            import_legacy(path)

    def test_disk_nested_symlink_cannot_escape_import_root(self):
        path = self.save(self.manifest())
        external = self.save(self.manifest(), self.root / "outside.json")
        child = path.parent / "profiles" / "child.sdProfile"
        child.mkdir(parents=True)
        (child / "manifest.json").symlink_to(external)
        with self.assertRaises(LegacyImportError):
            import_legacy(path)

    def test_ambiguous_archive_roots_are_rejected(self):
        path = self.archive([("one.sdProfile/manifest.json", json.dumps(self.manifest())),
                             ("two.sdProfile/manifest.json", json.dumps(self.manifest()))])
        with self.assertRaises(LegacyImportError):
            import_legacy(path)

    def test_malformed_input_and_extreme_coordinates_are_rejected(self):
        for data in ([], {"Actions": []}, {"Actions": {"999,0": action("system.text")}}):
            with self.subTest(data=data):
                with self.assertRaises(LegacyImportError):
                    import_legacy(self.save(data))

    def test_large_manifest_and_member_limits_are_enforced(self):
        path = self.archive([("manifest.json", json.dumps(self.manifest()))])
        with patch("streamdock_linux.importer.MAX_MANIFEST_BYTES", 1):
            with self.assertRaises(LegacyImportError):
                import_legacy(path)
        with patch("streamdock_linux.importer.MAX_MEMBERS", 0):
            with self.assertRaises(LegacyImportError):
                import_legacy(path)

    def test_invalid_controller_and_uuid_values_do_not_crash(self):
        data = self.manifest({"0,0": {"UUID": [], "Settings": {}},
                              "1,0": {"UUID": "unknown", "Controller": []}})
        config, warnings = import_legacy(self.save(data))
        self.assertEqual(len(warnings), 2)
        config.validate()


if __name__ == "__main__":
    unittest.main()
