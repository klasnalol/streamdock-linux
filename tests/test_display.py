"""Composition and idle behavior, without vendor assets or hardware writes."""

from datetime import datetime
import io
import math
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from streamdock_linux.display import DisplayScene
from streamdock_linux.model import AppConfig, ConfigError, DisplayConfig, KeyConfig, default_config


class DisplayTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.base = Path(self.directory.name)
        self.keys = [KeyConfig(color="#123456") for _ in range(6)]

    def animation(self, name="icon.gif", size=(64, 64)):
        path = self.base / name
        Image.new("RGB", size, "red").save(
            path, save_all=True, append_images=[Image.new("RGB", size, "blue")],
            duration=[100, 200], loop=0)
        return str(path)

    def test_only_changed_icon_is_uploaded_and_it_loops(self):
        self.keys[2].icon = self.animation()
        scene = DisplayScene(self.keys, DisplayConfig())
        scene.activate(10)
        first = scene.render(10)
        self.assertEqual(set(first.changed), set(range(1, 7)))
        self.assertEqual(first.images[2].getpixel((0, 0)), (255, 0, 0))
        self.assertFalse(scene.render(10.05).changed)
        second = scene.render(10.11)
        self.assertEqual(set(second.changed), {3})
        self.assertEqual(second.images[2].getpixel((0, 0)), (0, 0, 255))
        self.assertEqual(set(scene.render(10.31).changed), {3})
        self.assertEqual(scene.render(10.32).images[2].getpixel((0, 0)), (255, 0, 0))
        scene.invalidate()
        self.assertEqual(len(scene.render(10.33).changed), 6)

    def test_background_tiles_follow_physical_row_order(self):
        canvas = Image.new("RGB", (192, 128))
        colors = ["red", "green", "blue", "yellow", "magenta", "cyan"]
        for index, color in enumerate(colors):
            canvas.paste(color, ((index % 3) * 64, (index // 3) * 64,
                                 (index % 3 + 1) * 64, (index // 3 + 1) * 64))
        path = self.base / "background.png"
        canvas.save(path)
        scene = DisplayScene(self.keys, DisplayConfig(background=str(path)))
        scene.activate(0)
        frame = scene.render(0)
        self.assertEqual([image.getpixel((10, 10)) for image in frame.images],
                         [Image.new("RGB", (1, 1), color).getpixel((0, 0)) for color in colors])
        self.assertEqual(frame.delay, math.inf)
        self.assertFalse(scene.render(100).changed)

    def test_idle_screensaver_consumes_first_input_and_restores_all_keys(self):
        settings = DisplayConfig(idle_seconds=2, screensaver_mode="blank")
        scene = DisplayScene(self.keys, settings)
        scene.activate(10)
        self.assertEqual(scene.render(10).delay, 2)
        self.assertFalse(scene.activity(11))
        self.assertFalse(scene.render(12).screensaver)
        asleep = scene.render(13)
        self.assertTrue(asleep.screensaver)
        self.assertTrue(all(image.getpixel((10, 10)) == (0, 0, 0) for image in asleep.images))
        self.assertFalse(scene.render(14).changed)
        self.assertTrue(scene.activity(14.5))
        awake = scene.render(14.5)
        self.assertFalse(awake.screensaver)
        self.assertEqual(len(awake.changed), 6)
        self.assertEqual(awake.images[0].getpixel((10, 10)), (18, 52, 86))
        self.assertFalse(scene.activity(14.6))

    def test_media_screensaver_starts_at_first_frame_and_manual_preview_works(self):
        settings = DisplayConfig(screensaver=self.animation("saver.gif", (192, 128)),
                                 screensaver_mode="media")
        scene = DisplayScene(self.keys, settings)
        scene.activate(0)
        self.assertFalse(scene.render(100).screensaver)  # idle is disabled
        scene.preview_screensaver(100)
        first = scene.render(100)
        self.assertTrue(first.screensaver)
        self.assertTrue(all(image.getpixel((0, 0)) == (255, 0, 0) for image in first.images))
        self.assertEqual(len(scene.render(100.11).changed), 6)
        self.assertTrue(scene.activity(100.15))
        self.assertFalse(scene.render(100.15).screensaver)

    def test_clock_moves_and_missing_media_does_not_stop_display(self):
        self.keys[0].icon = str(self.base / "missing.gif")
        scene = DisplayScene(self.keys, DisplayConfig(screensaver_mode="clock"))
        scene.activate(0)
        self.assertEqual(len(scene.errors), 1)
        self.assertEqual(len(scene.render(0).changed), 6)
        scene.preview_screensaver(1)
        wall_time = datetime(2026, 10, 21, 10, 30)
        self.assertEqual(len(scene.render(1, wall_time=wall_time).changed), 6)
        self.assertTrue(scene.render(2, wall_time=wall_time).changed)

    def test_settings_roundtrip_and_old_configs_get_safe_defaults(self):
        config = default_config()
        data = config.to_dict()
        del data["display"]
        self.assertEqual(AppConfig.from_dict(data).display, DisplayConfig())
        config.display = DisplayConfig("bg.gif", "saver.mp4", 30, 8, "media")
        self.assertEqual(AppConfig.from_dict(config.to_dict()).display, config.display)
        for field, value in (("idle_seconds", -1), ("idle_seconds", True), ("fps", 0),
                             ("fps", 21), ("fps", 1.5), ("screensaver_mode", "unknown")):
            with self.subTest(field=field, value=value), self.assertRaises(ConfigError):
                DisplayConfig.from_dict({field: value})

    def test_default_backdrop_covers_entire_panel_and_stays_out_of_frame_loop(self):
        scene = DisplayScene(self.keys, DisplayConfig())
        scene.activate(0)
        first = scene.render(0)
        with Image.open(io.BytesIO(first.background)) as panel:
            self.assertEqual(panel.size, (240, 320))  # wire rotation
            self.assertEqual(panel.getpixel((0, 0)), (0, 0, 0))
            self.assertEqual(panel.getpixel((239, 319)), (0, 0, 0))
        self.assertIs(first.background, scene.render(2).background)


if __name__ == "__main__":
    unittest.main()
