"""N3 physical layout and stock encoder bindings stay aligned with the device."""

import copy
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import unittest
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication

from streamdock_linux import model
from streamdock_linux.model import KeyConfig, Page, Profile, default_config
from streamdock_linux.ui import N3Canvas

app = QApplication.instance() or QApplication([])


def legacy_wheel_bindings():
    return [
        KeyConfig("Play / Pause", "media", "play_pause", color="#77559B"),
        KeyConfig("Next", "media", "next", color="#77559B"),
        KeyConfig("Volume +", "media", "volume_up", color="#9A6342"),
        KeyConfig("Volume -", "media", "volume_down", color="#9A6342"),
        KeyConfig("Volume +", "media", "volume_up", color="#9A6342"),
        KeyConfig("Previous", "media", "previous", color="#77559B"),
        KeyConfig("Next", "media", "next", color="#77559B"),
        KeyConfig("Undo", "hotkey", "Ctrl+Z", color="#3366AA"),
        KeyConfig("Redo", "hotkey", "Ctrl+Shift+Z", color="#3366AA"),
    ]


class WheelDefaultTests(unittest.TestCase):
    def test_all_wheels_use_turn_for_volume_and_push_for_mute(self):
        keys = default_config().profiles[0].pages[0].keys
        for knob in range(3):
            with self.subTest(knob=knob + 1):
                self.assertEqual((keys[9 + knob].kind, keys[9 + knob].value), ("media", "mute"))
                self.assertEqual((keys[12 + knob * 2].kind, keys[12 + knob * 2].value), ("media", "volume_down"))
                self.assertEqual((keys[13 + knob * 2].kind, keys[13 + knob * 2].value), ("media", "volume_up"))

    def test_existing_stock_wheels_are_migrated_without_changing_other_controls(self):
        config = default_config()
        keys = config.profiles[0].pages[0].keys
        keys[9:] = legacy_wheel_bindings()
        other_controls = copy.deepcopy(keys[:9])
        self.assertTrue(model.migrate_legacy_wheel_defaults(config))
        self.assertEqual(keys[:9], other_controls)
        self.assertEqual(keys[9:], default_config().profiles[0].pages[0].keys[9:])
        self.assertFalse(model.migrate_legacy_wheel_defaults(config))

    def test_migration_preserves_each_custom_binding_on_all_pages(self):
        config = default_config()
        second_page = Page(id="tools", name="Tools")
        config.profiles.append(Profile(id="extra", pages=[second_page]))
        for page in (config.profiles[0].pages[0], second_page):
            page.keys[9:] = legacy_wheel_bindings()
            page.keys[10].title = "My next track"
            page.keys[14] = KeyConfig("Custom", "text", "Keep me")
        preserved = [(copy.deepcopy(page.keys[10]), copy.deepcopy(page.keys[14]))
                     for profile in config.profiles for page in profile.pages]
        self.assertTrue(model.migrate_legacy_wheel_defaults(config))
        for page, (press, turn) in zip((config.profiles[0].pages[0], second_page), preserved):
            self.assertEqual(page.keys[10], press)
            self.assertEqual(page.keys[14], turn)
            self.assertEqual(page.keys[11].value, "mute")
            self.assertEqual(page.keys[16].value, "volume_down")
            self.assertEqual(page.keys[17].value, "volume_up")

    def test_old_config_upgrades_once_and_future_customizations_are_kept(self):
        config = default_config()
        config.profiles[0].pages[0].keys[9:] = legacy_wheel_bindings()
        data = config.to_dict()
        data["version"] = 1
        upgraded = model.AppConfig.from_dict(data)
        self.assertEqual(upgraded.version, 2)
        self.assertEqual(upgraded.profiles[0].pages[0].keys[11].value, "mute")
        # A subsequent intentional assignment matching a former default stays.
        upgraded.profiles[0].pages[0].keys[11] = legacy_wheel_bindings()[2]
        reloaded = model.AppConfig.from_dict(upgraded.to_dict())
        self.assertEqual(reloaded.profiles[0].pages[0].keys[11].value, "volume_up")


class N3LayoutTests(unittest.TestCase):
    def setUp(self):
        self.canvas = N3Canvas(SimpleNamespace(page=Page()))
        self.canvas.resize(680, 380)
        self.addCleanup(self.canvas.deleteLater)

    def test_all_knob_controls_are_right_of_lcd_keys(self):
        regions = self.canvas.regions()
        lcd_right = max(regions[index].right() for index in range(6))
        for index in range(9, 18):
            with self.subTest(control=index):
                self.assertGreater(regions[index].left(), lcd_right)

    def test_lcd_and_knob_direction_order_and_hit_targets_are_preserved(self):
        regions = self.canvas.regions()
        for row in range(2):
            self.assertLess(regions[row * 3].left(), regions[row * 3 + 1].left())
            self.assertLess(regions[row * 3 + 1].left(), regions[row * 3 + 2].left())
        for knob in range(3):
            self.assertLess(regions[12 + knob * 2].right(), regions[9 + knob].left())
            self.assertGreater(regions[13 + knob * 2].left(), regions[9 + knob].right())
            self.assertAlmostEqual(regions[6 + knob].center().x(), regions[knob].center().x())
            self.assertGreater(regions[6 + knob].top(), regions[3 + knob].bottom())
        for index, region in regions.items():
            self.assertEqual(self.canvas._hit(region.center()), index)


if __name__ == "__main__":
    unittest.main()
